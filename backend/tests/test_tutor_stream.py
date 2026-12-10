"""流式答疑端点：SSE 分片、降级契约与「答案绝不流出」的护栏（#4）。

测试在 HTTP 缝隙观察 SSE 事件序列，在 provider 缝隙注入故障。TestClient 会把
整条响应收完再交给测试，所以这里断言的是**事件序列与最终正文**；「首片是不是
真的先到」属于时序，交给浏览器冒烟与人工冒烟脚本（有 key 时量首字节）。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import Learner
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient
from independent_answers import solve_stem

from app.content import load_knowledge_graph
from app.main import create_app
from app.models import Difficulty, KnowledgePoint, Question
from app.providers import LLMProvider, LLMRequest, LLMTimeoutError
from app.providers.fake import ScriptedProvider
from app.tutor import Tutor, TutorLeak

HEADERS = {"X-Learner-Id": "learner-a"}
QUESTION = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 7"}, ensure_ascii=False
)
EASIER = json.dumps({"stem": "1 + 4 = ?", "answer": 5, "solution": "1 + 4 = 5"}, ensure_ascii=False)
GUIDANCE = "先看看 2 + 5 是什么意思：从 2 开始往后数 5 个，你数到了几呀？"
REVEALING = "这道题很简单，答案是 7。"
FALLBACK_HINT = (
    "先别急着算完。看看例题：2 + 3 = ?。再读一遍这道题：2 + 5 = ?。你觉得第一步该先算什么？"
)


@dataclass(frozen=True)
class Event:
    """一条 SSE 事件：类型与解析后的 data。"""

    name: str
    data: dict[str, Any]


def _events(response: httpx2.Response) -> list[Event]:
    """把整条 SSE 响应拆成事件列表；顺带确认响应头确实是事件流。"""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events: list[Event] = []
    for block in response.text.split("\n\n"):
        if not block.strip():
            continue
        name = ""
        payload = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                payload = line.removeprefix("data: ")
        events.append(Event(name=name, data=json.loads(payload)))
    return events


def _deltas(events: list[Event]) -> list[str]:
    return [event.data["text"] for event in events if event.name == "delta"]


def _done(events: list[Event]) -> dict[str, Any]:
    """最后一条必须是 done，否则这条流没有收尾。"""
    assert events[-1].name == "done"
    return events[-1].data


class _HalfwayFailureProvider(LLMProvider):
    """先正常吐两片、再断流：验证已经发出去的分片会被兜底整段替换。"""

    def __init__(self, scripted: ScriptedProvider) -> None:
        self._scripted = scripted

    def complete(self, request: LLMRequest) -> str:
        return self._scripted.complete(request)

    def stream(self, request: LLMRequest) -> Iterator[str]:
        yield "先看看 2 + 5"
        yield "是什么意思"
        raise LLMTimeoutError("模拟中途断流")


class _DigitByDigitLeakProvider(LLMProvider):
    """答案是一位一位吐出来的：15 会先出现「答案是 1」这一截。"""

    def complete(self, request: LLMRequest) -> str:
        raise AssertionError("这个假 provider 只用来驱动流式路径")

    def stream(self, request: LLMRequest) -> Iterator[str]:
        yield "这道题很简单，答案"
        yield "是 1"
        yield "5。"


def test_reply_arrives_as_several_deltas_plus_a_final_done(db_path: Path) -> None:
    """答疑按分片下发，最后一片是 done；落库的正文与 done 一致。"""
    provider = ScriptedProvider([QUESTION, GUIDANCE], chunk_size=4)

    with TestClient(create_app(provider=provider)) as client:
        response = client.post("/api/tutor/stream", headers=HEADERS, json={"message": "怎么算"})
        events = _events(response)
        history = client.get("/api/tutor", headers=HEADERS).json()

    deltas = _deltas(events)
    assert len(deltas) > 1  # 真分片，不是把整段当唯一一片
    assert "".join(deltas) == GUIDANCE
    assert _done(events) == {"text": GUIDANCE, "degraded": False}
    assert [(entry["role"], entry["text"]) for entry in history] == [
        ("learner", "怎么算"),
        ("tutor", GUIDANCE),
    ]


def test_answer_never_reaches_the_learner_mid_stream(db_path: Path) -> None:
    """模型边说边泄题：含答案的那一片被拦下，整段换成兜底提示并标 degraded。"""
    provider = ScriptedProvider([QUESTION, REVEALING], chunk_size=4)

    with TestClient(create_app(provider=provider)) as client:
        events = _events(
            client.post("/api/tutor/stream", headers=HEADERS, json={"message": "答案是什么"})
        )
        history = client.get("/api/tutor", headers=HEADERS).json()

    deltas = _deltas(events)
    prefix = "".join(deltas[:-1])  # 最后一片是兜底提示，之前的是被截断的前缀
    assert "7" not in prefix  # 含答案数字的那一片根本没发出去
    assert REVEALING.startswith(prefix)
    assert deltas[-1] == FALLBACK_HINT
    assert _done(events) == {"text": FALLBACK_HINT, "degraded": True}
    assert history[-1]["text"] == FALLBACK_HINT
    assert history[-1]["degraded"] is True


def test_multi_digit_answer_never_leaks_digit_by_digit() -> None:
    """答案是 15、模型一位一位报：先到的「答案是 1」这一截也不许发出去。

    只按完整数字判是不够的——15 被拆成「1」+「5」时，等到 5 到了才拦，
    学习者早就看见了「答案是 1」。所以末尾正在报数的那一截要压住。

    这条在 Tutor 缝隙测：HTTP 缝隙的第一个知识点只出 10 以内加法，造不出
    两位数答案；而这里要验的正是「数字被拆开」这个纯文本行为。
    """
    graph = load_knowledge_graph()
    point = graph.knowledge_points[0]
    question = Question(
        id="gen:probe:medium:0",
        knowledge_point=KnowledgePoint(id=point.id, name=point.name),
        stem="9 + 6 = ?",
        answer=15,
        difficulty=Difficulty.MEDIUM,
    )
    tutor = Tutor(_DigitByDigitLeakProvider())

    emitted: list[str] = []
    with pytest.raises(TutorLeak):
        for chunk in tutor.stream(point, question, [], "答案是几"):
            emitted.append(chunk)

    assert "".join(emitted) == "这道题很简单，"  # 「答案是 1」被压住，随后的 5 触发拦截


def test_provider_failure_degrades_to_the_fallback_hint(db_path: Path) -> None:
    """一片都没出来就失败：回兜底提示，学习者的提问仍然落库。"""
    provider = ScriptedProvider([QUESTION, LLMTimeoutError("模拟超时")])

    with TestClient(create_app(provider=provider)) as client:
        events = _events(
            client.post("/api/tutor/stream", headers=HEADERS, json={"message": "帮帮我"})
        )
        history = client.get("/api/tutor", headers=HEADERS).json()

    assert _deltas(events) == [FALLBACK_HINT]
    assert _done(events) == {"text": FALLBACK_HINT, "degraded": True}
    assert [entry["role"] for entry in history] == ["learner", "tutor"]
    assert history[-1]["text"] == FALLBACK_HINT


def test_midway_failure_replaces_what_was_already_sent(db_path: Path) -> None:
    """中途断流：前面发过的半句被兜底整段替换，历史里也不留残句。"""
    provider = _HalfwayFailureProvider(ScriptedProvider([QUESTION]))

    with TestClient(create_app(provider=provider)) as client:
        events = _events(
            client.post("/api/tutor/stream", headers=HEADERS, json={"message": "在吗"})
        )
        history = client.get("/api/tutor", headers=HEADERS).json()

    assert _deltas(events)[:2] == ["先看看 2 + 5", "是什么意思"]
    assert _deltas(events)[-1] == FALLBACK_HINT
    assert _done(events) == {"text": FALLBACK_HINT, "degraded": True}
    assert history[-1]["text"] == FALLBACK_HINT


def test_empty_reply_is_treated_as_a_failure(db_path: Path) -> None:
    """模型只回了空白：不算可用引导，一片空白都不发，直接换兜底提示。"""
    provider = ScriptedProvider([QUESTION, "   \n  "])

    with TestClient(create_app(provider=provider)) as client:
        events = _events(
            client.post("/api/tutor/stream", headers=HEADERS, json={"message": "我卡住了"})
        )

    assert _deltas(events) == [FALLBACK_HINT]
    assert _done(events) == {"text": FALLBACK_HINT, "degraded": True}


def test_opening_hint_is_not_duplicated(db_path: Path) -> None:
    """答错后的自动提示只生成一次：再点一次把那条原样再放一遍，不重问模型。"""
    provider = ScriptedProvider([QUESTION, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        first = _events(client.post("/api/tutor/stream", headers=HEADERS, json={"message": ""}))
        second = _events(client.post("/api/tutor/stream", headers=HEADERS, json={}))
        history = client.get("/api/tutor", headers=HEADERS).json()

    assert len(provider.calls) == 2  # 一次出题 + 一次 Tutor
    assert _done(first) == _done(second) == {"text": GUIDANCE, "degraded": False}
    assert len(history) == 1


def test_guidance_targets_the_question_just_answered(db_path: Path) -> None:
    """流式路径沿用按题定位：讲的是刚答错的那道，不是推进后换出来的新题。"""
    provider = ScriptedProvider([QUESTION, EASIER, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        answered = client.get("/api/question", headers=HEADERS).json()
        wrong = solve_stem(answered["stem"]) + 1
        client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": answered["id"], "answer": str(wrong)},
        )
        advanced = client.get("/api/question", headers=HEADERS).json()
        events = _events(
            client.post(
                "/api/tutor/stream",
                headers=HEADERS,
                json={"question_id": answered["id"], "message": ""},
            )
        )

    assert advanced["stem"] == "1 + 4 = ?"
    assert _done(events) == {"text": GUIDANCE, "degraded": False}
    assert f"题目: {answered['stem']}" in provider.calls[-1].user
    assert f"题目: {advanced['stem']}" not in provider.calls[-1].user


def test_unknown_question_is_a_404_before_the_stream_opens(db_path: Path) -> None:
    """题目不存在：照常回 404 JSON，不先开一条事件流再在里面报错。"""
    provider = ScriptedProvider([QUESTION])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post(
            "/api/tutor/stream",
            headers=HEADERS,
            json={"question_id": "gen:add-within-10:high:99", "message": "在吗"},
        )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_learner_header_is_required(client: TestClient) -> None:
    """缺匿名学习者 ID 时与其他端点一样回 422。"""
    assert client.post("/api/tutor/stream", json={"message": "在吗"}).status_code == 422


def test_generic_fake_provider_streams_through_the_default_interface(
    client: TestClient, learner: Learner, provider: ReferenceVariantProvider
) -> None:
    """只实现 ``complete`` 的 provider 也能走流式端点：整段作为唯一分片。

    这是 provider 层「默认 stream 回落 complete」的回归保护——没有它，任何
    新 provider 都得先学会流式才能被答疑用上。
    """
    learner.answer_wrongly(HEADERS)

    events = _events(client.post("/api/tutor/stream", headers=HEADERS, json={}))

    deltas = _deltas(events)
    assert len(deltas) == 1
    assert "第一步该先算什么" in deltas[0]
    assert _done(events)["degraded"] is False
    assert "角色: Tutor" in provider.calls[-1].user


def test_stream_failure_still_leaves_the_practice_loop_usable(db_path: Path) -> None:
    """降级只影响这一句讲解：随后照常交卷、推进到下一题。"""
    provider = ScriptedProvider([QUESTION, LLMTimeoutError("模拟超时"), EASIER])

    with TestClient(create_app(provider=provider)) as client:
        _events(client.post("/api/tutor/stream", headers=HEADERS, json={"message": "帮帮我"}))
        question = client.get("/api/question", headers=HEADERS).json()
        answer = str(solve_stem(question["stem"]))
        feedback = client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": answer}
        )
        next_question = client.get("/api/question", headers=HEADERS).json()

    assert feedback.json() == {"correct": True, "solution": "2 + 5 = 7"}
    assert next_question["stem"] == "1 + 4 = ?"
