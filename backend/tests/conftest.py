import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

CONTENT_PATH = Path(__file__).resolve().parents[1] / "app" / "data" / "knowledge_graph.json"


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """每张测试用独立 SQLite 文件，避免答题记录串味。"""
    path = tmp_path / "learning.sqlite3"
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(path))
    return path


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def answer_key() -> dict[str, int]:
    """题库答案册：题目 ID → 正确答案。

    答案不下发给前端，测试里的「会做题的学习者」直接读内容文件查答案，
    不在测试里再抄一份题库。
    """
    content = json.loads(CONTENT_PATH.read_text(encoding="utf-8"))
    return {
        question["id"]: question["answer"]
        for point in content["knowledge_points"]
        for question in point["questions"]
    }


class Learner:
    """在 HTTP 缝隙上扮演学习者：按题库答案册作答，只经端点观察循环行为。

    答案册是唯一知道正确答案的地方，所以「答对/答错」都靠它换算，测试不必
    抄题库、也不必碰后端内部函数。
    """

    def __init__(self, client: TestClient, answer_key: Mapping[str, int]) -> None:
        self._client = client
        self._answer_key = answer_key

    def question(self, headers: dict[str, str]) -> dict[str, Any]:
        """当前该答的题（含知识点与难度档，不含答案）。"""
        return self._get("/api/question", headers)

    def submit(self, headers: dict[str, str], answer: str) -> dict[str, Any]:
        response = self._client.post("/api/answers", headers=headers, json={"answer": answer})
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    def answer_correctly(self, headers: dict[str, str]) -> dict[str, Any]:
        """把当前这道题答对。"""
        question = self.question(headers)
        return self.submit(headers, str(self._answer_key[question["id"]]))

    def answer_wrongly(self, headers: dict[str, str]) -> dict[str, Any]:
        """把当前这道题答错（正确答案加一，必然不等于答案）。"""
        question = self.question(headers)
        return self.submit(headers, str(self._answer_key[question["id"]] + 1))

    def progress(self, headers: dict[str, str]) -> dict[str, Any]:
        return self._get("/api/progress", headers)

    def mastery(self, headers: dict[str, str]) -> dict[str, float | None]:
        """各知识点掌握度，按知识图谱顺序；None 表示还没练过。"""
        entries = self.progress(headers)["mastery"]
        return {
            entry["knowledge_point"]["id"]: entry["mastery"]
            for entry in cast(list[dict[str, Any]], entries)
        }

    def difficulty(self, headers: dict[str, str]) -> str:
        """下一道题的难度档：low / medium / high。"""
        return cast(str, self.question(headers)["difficulty"])

    def records(self, headers: dict[str, str]) -> list[dict[str, Any]]:
        return cast(list[dict[str, Any]], self._get("/api/answers", headers))

    def _get(self, path: str, headers: dict[str, str]) -> dict[str, Any]:
        response = self._client.get(path, headers=headers)
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())


@pytest.fixture
def learner(client: TestClient, answer_key: dict[str, int]) -> Learner:
    return Learner(client, answer_key)
