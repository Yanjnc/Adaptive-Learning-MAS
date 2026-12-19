"""任务 AI 建议（#7）的 HTTP 级验收：草案来自 LLM、以学情为依据、过校验门，不可用时降级。

「AI 建议、人拍板」（spec 实现决策 16）：端点只出草案，不落任务；指导者在
表单里改过、点了确认才成为学习任务。提示里的学情事实在 provider 缝隙上断言，
那是各智能体的外部可见面。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import load_config
from app.content import load_knowledge_graph
from app.main import create_app
from app.mastery import analyse
from app.providers import LLMProviderError
from app.providers.fake import ScriptedProvider
from app.task_advice import build_request

ANON = {"X-Learner-Id": "anon-learner"}
CREDS = {"username": "小明", "password": "mypassword123"}
GUIDE_CREDS = {"username": "陈老师", "password": "teacherpass123"}

# 假 provider 对出题请求的回答：一道答案为 3 的题，学习者照着答就能答对。
QUESTION = json.dumps(
    {"stem": "1 + 2 = ?", "answer": 3, "solution": "1 + 2 = 3"}, ensure_ascii=False
)
# 「20以内加减混合」要求三项运算，上面那道两项题过不了校验门、每次取题都会
# 退到例题变形，而变形题的答案不一定是 3。这个知识点单独给一道三项、答案仍是
# 3 的题面，整条学习路径才能一路答对。
MIXED_QUESTION = json.dumps(
    {"stem": "1 + 4 - 2 = ?", "answer": 3, "solution": "1 + 4 = 5，5 - 2 = 3"},
    ensure_ascii=False,
)
# 全图谱的掌握顺序（每点连对 3 题即掌握）；最后多答一道，让「最久没练」有唯一答案。
LEARNING_PATH = [
    "add-within-10",
    "subtract-within-10",
    "make-ten",
    "add-within-20-no-carry",
    "subtract-within-20-no-borrow",
    "add-within-20-carry",
    "subtract-within-20-borrow",
    "add-subtract-relation",
    "solve-unknown-addend",
    "mixed-within-20",
    "round-ten-add-subtract",
    "two-digit-plus-one-no-carry",
    "two-digit-minus-one-no-borrow",
    "two-digit-plus-one-carry",
    "two-digit-add-two-digit-no-carry",
    "two-digit-minus-one-borrow",
    "two-digit-sub-two-digit-no-borrow",
    "two-digit-add-two-digit-carry",
    "two-digit-sub-two-digit-borrow",
    "add-subtract-within-100",
    "solve-unknown-within-100",
    "multiplication-basic",
    "multiplication-7-9",
    "solve-unknown-factor",
    "division-basic",
    "solve-unknown-dividend",
    "solve-unknown-divisor",
    "mixed-multiply-divide",
]


@pytest.fixture
def use_script(db_path: object) -> Iterator[Any]:
    """按给定脚本建应用：AI 建议走脚本化假 provider，测试不联网。"""
    opened: list[TestClient] = []

    def _use(script: list[str | LLMProviderError]) -> tuple[TestClient, ScriptedProvider]:
        provider = ScriptedProvider(script)
        client = TestClient(create_app(provider=provider))
        client.__enter__()
        opened.append(client)
        return client, provider

    yield _use
    for client in opened:
        client.__exit__(None, None, None)


def enrol(client: TestClient) -> None:
    """注册学习者与指导者并绑定。"""
    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert registration.status_code == 200, registration.text
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    bound = client.post("/guide/learners", json={"invite_code": registration.json()["invite_code"]})
    assert bound.status_code == 201, bound.text


def answer(client: TestClient, value: str, times: int = 1) -> None:
    """把当前这道题答 ``times`` 次，每次提交同一个答案。"""
    for _ in range(times):
        question = client.get("/api/question", headers=ANON).json()
        submitted = client.post(
            "/api/answers", headers=ANON, json={"question_id": question["id"], "answer": value}
        )
        assert submitted.status_code == 200, submitted.text


def master_the_whole_graph(client: TestClient) -> None:
    """把全部知识点依次练到掌握，再在最末的知识点上多答一道。"""
    for _ in LEARNING_PATH:
        answer(client, "3", times=3)
    answer(client, "3")


# 三项运算的知识点：上面的两项题面过不了它们的难度带，单独给一道三项、答案仍为 3 的题。
THREE_TERM_POINTS = {"mixed-within-20", "add-subtract-within-100", "mixed-multiply-divide"}


def question_script() -> list[str]:
    """走完整条学习路径所需的出题响应，一道题一份：每个知识点三题，末尾多一道。"""
    per_point = [
        MIXED_QUESTION if point in THREE_TERM_POINTS else QUESTION for point in LEARNING_PATH
    ]
    return [item for item in per_point for _ in range(3)] + [MIXED_QUESTION]


def draft(client: TestClient, schedule_note: str = "", learner_id: str = "anon-learner") -> Any:
    return client.post(
        f"/guide/learners/{learner_id}/task-draft", json={"schedule_note": schedule_note}
    )


def draft_json(point_id: str, count: int, reason: str) -> str:
    return json.dumps(
        {"knowledge_point_id": point_id, "target_count": count, "reason": reason},
        ensure_ascii=False,
    )


def test_draft_comes_from_the_llm_grounded_in_mastery_and_the_schedule_note(
    use_script: Any,
) -> None:
    """有 key 时：LLM 在学情事实里挑点、定题量、说依据；提示里带着各知识点的掌握情况。"""
    advice = draft_json("make-ten", 8, "学校在学凑十法，10 以内加法也已经掌握。")
    client, provider = use_script([QUESTION, QUESTION, QUESTION, advice])
    enrol(client)
    answer(client, "3", times=3)  # 掌握 10 以内加法：系统规划的下一个点变成 10 以内减法

    response = draft(client, schedule_note="这周学校在学凑十法")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "knowledge_point": {"id": "make-ten", "name": "凑十法"},
        "target_count": 8,
        "reason": "学校在学凑十法，10 以内加法也已经掌握。",
        "degraded": False,
    }
    assert len(provider.calls) == 4
    prompt = provider.calls[-1].user
    assert "角色: 任务建议" in prompt
    assert "系统规划的下一个知识点: subtract-within-10" in prompt
    assert "掌握度算法: elo" in prompt
    assert "ELO 参数: K=64" in prompt
    assert "滑动窗口题数" not in prompt
    assert "add-within-10 | 10以内加法 | 掌握度 0.91（已练 3 题，对 3 题） | 已掌握" in prompt
    assert "subtract-within-10 | 10以内减法 | 尚未练过 | 可以布置" in prompt
    # 先修没达标的知识点不在可布置范围里：AI 挑了也会被校验门退回。
    assert "add-within-20-carry | 20以内进位加法 | 尚未练过 | 先修未达标" in prompt
    assert "学校进度（指导者填写，可能为空）: 这周学校在学凑十法" in prompt
    assert "题量建议取 6 到 12 题。" in provider.calls[-1].system

    # 只是草案：没有确认就不该落下任何任务。
    assert client.get("/guide/tasks").json() == []
    assert client.get("/api/tasks", headers=ANON).json() == []


def test_draft_falls_back_to_the_planned_point_when_the_llm_is_unavailable(
    use_script: Any,
) -> None:
    """没有 key / provider 报错：仍回 200，给一条按系统规划得出的确定性草案，并标明降级。"""
    client, provider = use_script([LLMProviderError("未配置 DEEPSEEK_API_KEY")])
    enrol(client)

    response = draft(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is True
    assert body["knowledge_point"] == {"id": "add-within-10", "name": "10以内加法"}
    assert body["target_count"] == 6  # 滑动窗口题数的两倍
    assert "add-within-10" not in body["reason"]  # 给指导者看的话里不出现内部 ID
    assert "10以内加法" in body["reason"]
    assert len(provider.calls) == 1


@pytest.mark.parametrize(
    "bad_output",
    [
        "这不是 JSON",
        draft_json("calculus", 8, "图谱里没有这个知识点"),
        draft_json("add-within-20-carry", 8, "先修没达标，不该直接布置"),
        '{"knowledge_point_id": "add-within-10", "target_count": "八", "reason": "题量不是整数"}',
        '{"knowledge_point_id": "add-within-10", "target_count": 8, "reason": ""}',
    ],
)
def test_draft_output_that_fails_validation_is_retried_then_replaced(
    use_script: Any, bad_output: str
) -> None:
    """输出过不了校验门（不是 JSON、知识点不存在或不在可布置范围、题量不是整数、没有依据）：
    重试一次仍不行，就换成确定性草案——不把不可信的输出交给指导者。"""
    client, provider = use_script([bad_output, bad_output])
    enrol(client)

    body = draft(client).json()

    assert body["degraded"] is True
    assert body["knowledge_point"]["id"] == "add-within-10"
    assert len(provider.calls) == 2


def test_a_valid_second_attempt_is_used_and_counts_are_clamped(use_script: Any) -> None:
    """重试能救回来：第二次输出合法就采用；题量越界时夹到范围内，不因偏大就放弃整条草案。"""
    client, provider = use_script(["坏输出", draft_json("add-within-10", 500, "多练一点")])
    enrol(client)

    body = draft(client).json()

    assert body["degraded"] is False
    assert body["knowledge_point"]["id"] == "add-within-10"
    assert body["target_count"] == 100
    assert body["reason"] == "多练一点"
    assert len(provider.calls) == 2


def test_draft_suggests_review_of_the_least_recently_practised_point_once_all_mastered(
    use_script: Any,
) -> None:
    """全部掌握后没有「下一个点」：降级草案改成复习最久没练的那个知识点。"""
    client, _ = use_script(question_script() + [LLMProviderError("x")])
    enrol(client)
    master_the_whole_graph(client)

    body = draft(client).json()

    assert body["degraded"] is True
    assert body["knowledge_point"]["id"] == "add-within-10"


def test_draft_skips_points_that_already_have_an_open_task(use_script: Any) -> None:
    """已经在做的任务不重复建议：候选里标成「进行中」，降级草案顺延到下一个可布置的点。"""
    client, provider = use_script([LLMProviderError("x")])
    enrol(client)
    assigned = client.post(
        "/guide/tasks",
        json={
            "learner_id": "anon-learner",
            "knowledge_point_id": "add-within-10",
            "target_count": 3,
            "due_at": None,
        },
    )
    assert assigned.status_code == 201, assigned.text

    body = draft(client).json()

    assert body["degraded"] is True
    assert body["knowledge_point"]["id"] == "subtract-within-10"
    assert "add-within-10 | 10以内加法 | 尚未练过 | 已有进行中的任务" in provider.calls[0].user


def test_draft_is_limited_to_bound_learners(use_script: Any) -> None:
    """没登录 401；没绑定的学习者取不到草案。"""
    client, provider = use_script([])
    assert draft(client).status_code == 401

    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    assert draft(client).status_code == 404
    assert provider.calls == []


def test_draft_prompt_count_range_follows_configured_window_size() -> None:
    """题量建议范围随集中配置的窗口基数派生，不写死在提示词里。"""
    graph = load_knowledge_graph()
    config = load_config().model_copy(update={"mastery_window_size": 5})
    point_ids = [point.id for point in graph.knowledge_points]
    profile = analyse([], point_ids, config)

    request = build_request(graph, profile, ["add-within-10"], set(), "", config)

    assert "题量建议取 10 到 20 题。" in request.system
    assert "题量建议取 6 到 12 题。" not in request.system
