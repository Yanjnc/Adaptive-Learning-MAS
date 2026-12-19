"""课本导入闭环（新知识点题包）：登记 → AI 起草 → 指导者审核 → 合并进图谱并进入学习循环。

观察缝隙都在 HTTP 与图谱加载上：上传教材草案、接受新知识点、生成题包、审核启用后
图谱与学习循环怎么变；坏输出与坏覆盖只在端点或纯函数边界断言。
"""

from __future__ import annotations

import base64
import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.db import database_path
from app.main import create_app
from app.point_package import normalize_package
from app.providers import LLMOutputError, LLMProviderError
from app.providers.fake import ScriptedProvider

GUIDE_CREDENTIALS = {"username": "导师小李", "password": "password123"}
LEARNER_HEADERS = {"X-Learner-Id": "anon-learner"}
LEARNER_CREDENTIALS = {"username": "小明", "password": "mypassword123"}

NEW_POINT_ID = "table-multiplication"
NEW_POINT_NAME = "表内乘法"

DRAFT = {
    "knowledge_points": [
        {
            "name": NEW_POINT_NAME,
            "suggested_id": NEW_POINT_ID,
            "prerequisite_names": ["10以内加法"],
        }
    ],
    "edges": [{"source_id_or_name": "add-within-10", "target_id_or_name": NEW_POINT_ID}],
    "fragments": [{"title": "表内乘法", "text": "教材原文：三四十二。"}],
    "mappings": [{"knowledge_point_id_or_name": NEW_POINT_ID, "fragment_title": "表内乘法"}],
}
DRAFT_OUTPUT = json.dumps(DRAFT, ensure_ascii=False)

PACKAGE = {
    "example": {"stem": "3 × 4 = ?", "explanation": "三四十二，所以 3 × 4 = 12。"},
    "questions": [
        {"stem": "2 × 3 = ?", "answer": 6, "difficulty": "low"},
        {"stem": "4 × 5 = ?", "answer": 20, "difficulty": "medium"},
        {"stem": "6 ÷ 2 = ?", "answer": 3, "difficulty": "high"},
    ],
    "difficulty_bands": {
        "low": {"terms": [2], "max_operand": 5, "max_result": 15},
        "medium": {"terms": [2], "max_operand": 6, "max_result": 25},
        "high": {"terms": [2], "max_operand": 9, "max_result": 20},
    },
}
PACKAGE_OUTPUT = json.dumps(PACKAGE, ensure_ascii=False)
QUESTION_OUTPUT = json.dumps(
    {"stem": "5 × 4 = ?", "answer": 20, "solution": "5 × 4 = 20"}, ensure_ascii=False
)


def register_guide(client: TestClient) -> None:
    response = client.post("/guide/register", json=GUIDE_CREDENTIALS)
    assert response.status_code == 200, response.text


def upload_ok(client: TestClient) -> int:
    content = base64.b64encode("教材内容".encode()).decode("ascii")
    response = client.post(
        "/guide/corpus/uploads", json={"filename": "乘法.txt", "content_base64": content}
    )
    assert response.status_code == 200, response.text
    return cast(int, response.json()["upload_id"])


def drafts_of(client: TestClient, upload_id: int) -> list[dict[str, Any]]:
    response = client.get(f"/guide/corpus/uploads/{upload_id}/drafts")
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json()["items"])


def by_kind(drafts: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [draft for draft in drafts if draft["kind"] == kind]


def accept_draft(client: TestClient, draft_id: int) -> dict[str, Any]:
    response = client.post(f"/guide/corpus/drafts/{draft_id}/accept", json={})
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def register_new_point(client: TestClient) -> int:
    """上传一份教材草案并接受其中的新知识点与先修边；返回上传 ID。"""
    upload_id = upload_ok(client)
    drafts = drafts_of(client, upload_id)
    point = by_kind(drafts, "knowledge_point")[0]
    edge = by_kind(drafts, "edge")[0]
    accept_draft(client, point["id"])
    accept_draft(client, edge["id"])
    return upload_id


def packages_of(client: TestClient) -> list[dict[str, Any]]:
    response = client.get("/guide/corpus/knowledge-points")
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json()["items"])


def graph(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/knowledge-graph")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def graph_ids(client: TestClient) -> set[str]:
    return {point["id"] for point in graph(client)["knowledge_points"]}


def graph_edges(client: TestClient) -> set[tuple[str, str]]:
    return {(edge["source"], edge["target"]) for edge in graph(client)["edges"]}


def logged_events(event: str) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(database_path())) as connection:
        connection.row_factory = sqlite3.Row
        return list(
            connection.execute(
                "SELECT level, event, message, source FROM system_logs WHERE event = ?", (event,)
            )
        )


def package_variant() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(PACKAGE_OUTPUT))


@pytest.fixture
def guide_client(db_path: Path) -> Iterator[TestClient]:
    """登录好的指导者 + 一份教材草案与题包草案的假 provider。"""
    with TestClient(
        create_app(provider=ScriptedProvider([DRAFT_OUTPUT, PACKAGE_OUTPUT, QUESTION_OUTPUT]))
    ) as client:
        register_guide(client)
        yield client


def test_textbook_package_closes_the_loop_into_learning(guide_client: TestClient) -> None:
    """上传 → 登记新点 → 生成题包 → 接受启用 → 图谱出现该点且学习循环能出题。"""
    upload_id = register_new_point(guide_client)
    assert upload_id > 0

    listed = packages_of(guide_client)
    assert len(listed) == 1
    assert listed[0]["knowledge_point_id"] == NEW_POINT_ID
    assert listed[0]["status"] == "missing"
    assert listed[0]["payload"] is None

    generated = guide_client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package")
    assert generated.status_code == 200, generated.text
    package = cast(dict[str, Any], generated.json())
    assert package["status"] == "pending"
    assert package["payload"]["example"]["stem"] == "3 × 4 = ?"
    assert len(package["payload"]["questions"]) == 3
    assert set(package["payload"]["difficulty_bands"]) == {"low", "medium", "high"}

    # 未接受前只登记不启用：图谱里既没有新点，也不合并涉及它的扩展边。
    assert NEW_POINT_ID not in graph_ids(guide_client)
    assert ("add-within-10", NEW_POINT_ID) not in graph_edges(guide_client)

    accepted = guide_client.post(
        f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/accept", json={}
    )
    assert accepted.status_code == 200, accepted.text
    result = cast(dict[str, Any], accepted.json())
    assert result["status"] == "accepted"
    assert result["needs_graph_refresh"] is True
    assert result["reviewed_at"]

    graph_body = graph(guide_client)
    point = next(item for item in graph_body["knowledge_points"] if item["id"] == NEW_POINT_ID)
    assert point["name"] == NEW_POINT_NAME
    assert point["example"]["stem"] == "3 × 4 = ?"
    assert ("add-within-10", NEW_POINT_ID) in graph_edges(guide_client)

    # 绑定学习者并布置任务，验证新知识点确实进入学习循环可出题、可判分。
    registration = guide_client.post(
        "/api/learners/register", headers=LEARNER_HEADERS, json=LEARNER_CREDENTIALS
    )
    assert registration.status_code == 200, registration.text
    bound = guide_client.post(
        "/guide/learners", json={"invite_code": registration.json()["invite_code"]}
    )
    assert bound.status_code == 201, bound.text
    learner_id = cast(str, registration.json()["learner_id"])
    task = guide_client.post(
        "/guide/tasks",
        json={
            "learner_id": learner_id,
            "knowledge_point_id": NEW_POINT_ID,
            "target_count": 1,
        },
    )
    assert task.status_code == 201, task.text

    question_response = guide_client.get("/api/question", headers=LEARNER_HEADERS)
    assert question_response.status_code == 200, question_response.text
    question = cast(dict[str, Any], question_response.json())
    assert question["knowledge_point"]["id"] == NEW_POINT_ID
    assert question["stem"] == "5 × 4 = ?"
    feedback = guide_client.post(
        "/api/answers",
        headers=LEARNER_HEADERS,
        json={"question_id": question["id"], "answer": "20"},
    )
    assert feedback.status_code == 200, feedback.text
    assert feedback.json()["correct"] is True

    listed = packages_of(guide_client)
    assert listed[0]["status"] == "accepted"
    assert listed[0]["payload"]["example"]["stem"] == "3 × 4 = ?"


def test_package_generation_retries_once_then_succeeds(db_path: Path) -> None:
    provider = ScriptedProvider([DRAFT_OUTPUT, "不是 JSON 题包", PACKAGE_OUTPUT])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        register_new_point(client)

        response = client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "pending"
    package_calls = [call for call in provider.calls if call.agent == "point_package"]
    assert len(package_calls) == 2
    assert f"知识点 ID: {NEW_POINT_ID}" in package_calls[0].user


def test_package_generation_degrades_to_503_after_two_bad_outputs(db_path: Path) -> None:
    provider = ScriptedProvider([DRAFT_OUTPUT, "坏题包", "还是坏题包"])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        register_new_point(client)

        response = client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package")

        assert response.status_code == 503
        assert "不可用" in response.json()["detail"]
        assert packages_of(client)[0]["status"] == "missing"
        rows = logged_events("point_package")
        assert rows and rows[-1]["source"] == "corpus"
        assert rows[-1]["level"] == "warning"


def test_package_generation_retries_provider_error_then_succeeds(db_path: Path) -> None:
    """provider 第一次抛错也算一次尝试：重试一次仍可拿到合格题包。"""
    provider = ScriptedProvider([DRAFT_OUTPUT, LLMProviderError("超时"), PACKAGE_OUTPUT])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        register_new_point(client)

        response = client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package")

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "pending"
        package_calls = [call for call in provider.calls if call.agent == "point_package"]
        assert len(package_calls) == 2
        assert logged_events("point_package") == []


def test_package_generation_degrades_to_503_after_two_provider_errors(db_path: Path) -> None:
    """provider 连续报错同样耗尽两次尝试：记一条 point_package 日志并回 503。"""
    provider = ScriptedProvider(
        [DRAFT_OUTPUT, LLMProviderError("超时"), LLMProviderError("仍然超时")]
    )
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        register_new_point(client)

        response = client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package")

        assert response.status_code == 503
        assert "不可用" in response.json()["detail"]
        assert packages_of(client)[0]["status"] == "missing"
        package_calls = [call for call in provider.calls if call.agent == "point_package"]
        assert len(package_calls) == 2
        rows = logged_events("point_package")
        assert len(rows) == 1
        assert rows[0]["source"] == "corpus"
        assert rows[0]["level"] == "warning"


def test_normalize_package_rejects_bad_structure_and_gate() -> None:
    missing_question = package_variant()
    missing_question["questions"] = missing_question["questions"][:2]
    with pytest.raises(LLMOutputError, match="缺少难度档"):
        normalize_package(missing_question, NEW_POINT_ID)

    wrong_answer = package_variant()
    wrong_answer["questions"][0]["answer"] = 7
    with pytest.raises(LLMOutputError, match="校验门"):
        normalize_package(wrong_answer, NEW_POINT_ID)

    prose_example = package_variant()
    prose_example["example"]["stem"] = "三乘四等于几"
    with pytest.raises(LLMOutputError, match="例题"):
        normalize_package(prose_example, NEW_POINT_ID)

    missing_band = package_variant()
    del missing_band["difficulty_bands"]["high"]
    with pytest.raises(LLMOutputError, match="难度带"):
        normalize_package(missing_band, NEW_POINT_ID)


def test_package_error_statuses(db_path: Path) -> None:
    provider = ScriptedProvider([DRAFT_OUTPUT])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        register_new_point(client)

        assert client.post("/guide/corpus/knowledge-points/not-a-point/package").status_code == 404
        assert (
            client.post("/guide/corpus/knowledge-points/add-within-10/package").status_code == 409
        )
        assert (
            client.post("/guide/corpus/knowledge-points/not-a-point/package/accept").status_code
            == 404
        )
        assert (
            client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/accept").status_code
            == 404
        )
        assert (
            client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/reject").status_code
            == 404
        )


def test_reject_then_regenerate_and_accepted_package_is_locked(db_path: Path) -> None:
    provider = ScriptedProvider([DRAFT_OUTPUT, PACKAGE_OUTPUT, PACKAGE_OUTPUT])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        register_new_point(client)

        assert (
            client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package").status_code == 200
        )
        rejected = client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/reject")
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "rejected"
        assert rejected.json()["reviewed_at"]
        assert packages_of(client)[0]["status"] == "rejected"
        assert packages_of(client)[0]["payload"] is not None

        blocked = client.post(
            f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/accept", json={}
        )
        assert blocked.status_code == 409, blocked.text
        assert "拒绝" in blocked.json()["detail"]
        assert packages_of(client)[0]["status"] == "rejected"
        assert NEW_POINT_ID not in graph_ids(client)

        regenerated = client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package")
        assert regenerated.status_code == 200, regenerated.text
        assert regenerated.json()["status"] == "pending"

        accepted = client.post(
            f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/accept", json={}
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["needs_graph_refresh"] is True

        assert (
            client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package").status_code == 409
        )
        assert (
            client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/reject").status_code
            == 409
        )
        again = client.post(
            f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/accept", json={}
        )
        assert again.status_code == 200, again.text
        assert again.json()["needs_graph_refresh"] is False
        assert "已经启用" in again.json()["message"]


def test_accept_revalidates_overrides_and_applies_valid_edit(db_path: Path) -> None:
    provider = ScriptedProvider([DRAFT_OUTPUT, PACKAGE_OUTPUT])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        register_new_point(client)
        assert (
            client.post(f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package").status_code == 200
        )

        bad = client.post(
            f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/accept",
            json={"example": {"stem": "三乘四等于几", "explanation": "改坏例题"}},
        )
        assert bad.status_code == 422
        assert "校验" in bad.json()["detail"]
        assert packages_of(client)[0]["status"] == "pending"
        assert NEW_POINT_ID not in graph_ids(client)

        good = client.post(
            f"/guide/corpus/knowledge-points/{NEW_POINT_ID}/package/accept",
            json={"example": {"stem": "3 × 5 = ?", "explanation": "三五十五"}},
        )
        assert good.status_code == 200, good.text
        point = next(
            item for item in graph(client)["knowledge_points"] if item["id"] == NEW_POINT_ID
        )
        assert point["example"]["stem"] == "3 × 5 = ?"


def test_broken_accepted_package_logs_and_falls_back_to_baseline(db_path: Path) -> None:
    """已接受题包若损坏，图谱加载回退基线并留一行 graph_merged_failed。"""
    now = "2026-01-01T00:00:00+00:00"
    broken_payload = {"example": {"id": "x", "stem": "2 + 3 = ?", "explanation": "缺题与难度带"}}
    with TestClient(create_app(provider=ScriptedProvider([]))) as client:
        with closing(sqlite3.connect(database_path())) as connection, connection:
            connection.execute(
                "INSERT INTO extra_knowledge_points (id, name, created_at) VALUES (?, ?, ?)",
                ("broken-point", "坏题包", now),
            )
            connection.execute(
                "INSERT INTO extra_point_packages "
                "(knowledge_point_id, payload, status, created_at, reviewed_at) "
                "VALUES (?, ?, 'accepted', ?, ?)",
                ("broken-point", json.dumps(broken_payload, ensure_ascii=False), now, now),
            )

        assert "broken-point" not in graph_ids(client)
        rows = logged_events("graph_merged_failed")
        assert rows and rows[-1]["source"] == "content"
        assert rows[-1]["level"] == "warning"


def test_extra_edge_to_unknown_point_is_ignored(db_path: Path) -> None:
    now = "2026-01-01T00:00:00+00:00"
    with TestClient(create_app(provider=ScriptedProvider([]))) as client:
        with closing(sqlite3.connect(database_path())) as connection, connection:
            connection.execute(
                "INSERT INTO extra_graph_edges (source, target, created_at) VALUES (?, ?, ?)",
                ("add-within-10", "ghost-point", now),
            )

        assert ("add-within-10", "ghost-point") not in graph_edges(client)
