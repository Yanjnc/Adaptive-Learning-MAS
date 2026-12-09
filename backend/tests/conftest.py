"""HTTP 测试夹具：注入假出题 provider，按假 provider 的响应作答。

``Learner`` 不再读硬编码题库：它先经端点取题，再用假 provider 记下的
「题面 → 答案」作答。答案因此只来自 provider 缝隙上的响应，练习流换成
LLM 生成的变式题后，测试仍只经 HTTP 观察行为。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """每张测试用独立 SQLite 文件，避免答题记录串味。"""
    path = tmp_path / "learning.sqlite3"
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(path))
    return path


@pytest.fixture
def provider() -> ReferenceVariantProvider:
    """假出题 provider：返回参考题的合法变式，并记下题面答案。"""
    return ReferenceVariantProvider()


@pytest.fixture
def client(db_path: Path, provider: ReferenceVariantProvider) -> Iterator[TestClient]:
    with TestClient(create_app(provider=provider)) as test_client:
        yield test_client


class Learner:
    """在 HTTP 缝隙上扮演学习者：按假 provider 的题面答案作答。

    题面来自端点、答案来自假 provider 的响应，所以「答对/答错」都靠它换算，
    测试不必抄题库、也不必碰后端内部函数。
    """

    def __init__(self, client: TestClient, provider: ReferenceVariantProvider) -> None:
        self._client = client
        self._provider = provider

    def question(self, headers: dict[str, str]) -> dict[str, Any]:
        """当前该答的题（含知识点与难度档，不含答案）。"""
        return self._get("/api/question", headers)

    def submit(self, headers: dict[str, str], question_id: str, answer: str) -> dict[str, Any]:
        """就指定那道题交卷；``question_id`` 必须是当前题的 ID，否则后端回 409。"""
        response = self._client.post(
            "/api/answers", headers=headers, json={"question_id": question_id, "answer": answer}
        )
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    def answer_correctly(self, headers: dict[str, str]) -> dict[str, Any]:
        """把当前这道题答对。"""
        question = self.question(headers)
        return self.submit(
            headers, question["id"], str(self._provider.answer_for(question["stem"]))
        )

    def answer_wrongly(self, headers: dict[str, str]) -> dict[str, Any]:
        """把当前这道题答错（正确答案加一，必然不等于答案）。"""
        question = self.question(headers)
        return self.submit(
            headers, question["id"], str(self._provider.answer_for(question["stem"]) + 1)
        )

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
def learner(client: TestClient, provider: ReferenceVariantProvider) -> Learner:
    return Learner(client, provider)
