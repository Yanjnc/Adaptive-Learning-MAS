"""变式题审核（#8 A）的 HTTP 级验收：列表、统计、通过/屏蔽与屏蔽后顺延出题。

观察缝隙全在 HTTP 上：指导者看到的就是审核页看到的那份列表与统计；学习者是
否还会被出到屏蔽题，看 ``GET /api/question`` 与 ``POST /api/answers`` 的行为。
被屏蔽的题不是被删掉，而是让那个出题位不再被选中（design §4 A）。
"""

from __future__ import annotations

from typing import Any, cast

from conftest import Learner
from fastapi.testclient import TestClient

from app.generated import GeneratedQuestion, save_generated
from app.models import Difficulty

ANON = {"X-Learner-Id": "anon-learner"}
LEARNER_CREDS = {"username": "小明", "password": "mypassword123"}
GUIDE_CREDS = {"username": "陈老师", "password": "teacherpass123"}


def register_guide(client: TestClient) -> None:
    """注册并登录一名指导者：会话 Cookie 落在 client 里，后续请求自带。"""
    response = client.post("/guide/register", json=GUIDE_CREDS)
    assert response.status_code == 200, response.text


def review(client: TestClient, question_id: str, status: str) -> dict[str, Any]:
    """审核一道题并断言成功；返回更新后的单项。"""
    response = client.post(f"/guide/questions/{question_id}/review", json={"status": status})
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def listed(client: TestClient, query: str = "") -> dict[str, Any]:
    """指导者视角的变式题列表。"""
    response = client.get(f"/guide/questions{query}")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def stats(client: TestClient) -> dict[str, Any]:
    response = client.get("/guide/questions/stats")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def seed(
    question_id: str,
    knowledge_point_id: str,
    difficulty: Difficulty,
    slot: int,
    source: str,
) -> None:
    """直接落一道题（内容缓存层）：用来造出 llm / fallback 混合的来源分布。"""
    save_generated(
        GeneratedQuestion(
            id=question_id,
            knowledge_point_id=knowledge_point_id,
            difficulty=difficulty,
            slot=slot,
            stem="1 + 1 = ?",
            answer=2,
            solution="1 + 1 = 2",
            source=source,
        )
    )


def test_review_requires_a_guide_session(client: TestClient) -> None:
    """未登录一律 401：审核是指导者端系统组，不对学习者开放。"""
    assert client.get("/guide/questions").status_code == 401
    assert client.get("/guide/questions/stats").status_code == 401
    assert (
        client.post("/guide/questions/gen:x:low:0/review", json={"status": "blocked"}).status_code
        == 401
    )


def test_list_and_stats_cover_status_and_source_ratio(client: TestClient) -> None:
    """列表新在前、带知识点名称；统计按状态与来源（llm/fallback）给出占比。"""
    register_guide(client)
    seed("gen:add-within-10:low:0", "add-within-10", Difficulty.LOW, 0, "llm")
    seed("gen:add-within-10:low:1", "add-within-10", Difficulty.LOW, 1, "llm")
    seed("gen:subtract-within-10:medium:0", "subtract-within-10", Difficulty.MEDIUM, 0, "llm")
    seed("gen:make-ten:high:0", "make-ten", Difficulty.HIGH, 0, "fallback")

    page = listed(client)
    assert page["total"] == 4
    assert page["limit"] == 20
    assert page["offset"] == 0
    assert [item["question_id"] for item in page["items"]] == [
        "gen:make-ten:high:0",  # 后写入的在前（rowid 倒序）
        "gen:subtract-within-10:medium:0",
        "gen:add-within-10:low:1",
        "gen:add-within-10:low:0",
    ]
    first = page["items"][0]
    assert first["stem"] == "1 + 1 = ?"
    assert first["answer"] == 2
    assert first["knowledge_point_id"] == "make-ten"
    assert first["knowledge_point_name"] == "凑十法"
    assert first["difficulty"] == "high"
    assert first["source"] == "fallback"
    assert first["review_status"] == "pending"
    assert first["reviewed_at"] is None

    summary = stats(client)
    assert summary["total"] == 4
    assert summary["by_status"] == {"pending": 4, "approved": 0, "blocked": 0}
    assert summary["by_source"] == {"llm": 3, "fallback": 1}
    assert summary["source_ratio"] == {"llm": 0.75, "fallback": 0.25}


def test_blocking_the_current_question_moves_on_to_the_next_slot(
    client: TestClient, learner: Learner
) -> None:
    """屏蔽当前题 → 下次取到不同的题；用新题提交照常判分，不报 409。

    屏蔽不是删行：原来的出题位留在库里、仍出现在审核列表里，只是不再被选中。
    """
    register_guide(client)
    first = learner.question(ANON)
    assert first["id"] == "gen:add-within-10:medium:0"

    blocked = review(client, first["id"], "blocked")
    assert blocked["review_status"] == "blocked"
    assert blocked["reviewed_at"] is not None

    second = learner.question(ANON)
    assert second["id"] != first["id"]
    assert second["id"] == "gen:add-within-10:medium:1"
    assert [entry["question_id"] for entry in listed(client, "?status=blocked")["items"]] == [
        first["id"]
    ]

    # 新题的 ID 就是当前出题位：提交成功并正常判分，不会误报 409。
    feedback = learner.answer_correctly(ANON)
    assert feedback["correct"] is True

    # 作答推进后继续换题：被顺延过的位不会被翻回去重出。
    third = learner.question(ANON)
    assert third["id"] == "gen:add-within-10:medium:2"


def test_list_filters_by_status_knowledge_point_and_source_with_pagination(
    client: TestClient,
) -> None:
    """筛选与分页：状态 / 知识点 / 来源各自收窄，limit/offset 只切页、总数不变。"""
    register_guide(client)
    seed("gen:add-within-10:low:0", "add-within-10", Difficulty.LOW, 0, "llm")
    seed("gen:add-within-10:low:1", "add-within-10", Difficulty.LOW, 1, "fallback")
    seed("gen:subtract-within-10:low:0", "subtract-within-10", Difficulty.LOW, 0, "llm")
    seed("gen:make-ten:low:0", "make-ten", Difficulty.LOW, 0, "llm")
    seed("gen:calculus:low:0", "calculus", Difficulty.LOW, 0, "llm")
    review(client, "gen:add-within-10:low:0", "approved")
    review(client, "gen:add-within-10:low:1", "blocked")

    assert [item["question_id"] for item in listed(client, "?status=blocked")["items"]] == [
        "gen:add-within-10:low:1"
    ]
    assert [
        item["question_id"] for item in listed(client, "?knowledge_point_id=add-within-10")["items"]
    ] == ["gen:add-within-10:low:1", "gen:add-within-10:low:0"]
    assert [item["question_id"] for item in listed(client, "?source=fallback")["items"]] == [
        "gen:add-within-10:low:1"
    ]

    first_page = listed(client, "?limit=2")
    assert first_page["total"] == 5
    assert first_page["limit"] == 2
    assert first_page["offset"] == 0
    assert [item["question_id"] for item in first_page["items"]] == [
        "gen:calculus:low:0",
        "gen:make-ten:low:0",
    ]
    second_page = listed(client, "?limit=2&offset=2")
    assert second_page["total"] == 5
    assert [item["question_id"] for item in second_page["items"]] == [
        "gen:subtract-within-10:low:0",
        "gen:add-within-10:low:1",
    ]

    # 图谱里没有的知识点不报错，名称退回 ID；图谱里的按中文名下发。
    (unknown,) = listed(client, "?knowledge_point_id=calculus&limit=1")["items"]
    assert unknown["knowledge_point_name"] == "calculus"
    (known,) = listed(client, "?knowledge_point_id=subtract-within-10&limit=1")["items"]
    assert known["knowledge_point_name"] == "10以内减法"

    for query in ("?status=archived", "?source=model"):
        response = client.get(f"/guide/questions{query}")
        assert response.status_code == 422, response.text
        assert isinstance(response.json()["detail"], str)


def test_review_rejects_unknown_question_and_illegal_status(client: TestClient) -> None:
    """不存在的题 404；非法状态 422；两者都用中文提示，不改动任何行。"""
    register_guide(client)
    seed("gen:make-ten:low:0", "make-ten", Difficulty.LOW, 0, "llm")

    missing = client.post("/guide/questions/gen:calculus:low:0/review", json={"status": "blocked"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "没有这道题"

    illegal = client.post("/guide/questions/gen:make-ten:low:0/review", json={"status": "veto"})
    assert illegal.status_code == 422
    assert isinstance(illegal.json()["detail"], str)
    assert "审核状态" in illegal.json()["detail"]

    # 非法请求没有副作用：题仍是待审核。
    assert stats(client)["by_status"] == {"pending": 1, "approved": 0, "blocked": 0}


def test_review_can_change_its_mind(client: TestClient) -> None:
    """重复审核可改口：已通过 → 已屏蔽，每次决定都刷新 reviewed_at。"""
    register_guide(client)
    seed("gen:make-ten:low:0", "make-ten", Difficulty.LOW, 0, "llm")

    approved = review(client, "gen:make-ten:low:0", "approved")
    assert approved["review_status"] == "approved"
    assert approved["reviewed_at"] is not None

    blocked = review(client, "gen:make-ten:low:0", "blocked")
    assert blocked["review_status"] == "blocked"
    assert blocked["reviewed_at"] is not None
    assert blocked["reviewed_at"] >= approved["reviewed_at"]
    assert stats(client)["by_status"] == {"pending": 0, "approved": 0, "blocked": 1}


def test_blocking_one_question_leaves_other_slots_alone(
    client: TestClient, learner: Learner
) -> None:
    """通过/屏蔽只影响那一道题：别处的出题位照常服务，当前题也不受牵连。"""
    register_guide(client)
    current = learner.question(ANON)
    seed("gen:make-ten:low:0", "make-ten", Difficulty.LOW, 0, "llm")

    review(client, "gen:make-ten:low:0", "blocked")
    assert learner.question(ANON)["id"] == current["id"]

    review(client, current["id"], "approved")
    assert learner.question(ANON)["id"] == current["id"]
    assert listed(client, "?knowledge_point_id=make-ten")["items"][0]["review_status"] == "blocked"
