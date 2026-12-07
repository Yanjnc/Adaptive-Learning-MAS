"""固定顺序推进与断点续练，全部经 HTTP API 验证。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

LEARNER_HEADERS = {"X-Learner-Id": "learner-a"}
OTHER_HEADERS = {"X-Learner-Id": "learner-b"}


def current_point(client: TestClient, headers: dict[str, str]) -> str:
    return str(client.get("/api/progress", headers=headers).json()["knowledge_point"]["id"])


def answer(client: TestClient, headers: dict[str, str], value: str) -> None:
    response = client.post("/api/answers", headers=headers, json={"answer": value})
    assert response.status_code == 200


def test_learner_practices_each_point_in_fixed_order(client: TestClient) -> None:
    """练满每个知识点的 N 题后，沿图谱顺序进入下一个知识点。"""
    graph = client.get("/api/knowledge-graph").json()
    points = {point["id"]: point for point in graph["knowledge_points"]}
    n = client.get("/api/progress", headers=LEARNER_HEADERS).json()["questions_per_point"]

    start = current_point(client, LEARNER_HEADERS)
    assert start == "add-within-10"

    # 每个知识点练满 N 题：题面来自该知识点，例题讲解也随知识点切换。
    for expected in ["add-within-10", "subtract-within-10", "make-ten"]:
        assert current_point(client, LEARNER_HEADERS) == expected
        example = client.get("/api/example", headers=LEARNER_HEADERS).json()
        assert example["knowledge_point"]["id"] == expected
        assert example["explanation"] == points[expected]["example"]["explanation"]
        for _ in range(n):
            question = client.get("/api/question", headers=LEARNER_HEADERS).json()
            assert question["knowledge_point"]["id"] == expected
            # 题目里不含答案，按知识点顺序提交正确答案（本知识点答案统一为固定值）。
            answer(client, LEARNER_HEADERS, _correct_answer(expected))

    assert current_point(client, LEARNER_HEADERS) == "add-within-20-no-carry"


def _correct_answer(point_id: str) -> str:
    """按内容骨架中该知识点第一道题的答案作答。"""
    answers = {
        "add-within-10": "7",
        "subtract-within-10": "4",
        "make-ten": "14",
        "add-within-20-no-carry": "15",
    }
    return answers[point_id]


def test_progress_is_persisted_and_resumed_by_learner_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """中断后重新打开，凭同一个匿名 ID 回到上次进度。"""
    db_path = tmp_path / "learning.sqlite3"
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(db_path))

    with TestClient(create_app()) as first_session:
        n = first_session.get("/api/progress", headers=LEARNER_HEADERS).json()[
            "questions_per_point"
        ]
        for _ in range(n + 1):
            answer(first_session, LEARNER_HEADERS, "7")
        before = current_point(first_session, LEARNER_HEADERS)
        assert before == "subtract-within-10"

    # 模拟关掉浏览器再打开：新的 TestClient、同一个匿名 ID、同一个 SQLite 文件。
    with TestClient(create_app()) as reopened:
        assert current_point(reopened, LEARNER_HEADERS) == before
        assert reopened.get("/api/question", headers=LEARNER_HEADERS).json()[
            "knowledge_point"
        ]["id"] == before
        assert reopened.get("/api/example", headers=LEARNER_HEADERS).json()[
            "knowledge_point"
        ]["id"] == before


def test_progress_is_isolated_per_learner(client: TestClient) -> None:
    """两个匿名学习者各练各的，进度互不干扰。"""
    n = client.get("/api/progress", headers=LEARNER_HEADERS).json()["questions_per_point"]
    for _ in range(n):
        answer(client, LEARNER_HEADERS, "7")

    assert current_point(client, LEARNER_HEADERS) == "subtract-within-10"
    assert current_point(client, OTHER_HEADERS) == "add-within-10"


def test_progress_reports_completion_after_all_points(client: TestClient) -> None:
    """练完整张图谱后进度标记为完成，继续作答也不报错。"""
    graph = client.get("/api/knowledge-graph").json()
    n = client.get("/api/progress", headers=LEARNER_HEADERS).json()["questions_per_point"]

    for _ in range(len(graph["knowledge_points"]) * n):
        answer(client, LEARNER_HEADERS, "0")

    progress = client.get("/api/progress", headers=LEARNER_HEADERS).json()
    assert progress["completed"] is True
    assert progress["position"] == progress["total_points"]
    assert client.get("/api/question", headers=LEARNER_HEADERS).status_code == 200
