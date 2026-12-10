"""教材语料与图谱构建（#8 B）：上传 → AI 草案 → 逐条审核入库。

观察缝隙都在 HTTP 上：上传什么、草案长什么样、接受后图谱与片段怎么变，
全部经端点断言；只有 system_logs 的降级行直接查库——日志查询页属 #8 D，
这里只验「降级事实有据可查」。PDF 抽文本的边界在纯函数级钉住。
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

from app import content
from app.corpus import UnreadableDocument, extract_text
from app.db import database_path
from app.main import create_app
from app.providers.fake import ScriptedProvider

GUIDE_CREDENTIALS = {"username": "导师小李", "password": "password123"}

# 一份合规草案：两个知识点（一个已在基线图谱、一个新点）、一条基线内先修边、
# 两个片段、一条映射。各字段名照 design §4.B 冻结的 JSON 契约。
GOOD_DRAFT = {
    "knowledge_points": [
        {"name": "10以内加法", "suggested_id": "add-within-10", "prerequisite_names": []},
        {
            "name": "20以内加减混合提高",
            "suggested_id": "mixed-advanced",
            "prerequisite_names": ["10以内加法"],
        },
    ],
    "edges": [{"source_id_or_name": "add-within-10", "target_id_or_name": "mixed-within-20"}],
    "fragments": [
        {"title": "第一单元 10以内加法", "text": "教材原文：先数一数，再算一算。"},
        {"title": "第二单元 20以内混合", "text": "教材原文：加减混合要从左往右算。"},
    ],
    "mappings": [
        {"knowledge_point_id_or_name": "add-within-10", "fragment_title": "第一单元 10以内加法"}
    ],
}
GOOD_OUTPUT = json.dumps(GOOD_DRAFT, ensure_ascii=False)

TEXT_WITH_HEADINGS = """第一单元 10以内加法
教材原文：先数一数，一共有几个。
第二单元 减法
教材原文：拿走几个，还剩几个。
"""


def register_guide(client: TestClient) -> None:
    response = client.post("/guide/register", json=GUIDE_CREDENTIALS)
    assert response.status_code == 200, response.text


def upload(client: TestClient, filename: str, data: bytes | str, *, encoded: bool = True) -> Any:
    """以 base64 JSON 上传一份文件；``encoded=False`` 时直接把 content_base64 原样发出。"""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    content = base64.b64encode(raw).decode("ascii") if encoded else data
    return client.post(
        "/guide/corpus/uploads", json={"filename": filename, "content_base64": content}
    )


def upload_ok(
    client: TestClient, filename: str = "课表.txt", data: str = "教材内容"
) -> dict[str, Any]:
    response = upload(client, filename, data)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def drafts_of(client: TestClient, upload_id: int) -> list[dict[str, Any]]:
    response = client.get(f"/guide/corpus/uploads/{upload_id}/drafts")
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json()["items"])


def by_kind(drafts: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [draft for draft in drafts if draft["kind"] == kind]


def accept(client: TestClient, draft_id: int, overrides: dict[str, Any] | None = None) -> Any:
    """请求体就是修改字段本身（平铺），无修改传空对象（design §4.B）。"""
    body = {} if overrides is None else overrides
    return client.post(f"/guide/corpus/drafts/{draft_id}/accept", json=body)


def graph_ids(client: TestClient) -> set[str]:
    response = client.get("/api/knowledge-graph")
    assert response.status_code == 200, response.text
    return {point["id"] for point in response.json()["knowledge_points"]}


def graph_edges(client: TestClient) -> set[tuple[str, str]]:
    response = client.get("/api/knowledge-graph")
    assert response.status_code == 200, response.text
    return {(edge["source"], edge["target"]) for edge in response.json()["edges"]}


def fragments(client: TestClient, point_id: str | None = None) -> list[dict[str, Any]]:
    query = "" if point_id is None else f"?knowledge_point_id={point_id}"
    response = client.get(f"/guide/corpus/fragments{query}")
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json()["items"])


def logged_events(event: str) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(database_path())) as connection:
        connection.row_factory = sqlite3.Row
        return list(
            connection.execute(
                "SELECT level, event, message, source FROM system_logs WHERE event = ?", (event,)
            )
        )


@pytest.fixture
def guide_client(db_path: Path) -> Iterator[TestClient]:
    """登录好的指导者 + 一次合规草案的假 provider。"""
    with TestClient(create_app(provider=ScriptedProvider([GOOD_OUTPUT, GOOD_OUTPUT]))) as client:
        register_guide(client)
        yield client


# ---------- 纯函数：文本抽取 ----------


def test_extract_text_reads_utf8_and_gbk() -> None:
    assert extract_text("课文.txt", "第一课：加法".encode()) == "第一课：加法"
    assert extract_text("课文.txt", "第一课：加法".encode("gbk")) == "第一课：加法"


def test_extract_text_rejects_unsupported_extension() -> None:
    with pytest.raises(UnreadableDocument, match="支持"):
        extract_text("lesson.docx", b"whatever")


def test_extract_text_rejects_oversized_file() -> None:
    with pytest.raises(UnreadableDocument, match="2 MB"):
        extract_text("big.txt", b"a" * (2 * 1024 * 1024 + 1))


def test_extract_text_truncates_to_100k_characters() -> None:
    assert len(extract_text("long.md", b"a" * 100_001)) == 100_000


def test_extract_text_rejects_broken_pdf() -> None:
    with pytest.raises(UnreadableDocument, match="文字版"):
        extract_text("scan.pdf", "%PDF-1.4\n这不是真的 PDF 结构\n".encode())


# ---------- 上传 ----------


def test_corpus_endpoints_require_guide_session(client: TestClient) -> None:
    assert client.post("/guide/corpus/uploads", json={}).status_code == 401
    assert client.get("/guide/corpus/uploads").status_code == 401
    assert client.get("/guide/corpus/fragments").status_code == 401


def test_upload_txt_creates_typed_drafts(guide_client: TestClient) -> None:
    body = upload_ok(guide_client, "课表.txt", TEXT_WITH_HEADINGS)

    assert body["upload_id"] > 0
    assert body["filename"] == "课表.txt"
    assert body["degraded"] is False
    drafts = cast(list[dict[str, Any]], body["drafts"])
    assert len(drafts) == 6
    assert len(by_kind(drafts, "knowledge_point")) == 2
    assert len(by_kind(drafts, "edge")) == 1
    assert len(by_kind(drafts, "fragment")) == 2
    assert len(by_kind(drafts, "mapping")) == 1
    assert all(draft["status"] == "pending" for draft in drafts)
    assert drafts_of(guide_client, body["upload_id"]) == drafts


def test_upload_markdown_lists_uploads_newest_first(guide_client: TestClient) -> None:
    first = upload_ok(guide_client, "甲.md", "# 第一课\n内容")
    second = upload_ok(guide_client, "乙.md", "# 第二课\n内容")

    response = guide_client.get("/guide/corpus/uploads")
    assert response.status_code == 200, response.text
    listing = cast(dict[str, Any], response.json())
    assert listing["total"] == 2
    assert [item["id"] for item in listing["items"]] == [second["upload_id"], first["upload_id"]]
    assert listing["items"][0]["filename"] == "乙.md"


def test_upload_rejects_invalid_base64(guide_client: TestClient) -> None:
    response = upload(guide_client, "课表.txt", "这不是 base64!!", encoded=False)

    assert response.status_code == 400
    assert "base64" in response.json()["detail"]


def test_upload_rejects_unsupported_extension(guide_client: TestClient) -> None:
    response = upload(guide_client, "课表.docx", "内容")

    assert response.status_code == 422
    assert "支持" in response.json()["detail"]


def test_upload_rejects_unreadable_pdf(guide_client: TestClient) -> None:
    response = upload(guide_client, "扫描件.pdf", b"%PDF-1.4\n junk\n")

    assert response.status_code == 422
    assert "文字版" in response.json()["detail"]


def test_upload_with_bad_llm_output_degrades_to_heading_fragments(db_path: Path) -> None:
    provider = ScriptedProvider(["不是 JSON", "还不是 JSON"])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        body = upload_ok(client, "课表.txt", TEXT_WITH_HEADINGS)

        assert body["degraded"] is True
        drafts = cast(list[dict[str, Any]], body["drafts"])
        assert {draft["kind"] for draft in drafts} == {"fragment"}
        titles = [draft["payload"]["title"] for draft in drafts]
        assert titles == ["第一单元 10以内加法", "第二单元 减法"]
        assert len(provider.calls) == 2  # 首次 + 重试一次
        assert provider.calls[0].agent == "corpus_extract"

        rows = logged_events("corpus_extract")
        assert rows and rows[-1]["source"] == "corpus"
        assert rows[-1]["level"] == "warning"


def test_upload_retries_once_then_succeeds(db_path: Path) -> None:
    provider = ScriptedProvider(["坏 JSON", GOOD_OUTPUT])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        body = upload_ok(client, "课表.txt", TEXT_WITH_HEADINGS)

        assert body["degraded"] is False
        assert len(provider.calls) == 2
        assert len(cast(list[dict[str, Any]], body["drafts"])) == 6


# ---------- 逐条审核：片段 ----------


def test_accept_fragment_stores_and_exposes_it(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    fragment_draft = by_kind(drafts_of(guide_client, upload_id), "fragment")[0]

    response = accept(guide_client, fragment_draft["id"])
    assert response.status_code == 200, response.text
    result = cast(dict[str, Any], response.json())
    assert result["status"] == "accepted"
    assert result["needs_graph_refresh"] is False

    items = fragments(guide_client)
    assert len(items) == 1
    assert items[0]["title"] == "第一单元 10以内加法"
    assert items[0]["knowledge_point_ids"] == []


def test_accept_fragment_with_overrides_uses_edited_fields(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    fragment_draft = by_kind(drafts_of(guide_client, upload_id), "fragment")[0]

    result = accept(
        guide_client,
        fragment_draft["id"],
        {"title": "改过的标题", "text": "改过的正文"},
    ).json()
    assert result["status"] == "accepted"

    items = fragments(guide_client)
    assert items[0]["title"] == "改过的标题"
    assert items[0]["text"] == "改过的正文"


# ---------- 逐条审核：知识点 ----------


def test_accept_existing_knowledge_point_marks_already_in_graph(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    point = by_kind(drafts_of(guide_client, upload_id), "knowledge_point")[0]

    result = accept(guide_client, point["id"]).json()

    assert result["status"] == "accepted"
    assert result["already_in_graph"] is True
    assert result["needs_graph_refresh"] is False


def test_accept_new_knowledge_point_registers_but_never_enters_graph(
    guide_client: TestClient,
) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    point = next(
        draft
        for draft in by_kind(drafts_of(guide_client, upload_id), "knowledge_point")
        if draft["payload"]["suggested_id"] == "mixed-advanced"
    )

    result = accept(guide_client, point["id"]).json()

    assert result["status"] == "accepted"
    assert result["already_in_graph"] is False
    assert "例题" in result["message"] and "练习" in result["message"]
    assert "mixed-advanced" not in graph_ids(guide_client)


# ---------- 逐条审核：先修边 ----------


def test_accept_edge_applies_to_graph_immediately(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    edge = by_kind(drafts_of(guide_client, upload_id), "edge")[0]
    new_edge = ("add-within-10", "mixed-within-20")
    assert new_edge not in graph_edges(guide_client)

    result = accept(guide_client, edge["id"]).json()

    assert result["status"] == "accepted"
    assert result["needs_graph_refresh"] is True
    assert new_edge in graph_edges(guide_client)


def test_invalidate_graph_cache_keeps_accepted_edges_visible(guide_client: TestClient) -> None:
    """契约要求提供 content.invalidate_graph_cache()（design §4.B）。

    本实现刻意不缓存图谱（每次重读 JSON + 几行边），失效入口是空操作；
    调用它之后，刚接受的边仍必须即时可见，不能因此退回旧图。
    """
    upload_id = upload_ok(guide_client)["upload_id"]
    edge = by_kind(drafts_of(guide_client, upload_id), "edge")[0]
    assert accept(guide_client, edge["id"]).json()["needs_graph_refresh"] is True

    content.invalidate_graph_cache()

    assert ("add-within-10", "mixed-within-20") in graph_edges(guide_client)


def test_accept_edge_with_reversed_direction_reports_cycle(db_path: Path) -> None:
    cyclic = dict(GOOD_DRAFT)
    cyclic["edges"] = [
        {"source_id_or_name": "mixed-within-20", "target_id_or_name": "add-within-10"}
    ]
    provider = ScriptedProvider([json.dumps(cyclic, ensure_ascii=False)])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        upload_id = upload_ok(client)["upload_id"]
        edge = by_kind(drafts_of(client, upload_id), "edge")[0]

        response = accept(client, edge["id"])

    assert response.status_code == 422
    assert "环" in response.json()["detail"]


def test_accept_edge_involving_new_points_rejects_cycle(db_path: Path) -> None:
    """两端都是新点时也要验环：A→B 入库后，反向 B→A 必须 422（design §4.B）。"""
    cyclic = dict(GOOD_DRAFT)
    cyclic["knowledge_points"] = [
        {"name": "新点甲", "suggested_id": "new-a", "prerequisite_names": []},
        {"name": "新点乙", "suggested_id": "new-b", "prerequisite_names": []},
    ]
    cyclic["edges"] = [
        {"source_id_or_name": "new-a", "target_id_or_name": "new-b"},
        {"source_id_or_name": "new-b", "target_id_or_name": "new-a"},
    ]
    provider = ScriptedProvider([json.dumps(cyclic, ensure_ascii=False)])
    with TestClient(create_app(provider=provider)) as client:
        register_guide(client)
        upload_id = upload_ok(client)["upload_id"]
        drafts = drafts_of(client, upload_id)
        points = by_kind(drafts, "knowledge_point")
        edges = by_kind(drafts, "edge")
        assert len(points) == 2 and len(edges) == 2
        for point in points:
            assert accept(client, point["id"]).status_code == 200

        first = accept(client, edges[0]["id"])
        second = accept(client, edges[1]["id"])

    assert first.status_code == 200, first.text
    assert second.status_code == 422
    assert "环" in second.json()["detail"]


def test_accept_edge_accepts_edited_endpoints(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    edge = by_kind(drafts_of(guide_client, upload_id), "edge")[0]

    result = accept(
        guide_client,
        edge["id"],
        {"source": "subtract-within-10", "target": "mixed-within-20"},
    ).json()

    assert result["status"] == "accepted"
    assert ("subtract-within-10", "mixed-within-20") in graph_edges(guide_client)


# ---------- 逐条审核：映射 ----------


def test_accept_mapping_requires_an_accepted_fragment(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    drafts = drafts_of(guide_client, upload_id)
    mapping = by_kind(drafts, "mapping")[0]
    fragment = by_kind(drafts, "fragment")[0]

    rejected = accept(guide_client, mapping["id"])
    assert rejected.status_code == 422
    assert "片段" in rejected.json()["detail"]

    accept(guide_client, fragment["id"])
    result = accept(guide_client, mapping["id"]).json()
    assert result["status"] == "accepted"

    linked = fragments(guide_client, "add-within-10")
    assert len(linked) == 1
    assert linked[0]["knowledge_point_ids"] == ["add-within-10"]


def test_accept_mapping_to_unknown_knowledge_point_is_rejected(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    drafts = drafts_of(guide_client, upload_id)
    accept(guide_client, by_kind(drafts, "fragment")[0]["id"])
    mapping = by_kind(drafts, "mapping")[0]

    response = accept(guide_client, mapping["id"], {"knowledge_point_id_or_name": "not-a-point"})

    assert response.status_code == 422
    assert "知识点" in response.json()["detail"]


# ---------- 审核状态机 ----------


def test_reject_then_accept_again_is_allowed(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    fragment = by_kind(drafts_of(guide_client, upload_id), "fragment")[0]

    first = guide_client.post(f"/guide/corpus/drafts/{fragment['id']}/reject")
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "rejected"
    assert first.json()["reviewed_at"]

    again = guide_client.post(f"/guide/corpus/drafts/{fragment['id']}/reject")
    assert again.status_code == 200, again.text

    accepted = accept(guide_client, fragment["id"]).json()
    assert accepted["status"] == "accepted"
    assert accepted["reviewed_at"]


def test_reject_accepted_draft_is_conflict(guide_client: TestClient) -> None:
    upload_id = upload_ok(guide_client)["upload_id"]
    fragment = by_kind(drafts_of(guide_client, upload_id), "fragment")[0]
    accept(guide_client, fragment["id"])

    response = guide_client.post(f"/guide/corpus/drafts/{fragment['id']}/reject")

    assert response.status_code == 409
    assert "接受" in response.json()["detail"]


def test_accept_unknown_draft_is_not_found(guide_client: TestClient) -> None:
    assert accept(guide_client, 9999).status_code == 404
    assert guide_client.get("/guide/corpus/uploads/9999/drafts").status_code == 404
