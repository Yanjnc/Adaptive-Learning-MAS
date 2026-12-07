"""Tracer bullet：单知识点硬编码答题闭环（工单 01）。

全部测试经 HTTP API 驱动，穿过路由与 SQLite；不触碰后端内部函数。
"""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

LEARNER_A_HEADERS = {"X-Learner-Id": "learner-a"}
LEARNER_B_HEADERS = {"X-Learner-Id": "learner-b"}


def test_learner_sees_the_practice_question(client: TestClient) -> None:
    """学习者打开答题界面即可看到当前练习题（新知识点从中档练起）。"""
    response = client.get("/api/question", headers=LEARNER_A_HEADERS)

    assert response.status_code == 200
    assert response.json() == {
        "id": "add-within-10-medium",
        "knowledge_point": {"id": "add-within-10", "name": "10以内加法"},
        "stem": "3 + 4 = ?",
        "difficulty": "medium",
    }


def test_correct_answer_gets_correct_feedback(client: TestClient) -> None:
    """学习者提交正确作答后立即得到“答对”反馈。"""
    response = client.post("/api/answers", headers=LEARNER_A_HEADERS, json={"answer": "7"})

    assert response.status_code == 200
    assert response.json() == {"correct": True}


@pytest.mark.parametrize("submitted", ["8", "七"])
def test_wrong_answer_gets_incorrect_feedback(client: TestClient, submitted: str) -> None:
    """算错了或根本不是数字，都得到“答错”反馈，而不是服务器报错。"""
    response = client.post("/api/answers", headers=LEARNER_A_HEADERS, json={"answer": submitted})

    assert response.status_code == 200
    assert response.json() == {"correct": False}


def test_submission_is_recorded_with_question_snapshot(client: TestClient) -> None:
    """作答落 SQLite，题目快照、作答、对错、难度、时间都可追溯。"""
    client.post("/api/answers", headers=LEARNER_A_HEADERS, json={"answer": "7"})

    response = client.get("/api/answers", headers=LEARNER_A_HEADERS)

    assert response.status_code == 200
    records = response.json()
    assert len(records) == 1
    record = records[0]
    assert record["question_id"] == "add-within-10-medium"
    assert record["question_stem"] == "3 + 4 = ?"
    assert record["knowledge_point"] == {"id": "add-within-10", "name": "10以内加法"}
    assert record["difficulty"] == "medium"
    assert record["answer"] == "7"
    assert record["correct"] is True
    datetime.fromisoformat(record["answered_at"])


def test_records_are_isolated_per_learner(client: TestClient) -> None:
    """两个匿名学习者各自提交，记录按 ID 隔离。"""
    client.post("/api/answers", headers=LEARNER_A_HEADERS, json={"answer": "7"})
    client.post("/api/answers", headers=LEARNER_B_HEADERS, json={"answer": "8"})

    a_records = client.get("/api/answers", headers=LEARNER_A_HEADERS).json()
    b_records = client.get("/api/answers", headers=LEARNER_B_HEADERS).json()

    assert [record["answer"] for record in a_records] == ["7"]
    assert [record["answer"] for record in b_records] == ["8"]


def test_learner_id_is_required(client: TestClient) -> None:
    """请求不带匿名学习者 ID 时，不建立无主的答题记录。"""
    assert client.get("/api/question").status_code == 422
    assert client.post("/api/answers", json={"answer": "7"}).status_code == 422
