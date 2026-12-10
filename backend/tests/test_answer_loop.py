"""Tracer bullet：单知识点答题闭环（工单 01），练习流已换成生成的变式题。

全部测试经 HTTP API 驱动，穿过路由与 SQLite；不触碰后端内部函数。题目来自
注入的假 provider，答案也只从假 provider 的响应换算。
"""

from datetime import datetime

import pytest
from conftest import Learner
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient

LEARNER_A_HEADERS = {"X-Learner-Id": "learner-a"}
LEARNER_B_HEADERS = {"X-Learner-Id": "learner-b"}


def test_learner_sees_the_generated_practice_question(
    client: TestClient, provider: ReferenceVariantProvider
) -> None:
    """学习者打开答题界面即可看到假 provider 生成的变式题（新知识点从中档练起）。"""
    response = client.get("/api/question", headers=LEARNER_A_HEADERS)

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"].startswith("gen:add-within-10:medium:")
    assert payload["knowledge_point"] == {"id": "add-within-10", "name": "10以内加法"}
    assert payload["difficulty"] == "medium"
    # 参考题是 3 + 4 = ?；假 provider 交换加法项后返回 4 + 3 = ?。
    assert payload["stem"] == "4 + 3 = ?"
    assert provider.answers[payload["stem"]] == 7

    # 在 provider 缝隙边界断言：提示里带了知识点、档位与该档参考题。
    assert len(provider.calls) == 1
    prompt = provider.calls[0].user
    assert "知识点: add-within-10" in prompt
    assert "难度: medium" in prompt
    assert "该档参考题: 3 + 4 = ?" in prompt


def test_correct_answer_gets_correct_feedback(learner: Learner) -> None:
    """学习者提交正确作答后立即得到“答对”反馈。"""
    assert learner.answer_correctly(LEARNER_A_HEADERS) == {
        "correct": True,
        "solution": "4 + 3 = 7",
    }


def test_wrong_answer_gets_incorrect_feedback(learner: Learner) -> None:
    """算错了得到“答错”反馈，而不是服务器报错。"""
    assert learner.answer_wrongly(LEARNER_A_HEADERS) == {"correct": False}


def test_non_numeric_answer_gets_incorrect_feedback(learner: Learner) -> None:
    """根本不是数字的作答也算答错，不算服务器错误。"""
    question = learner.question(LEARNER_A_HEADERS)
    assert learner.submit(LEARNER_A_HEADERS, question["id"], "七") == {"correct": False}


def test_submission_is_recorded_with_question_snapshot(
    learner: Learner, provider: ReferenceVariantProvider
) -> None:
    """作答落 SQLite，题目快照（变式题 ID 与题面）、作答、对错、难度、时间都可追溯。"""
    question = learner.question(LEARNER_A_HEADERS)
    learner.answer_correctly(LEARNER_A_HEADERS)

    records = learner.records(LEARNER_A_HEADERS)

    assert len(records) == 1
    record = records[0]
    assert record["question_id"] == question["id"]
    assert record["question_stem"] == question["stem"]
    assert record["knowledge_point"] == {"id": "add-within-10", "name": "10以内加法"}
    assert record["difficulty"] == "medium"
    assert record["answer"] == str(provider.answer_for(question["stem"]))
    assert record["correct"] is True
    datetime.fromisoformat(record["answered_at"])


def test_records_are_isolated_per_learner(learner: Learner) -> None:
    """两个匿名学习者各自提交，记录按 ID 隔离。"""
    learner.answer_correctly(LEARNER_A_HEADERS)
    learner.answer_wrongly(LEARNER_B_HEADERS)

    a_records = learner.records(LEARNER_A_HEADERS)
    b_records = learner.records(LEARNER_B_HEADERS)

    assert [record["correct"] for record in a_records] == [True]
    assert [record["correct"] for record in b_records] == [False]


def test_stale_question_id_is_rejected_and_leaves_no_record(
    learner: Learner, client: TestClient
) -> None:
    """停在旧页面或双标签页里提交已翻页的题：409「这题已翻页」，且不落记录。

    不拦的话这次提交会判到推进后的出题位上，记下学习者没见过的题目快照，
    答案碰巧相等还会被记成答对，污染掌握度与连对计数。
    """
    stale = learner.question(LEARNER_A_HEADERS)
    learner.answer_correctly(LEARNER_A_HEADERS)  # 出题位推进，stale 这道题已经翻页

    response = client.post(
        "/api/answers",
        headers=LEARNER_A_HEADERS,
        json={"question_id": stale["id"], "answer": "7"},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "这题已翻页"}
    assert len(learner.records(LEARNER_A_HEADERS)) == 1


def test_duplicate_submission_of_the_same_question_is_rejected(
    learner: Learner, client: TestClient, provider: ReferenceVariantProvider
) -> None:
    """同一道题连点两次（连点、回车两次）：第二次 409，记录只有一条。"""
    question = learner.question(LEARNER_A_HEADERS)
    answer = str(provider.answer_for(question["stem"]))

    first = learner.submit(LEARNER_A_HEADERS, question["id"], answer)
    second = client.post(
        "/api/answers",
        headers=LEARNER_A_HEADERS,
        json={"question_id": question["id"], "answer": answer},
    )

    assert first == {"correct": True, "solution": "4 + 3 = 7"}
    assert second.status_code == 409
    assert len(learner.records(LEARNER_A_HEADERS)) == 1


def test_learner_id_is_required(client: TestClient) -> None:
    """请求不带匿名学习者 ID 时，不建立无主的答题记录。"""
    assert client.get("/api/question").status_code == 422
    body = {"question_id": "gen:add-within-10:medium:0", "answer": "7"}
    assert client.post("/api/answers", json=body).status_code == 422


@pytest.mark.parametrize("submitted", ["8", "七"])
def test_any_wrong_submission_is_feedback_not_an_error(learner: Learner, submitted: str) -> None:
    """数字答错与乱填都走同一条“答错”反馈路径。"""
    question = learner.question(LEARNER_A_HEADERS)
    assert learner.submit(LEARNER_A_HEADERS, question["id"], submitted) == {"correct": False}
