"""system_log 的写入口（#8 D 的底座）：一行结构化日志 + 一条 logging。

读取与筛选留给 D 特性；这里只保证写入口本身可靠：字段落全、非法级别兜底、
写库失败不影响调用方。
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import pytest

import app.system_log as system_log
from app.db import ensure_schema
from app.system_log import log_event


@pytest.fixture(autouse=True)
def _schema(db_path: Path) -> None:
    ensure_schema()


def _rows(db_path: Path) -> list[dict[str, object]]:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute("SELECT * FROM system_logs ORDER BY id")]
    finally:
        connection.close()


def test_log_event_writes_a_structured_row(db_path: Path) -> None:
    """一行日志带上时间、级别、事件、摘要、详情与来源。"""
    log_event(
        "warning",
        "question_degraded",
        "出题重试耗尽，改为例题变形",
        detail='{"knowledge_point": "add-within-10"}',
        source="coordinator",
    )

    (row,) = _rows(db_path)
    assert row["level"] == "warning"
    assert row["event"] == "question_degraded"
    assert row["message"] == "出题重试耗尽，改为例题变形"
    assert row["detail"] == '{"knowledge_point": "add-within-10"}'
    assert row["source"] == "coordinator"
    assert row["ts"]


def test_log_event_defaults_source_and_detail(db_path: Path) -> None:
    """详情可省、来源默认 app：只给必填三项也是一条完整日志。"""
    log_event("info", "graph_updated", "图谱合并完成")

    (row,) = _rows(db_path)
    assert row["detail"] is None
    assert row["source"] == "app"


def test_illegal_level_falls_back_to_error(db_path: Path) -> None:
    """非法级别按 error 存：宁可多报一条错误，也不静默丢一条日志。"""
    log_event("fatal", "provider_error", "级别写错了")

    (row,) = _rows(db_path)
    assert row["level"] == "error"


def test_log_event_also_emits_a_python_log_record(
    db_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """同时向 app.events 打一条 logging，便于本地/部署侧旁路观测。"""
    with caplog.at_level(logging.ERROR, logger="app.events"):
        log_event("error", "http_5xx", "GET /api/question → 500", source="http")

    assert any(
        record.name == "app.events" and "http_5xx" in record.getMessage()
        for record in caplog.records
    )


def test_write_failure_is_swallowed_and_only_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """库打不开时只累计失败数：日志入口永远不能把调用方带崩。"""
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("占位：让下面的子路径必然打不开", encoding="utf-8")
    monkeypatch.setattr("app.system_log.database_path", lambda: blocker / "learning.sqlite3")

    before = system_log.write_failures
    log_event("info", "graph_updated", "图谱合并完成")  # 不得抛出

    assert system_log.write_failures == before + 1
