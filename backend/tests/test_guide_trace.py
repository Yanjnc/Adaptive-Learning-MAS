"""导师评审包 D1 的轨迹契约（#13）：主路径埋点经 GET /guide/trace 可读。

观察缝隙全部在 HTTP 上：轨迹怎么记，由答题/答疑流经端点后看 /guide/trace
说了什么；不直接查库——指导者看到的才是契约。D2 的降级路径断言也进本文件。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from conftest import Learner
from fastapi.testclient import TestClient

from app.main import _default_provider, create_app
from app.providers import LLMTimeoutError
from app.providers.fake import ScriptedProvider

GUIDE_CREDENTIALS = {"username": "导师小王", "password": "password123"}
LEARNER_HEADERS = {"X-Learner-Id": "learner-a"}
# 算式与答案对不上的坏输出：校验门必拒（独立于轨迹埋点的事实）。
BAD_OUTPUT = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 8, "solution": "2 + 5 = 8"}, ensure_ascii=False
)
# 合法变式题与「直接说出答案」的 Tutor 回复：答案 7 只出现在后者的泄题文本里。
GOOD_OUTPUT = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 7"}, ensure_ascii=False
)
REVEALING = "这道题很简单，答案是 7。"


def register_guide(client: TestClient) -> None:
    """注册并登录一名指导者：会话 Cookie 落在 client 里，后续请求自带。"""
    response = client.post("/guide/register", json=GUIDE_CREDENTIALS)
    assert response.status_code == 200, response.text


def fetch_traces(client: TestClient, query: str = "") -> list[dict[str, Any]]:
    """指导者视角拉取轨迹时间线；query 形如 "?learner_id=xxx&limit=2"。"""
    response = client.get(f"/guide/trace{query}")
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json())


def done_payload(response: Any) -> dict[str, Any]:
    """取 SSE 流最后一条 done 事件的 data：客户端以它为准，轨迹断言也以它为准。"""
    assert response.status_code == 200, response.text
    blocks = [block for block in response.text.split("\n\n") if block.strip()]
    name, payload = "", ""
    for line in blocks[-1].splitlines():
        if line.startswith("event: "):
            name = line.removeprefix("event: ")
        elif line.startswith("data: "):
            payload = line.removeprefix("data: ")
    assert name == "done", response.text
    return cast(dict[str, Any], json.loads(payload))


def test_trace_requires_guide_session(client: TestClient) -> None:
    """没有指导者会话一律 401：轨迹是导师评审面，不对学习者开放。"""
    response = client.get("/guide/trace")

    assert response.status_code == 401


def test_trace_is_empty_for_a_fresh_guide(client: TestClient) -> None:
    """注册登录后可读：还没答题时时间线是空的，不是错误。"""
    register_guide(client)

    assert fetch_traces(client) == []


def test_first_question_records_an_ok_trace(learner: Learner, client: TestClient) -> None:
    """主路径埋点（#13 D1）：取一次题，时间线上有一行出题 ok 轨迹。

    13 字段逐项核对：谁（learner/agent）、就哪道题（question_id/知识点/档位）、
    结果（outcome=ok、provider、attempt=0、无 degraded_reason）、产出摘要
    （与下发的题面一致——摘要由后端生成，前端零拼装）与耗时。
    """
    question = learner.question(LEARNER_HEADERS)

    register_guide(client)
    traces = fetch_traces(client)

    assert len(traces) == 1
    trace = traces[0]
    assert trace["agent"] == "question_gen"
    assert trace["outcome"] == "ok"
    assert trace["provider"] == "scripted"
    assert trace["attempt"] == 0
    assert trace["input_kind"] == "question_generation"
    assert trace["degraded_reason"] is None
    assert trace["learner_id"] == "learner-a"
    assert trace["knowledge_point"] == "add-within-10"
    assert trace["difficulty"] == "medium"
    assert trace["question_id"] == question["id"]
    assert trace["output_summary"] == question["stem"]
    assert trace["latency_ms"] >= 0
    assert trace["ts"]


def test_missing_key_records_degraded_traces(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D1 验收（无 key）：出题的每次尝试记一行 degraded，provider=missing_key。

    真实装配（不注入 provider）且环境里没有 DEEPSEEK_API_KEY：占位 provider
    调用即抛结构化错误，重试三次就是三行 degraded 轨迹，原因必填、摘要为空
    ——宁可有据可查的 degraded，也不伪造一行 ok。D2 起末尾再接一行兜底行
    （provider=fallback，见下一条测试），三次失败与「最后用了兜底」同时可见。
    """
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with TestClient(create_app()) as client:
        response = client.get("/api/question", headers=LEARNER_HEADERS)
        assert response.status_code == 200
        assert response.json()["degraded"] is True

        register_guide(client)
        traces = fetch_traces(client)

    assert len(traces) == 4
    assert [trace["attempt"] for trace in traces] == [3, 2, 1, 0]  # 新行在前
    assert traces[0]["provider"] == "fallback"
    assert traces[0]["outcome"] == "degraded"
    for trace in traces[1:]:
        assert trace["agent"] == "question_gen"
        assert trace["outcome"] == "degraded"
        assert trace["provider"] == "missing_key"
        assert trace["degraded_reason"]
        assert trace["output_summary"] == ""


def test_validation_rejection_records_failed_traces(db_path: Path) -> None:
    """产出被校验门拒绝记 failed：每次重试一行，拒绝原因与被拒原文都留痕。

    failed 不是 degraded：provider 出了东西但被校验门打回（还会重试），
    与「provider 根本不可用」是两种事实，轨迹要分得开。重试耗尽后的那一行
    兜底（D2）provider=fallback、outcome=degraded，不与被拒原文混为一谈。
    """
    provider = ScriptedProvider([BAD_OUTPUT] * 3)

    with TestClient(create_app(provider=provider)) as client:
        assert client.get("/api/question", headers=LEARNER_HEADERS).json()["degraded"] is True
        register_guide(client)
        traces = fetch_traces(client)

    assert [trace["outcome"] for trace in traces] == ["degraded", "failed", "failed", "failed"]
    assert [trace["attempt"] for trace in traces] == [3, 2, 1, 0]
    assert traces[0]["provider"] == "fallback"
    for trace in traces[1:]:
        assert trace["agent"] == "question_gen"
        assert trace["provider"] == "scripted"
        assert trace["degraded_reason"]
        assert trace["output_summary"] == BAD_OUTPUT


def test_tutor_reply_records_an_ok_trace(
    learner: Learner, provider: Any, client: TestClient
) -> None:
    """答疑主路径（非流式）：答错后自动引导记一行 tutor 轨迹，就刚作答的那道题。"""
    question = learner.question(LEARNER_HEADERS)
    learner.submit(LEARNER_HEADERS, question["id"], str(provider.answer_for(question["stem"]) + 1))
    response = client.post(
        "/api/tutor", headers=LEARNER_HEADERS, json={"message": "", "question_id": question["id"]}
    )
    assert response.status_code == 200, response.text

    register_guide(client)
    traces = fetch_traces(client)

    tutor_row = traces[0]  # 最新行：答疑发生在出题（slot 0 与 slot 1）之后
    assert tutor_row["agent"] == "tutor"
    assert tutor_row["outcome"] == "ok"
    assert tutor_row["provider"] == "scripted"
    assert tutor_row["attempt"] == 0
    assert tutor_row["input_kind"] == "tutor_reply"
    assert tutor_row["degraded_reason"] is None
    assert tutor_row["question_id"] == question["id"]
    assert tutor_row["knowledge_point"] == "add-within-10"
    assert tutor_row["output_summary"] == response.json()["reply"]


def test_tutor_stream_records_an_ok_trace(
    learner: Learner, provider: Any, client: TestClient
) -> None:
    """答疑主路径（流式）：SSE 讲解同样记一行，input_kind 区分于非流式。"""
    question = learner.question(LEARNER_HEADERS)
    learner.submit(LEARNER_HEADERS, question["id"], str(provider.answer_for(question["stem"]) + 1))
    response = client.post(
        "/api/tutor/stream",
        headers=LEARNER_HEADERS,
        json={"message": "第一步该算什么？", "question_id": question["id"]},
    )
    assert response.status_code == 200, response.text

    register_guide(client)
    traces = fetch_traces(client)

    tutor_row = traces[0]
    assert tutor_row["agent"] == "tutor"
    assert tutor_row["outcome"] == "ok"
    assert tutor_row["input_kind"] == "tutor_stream"
    assert tutor_row["question_id"] == question["id"]
    assert tutor_row["output_summary"]


def test_trace_limit_and_order(learner: Learner, client: TestClient) -> None:
    """limit 默认 50、可收紧；时间线新行在前（ts 倒序）。

    出题位缓存按（知识点, 档位, 位次）全局生效：要让时间线攒出三行，得由
    同一位学习者答对推进三个出题位，换学习者取的还是同一道缓存题。
    """
    for _ in range(3):
        learner.answer_correctly(LEARNER_HEADERS)

    register_guide(client)
    traces = fetch_traces(client)
    limited = fetch_traces(client, "?limit=2")

    assert len(traces) == 3
    # 连对两题升档：三个出题位是 medium:0 → medium:1 → high:0，新行在前。
    assert [trace["question_id"] for trace in traces] == [
        "gen:add-within-10:high:0",
        "gen:add-within-10:medium:1",
        "gen:add-within-10:medium:0",
    ]
    assert [trace["id"] for trace in limited] == [traces[0]["id"], traces[1]["id"]]


def test_trace_limit_out_of_range_is_rejected(learner: Learner, client: TestClient) -> None:
    """limit 越界（0 与 501）回 422：端点自己守边界，不静默截成默认值或空列表。

    实现已有 ``Query(default=50, ge=1, le=500)``；这里钉住它在 HTTP 上的表现，
    免得上限只写在文档里、改实现时没人拦。先注册指导者，确保拿到的是参数
    校验的 422，而不是未登录的 401。
    """
    learner.question(LEARNER_HEADERS)
    register_guide(client)

    assert client.get("/guide/trace?limit=0").status_code == 422
    assert client.get("/guide/trace?limit=501").status_code == 422
    assert client.get("/guide/trace?limit=500").status_code == 200


def test_trace_learner_filter_requires_a_bound_learner(
    learner: Learner, client: TestClient
) -> None:
    """?learner_id= 只认已绑定的学习者：未绑定 404，绑定后只看这一位（#13 鉴权口径）。"""
    learner.question(LEARNER_HEADERS)

    register_guide(client)
    unbound = client.get("/guide/trace?learner_id=learner-a")
    assert unbound.status_code == 404

    invite = client.post(
        "/api/learners/register",
        headers=LEARNER_HEADERS,
        json={"username": "learner-a", "password": "password123"},
    ).json()["invite_code"]
    added = client.post("/guide/learners", json={"invite_code": invite})
    assert added.status_code == 201, added.text

    traces = fetch_traces(client, "?learner_id=learner-a")
    assert [trace["learner_id"] for trace in traces] == ["learner-a"]


def test_question_retries_exhausted_records_a_fallback_trace(db_path: Path) -> None:
    """出题重试耗尽（#13 D2）：时间线末尾还有一行「最后用了兜底」。

    三次 degraded 只说「provider 试过三次都不行」，没说学习者最后拿到的是什么；
    降级行补上这个事实：provider=fallback、outcome=degraded、原因必填，attempt
    接在重试序号之后（0/1/2 之后是 3），摘要就是实际下发的降级题面。指导者据此
    能解释「孩子正在做的这道题」从哪来，而不是只看到一串失败。
    """
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=LEARNER_HEADERS).json()
        assert question["degraded"] is True
        register_guide(client)
        traces = fetch_traces(client)

    assert len(traces) == 4
    assert [trace["attempt"] for trace in traces] == [3, 2, 1, 0]  # 新行在前
    assert [trace["outcome"] for trace in traces[1:]] == ["degraded"] * 3
    assert [trace["provider"] for trace in traces[1:]] == ["scripted"] * 3

    fallback_row = traces[0]
    assert fallback_row["agent"] == "question_gen"
    assert fallback_row["provider"] == "fallback"
    assert fallback_row["outcome"] == "degraded"
    assert fallback_row["degraded_reason"]
    assert fallback_row["question_id"] == question["id"]
    assert fallback_row["knowledge_point"] == "add-within-10"
    assert fallback_row["difficulty"] == "medium"
    assert fallback_row["output_summary"] == question["stem"]
    assert fallback_row["latency_ms"] >= 0


def test_tutor_leak_guard_records_a_degraded_trace(db_path: Path) -> None:
    """泄题护栏命中（非流式，D2）：记一行 degraded，不记 ok 也不漏记。

    学习者看到的不是模型的原话，而是后端换上的兜底提示；轨迹要如实说这次
    走了兜底，并落实际下发的那段话——指导者看到的回复与轨迹行对得上。
    """
    provider = ScriptedProvider([GOOD_OUTPUT, REVEALING])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post(
            "/api/tutor", headers=LEARNER_HEADERS, json={"message": "答案是什么"}
        )
        assert response.status_code == 200, response.text
        reply = cast(dict[str, Any], response.json())
        assert reply["degraded"] is True
        assert "答案是 7" not in reply["reply"]
        register_guide(client)
        traces = fetch_traces(client)

    assert len(traces) == 2  # 出题 ok + 答疑（护栏命中）；这行已带兜底提示，不重复补
    tutor_row = traces[0]
    assert tutor_row["agent"] == "tutor"
    assert tutor_row["outcome"] == "degraded"
    assert tutor_row["provider"] == "scripted"
    assert tutor_row["attempt"] == 0
    assert tutor_row["input_kind"] == "tutor_reply"
    assert tutor_row["degraded_reason"]
    assert tutor_row["question_id"] == "gen:add-within-10:medium:0"
    assert tutor_row["output_summary"] == reply["reply"]


def test_tutor_stream_leak_records_a_degraded_trace(db_path: Path) -> None:
    """泄题护栏命中（流式，D2）：中途被截断换成兜底提示，轨迹同样记 degraded。

    流式与非流式是两条代码路径；只给非流式补埋点，评委会在 SSE 时间线上
    看到一条 ok 而学习者实际收到的是兜底提示——两处必须一致。
    """
    provider = ScriptedProvider([GOOD_OUTPUT, REVEALING])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post(
            "/api/tutor/stream", headers=LEARNER_HEADERS, json={"message": "答案是什么"}
        )
        done = done_payload(response)
        assert done["degraded"] is True
        assert "答案是 7" not in done["text"]
        register_guide(client)
        traces = fetch_traces(client)

    # 出题 ok + 答疑（护栏命中）：泄题那行已记兜底提示，协调者不再补第二行。
    assert len(traces) == 2
    tutor_row = traces[0]
    assert tutor_row["agent"] == "tutor"
    assert tutor_row["outcome"] == "degraded"
    assert tutor_row["input_kind"] == "tutor_stream"
    assert tutor_row["degraded_reason"]
    assert tutor_row["output_summary"] == done["text"]


def test_tutor_provider_failure_records_a_fallback_trace(db_path: Path) -> None:
    """Tutor 调用失败（非流式，D2 兜底行）：补一行说清学习者实际看到了什么。

    故障那一刻由 Tutor 记一行 degraded（provider=scripted，摘要为空）；协调者
    换上的兜底提示没人记的话，时间线只说明「调用没成」，看不出孩子最后看到
    的是什么。兜底行与出题兜底同构：provider=fallback、attempt 接在唯一一次
    调用（0）之后、原因照抄故障说明、摘要就是实际下发的那句提示。
    """
    provider = ScriptedProvider([GOOD_OUTPUT, LLMTimeoutError("模拟超时")])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post("/api/tutor", headers=LEARNER_HEADERS, json={"message": "帮帮我"})
        assert response.status_code == 200, response.text
        body = cast(dict[str, Any], response.json())
        assert body["degraded"] is True
        register_guide(client)
        traces = fetch_traces(client)

    assert len(traces) == 3  # 出题 ok + Tutor 故障 + 兜底行
    fallback_row, failure_row = traces[0], traces[1]
    assert fallback_row["agent"] == "tutor"
    assert fallback_row["provider"] == "fallback"
    assert fallback_row["outcome"] == "degraded"
    assert fallback_row["attempt"] == 1
    assert fallback_row["input_kind"] == "tutor_reply"
    assert "模拟超时" in fallback_row["degraded_reason"]
    assert fallback_row["output_summary"] == body["reply"]
    assert failure_row["agent"] == "tutor"
    assert failure_row["provider"] == "scripted"
    assert failure_row["attempt"] == 0
    assert "模拟超时" in failure_row["degraded_reason"]
    assert failure_row["output_summary"] == ""


def test_tutor_empty_reply_records_a_fallback_trace(db_path: Path) -> None:
    """Tutor 只回空白（非流式）：同属「没有可用产出」，同样补一行兜底。

    空回复不是降级的边缘情况：学习者一样收到协调者换上的兜底提示，兜底行
    因此与故障路径同构，原因如实写「答疑回复为空」。
    """
    provider = ScriptedProvider([GOOD_OUTPUT, "   \n  "])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post("/api/tutor", headers=LEARNER_HEADERS, json={"message": "我卡住了"})
        assert response.status_code == 200, response.text
        body = cast(dict[str, Any], response.json())
        register_guide(client)
        traces = fetch_traces(client)

    assert len(traces) == 3  # 出题 ok + Tutor 空回复 + 兜底行
    fallback_row, failure_row = traces[0], traces[1]
    assert fallback_row["provider"] == "fallback"
    assert fallback_row["outcome"] == "degraded"
    assert fallback_row["attempt"] == 1
    assert fallback_row["degraded_reason"] == "答疑回复为空"
    assert fallback_row["output_summary"] == body["reply"]
    assert failure_row["provider"] == "scripted"
    assert failure_row["degraded_reason"] == "答疑回复为空"
    assert failure_row["output_summary"] == ""


def test_tutor_stream_provider_failure_records_a_fallback_trace(db_path: Path) -> None:
    """Tutor 流式调用失败：兜底行同样落在 SSE 时间线上，摘要即 done 正文。

    流式与非流式是两条代码路径，两条都得有「最后用了兜底」那一行，否则评委
    在 SSE 时间线上只看得到一条空摘要的 degraded。
    """
    provider = ScriptedProvider([GOOD_OUTPUT, LLMTimeoutError("模拟超时")])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post(
            "/api/tutor/stream", headers=LEARNER_HEADERS, json={"message": "帮帮我"}
        )
        done = done_payload(response)
        assert done["degraded"] is True
        register_guide(client)
        traces = fetch_traces(client)

    assert len(traces) == 3  # 出题 ok + Tutor 流式故障 + 兜底行
    fallback_row, failure_row = traces[0], traces[1]
    assert fallback_row["provider"] == "fallback"
    assert fallback_row["outcome"] == "degraded"
    assert fallback_row["attempt"] == 1
    assert fallback_row["input_kind"] == "tutor_stream"
    assert "模拟超时" in fallback_row["degraded_reason"]
    assert fallback_row["output_summary"] == done["text"]
    assert failure_row["provider"] == "scripted"
    assert failure_row["output_summary"] == ""


def test_trace_write_failure_does_not_block_answering(
    learner: Learner, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """埋点写失败不阻断答题（HTTP 缝隙）：轨迹库打不开，取题与判分照常。

    ``app.agent_traces.database_path`` 指向一个父级是普通文件的路径，SQLite
    打开即报错；这时代码仍要回 200、判分仍要落库——埋点失败只计数，学习者
    与指导者都感觉不到它（模块层的计数断言见 test_agent_traces.py）。
    """
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("占位：让轨迹库必然打不开", encoding="utf-8")
    monkeypatch.setattr("app.agent_traces.database_path", lambda: blocker / "learning.sqlite3")

    question = learner.question(LEARNER_HEADERS)
    assert question["stem"]
    feedback = learner.answer_correctly(LEARNER_HEADERS)
    assert feedback["correct"] is True
    assert [record["question_id"] for record in learner.records(LEARNER_HEADERS)] == [
        question["id"]
    ]

    register_guide(client)
    assert fetch_traces(client) == []  # 没有一行写进去，但端点本身照常可读


def test_production_provider_is_named_deepseek(monkeypatch: pytest.MonkeyPatch) -> None:
    """契约值 `provider=deepseek`：生产 provider 的标识，构造不联网。

    轨迹里的 provider 是字符串契约（不是库枚举）；真实实现只在这里钉一次，
    配了 key 的装配出来的就是 `deepseek`（重试包装透传内层标识）。
    """
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-测试用假 key，不发请求")

    assert _default_provider().provider_name == "deepseek"
