"""llm_calls 模块的缝隙（#8 C）：一次调用一行、流式只记一次、写失败只计数。

Token 统计的原始数据只在 provider 调用边界产生，落 ``llm_calls`` 后由 C 特性
聚合。这里直接测公共函数与 ``MeteredProvider``：一是记账时机（流式要等迭代
结束），二是「埋点失败绝不让请求失败」这条契约——答题方不该感知轨迹写失败。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

import app.llm_calls as llm_calls
from app.db import ensure_schema
from app.llm_calls import MeteredProvider, record_call
from app.providers.base import (
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMTimeoutError,
    LLMUsage,
    report_usage,
)

_FAKE_USAGE = LLMUsage(prompt_tokens=7, completion_tokens=5, total_tokens=12)


class _UsageProvider(LLMProvider):
    """模拟 DeepSeek 的解析结果：调用中上报一次 usage，正文照常返回。"""

    def __init__(self, *, text: str = "3 + 4 = ?", usage: LLMUsage | None = _FAKE_USAGE) -> None:
        self._text = text
        self._usage = usage

    @property
    def provider_name(self) -> str:
        return "scripted"

    @property
    def model_name(self) -> str:
        return "fake-1"

    def complete(self, request: LLMRequest) -> str:
        if self._usage is not None:
            report_usage(self._usage)
        return self._text

    def stream(self, request: LLMRequest) -> Iterator[str]:
        yield "先看"
        if self._usage is not None:
            report_usage(self._usage)
        yield "例题。"


class _FailingProvider(LLMProvider):
    """一调就抛结构化超时；用来验证 error 行与 provider_error 日志。"""

    @property
    def provider_name(self) -> str:
        return "scripted"

    def complete(self, request: LLMRequest) -> str:
        raise LLMTimeoutError("模拟超时")

    def stream(self, request: LLMRequest) -> Iterator[str]:
        yield "半句"
        raise LLMTimeoutError("模拟中途超时")


@pytest.fixture(autouse=True)
def _schema(db_path: Path) -> None:
    """每张测试独立库并建好表（含 llm_calls / system_logs）。"""
    ensure_schema()


def _rows(db_path: Path) -> list[dict[str, object]]:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute("SELECT * FROM llm_calls ORDER BY id")]
    finally:
        connection.close()


def _has_event(db_path: Path, event: str) -> bool:
    connection = sqlite3.connect(db_path)
    try:
        found = connection.execute("SELECT 1 FROM system_logs WHERE event = ?", (event,)).fetchone()
        return found is not None
    finally:
        connection.close()


def test_successful_call_records_one_ok_row_with_tokens(db_path: Path) -> None:
    """成功调用记一行 ok：provider/model 透传，tokens 取上报值，agent 取请求上的。"""
    provider = MeteredProvider(_UsageProvider())

    text = provider.complete(LLMRequest(system="s", user="u", agent="question_gen"))

    assert text == "3 + 4 = ?"
    (row,) = _rows(db_path)
    assert row["agent"] == "question_gen"
    assert row["provider"] == "scripted"
    assert row["model"] == "fake-1"
    assert row["outcome"] == "ok"
    assert row["error_kind"] is None
    assert (row["prompt_tokens"], row["completion_tokens"], row["total_tokens"]) == (7, 5, 12)
    assert isinstance(row["latency_ms"], int)
    assert row["latency_ms"] >= 0


def test_failed_call_records_error_and_logs_provider_error(db_path: Path) -> None:
    """抛错记一行 error（带 error_kind），并以 system_log 记 provider_error。"""
    provider = MeteredProvider(_FailingProvider())

    with pytest.raises(LLMProviderError):
        provider.complete(LLMRequest(system="s", user="u", agent="tutor"))

    (row,) = _rows(db_path)
    assert row["outcome"] == "error"
    assert row["error_kind"] == "timeout"
    assert (row["prompt_tokens"], row["completion_tokens"], row["total_tokens"]) == (
        None,
        None,
        None,
    )
    assert _has_event(db_path, "provider_error")


def test_stream_records_exactly_one_row_after_iteration(db_path: Path) -> None:
    """流式只在迭代结束后记一次账：中途每一片都不单独开行。"""
    provider = MeteredProvider(_UsageProvider())

    assert list(provider.stream(LLMRequest(system="s", user="u", agent="tutor"))) == [
        "先看",
        "例题。",
    ]

    (row,) = _rows(db_path)
    assert row["outcome"] == "ok"
    assert row["agent"] == "tutor"
    assert row["total_tokens"] == 12


def test_stream_failure_midway_records_error(db_path: Path) -> None:
    """流式中途失败：已发出的片段照常上抛，记账为 error 而不是 ok。"""
    provider = MeteredProvider(_FailingProvider())

    with pytest.raises(LLMProviderError):
        list(provider.stream(LLMRequest(system="s", user="u", agent="tutor")))

    (row,) = _rows(db_path)
    assert row["outcome"] == "error"
    assert row["error_kind"] == "timeout"


def test_missing_usage_stays_null(db_path: Path) -> None:
    """上游没给 usage 就记 NULL，不伪造 0（0 与「没上报」是两件事）。"""
    provider = MeteredProvider(_UsageProvider(usage=None))

    provider.complete(LLMRequest(system="s", user="u"))

    (row,) = _rows(db_path)
    assert row["agent"] == "unknown"
    assert row["outcome"] == "ok"
    assert row["prompt_tokens"] is None
    assert row["completion_tokens"] is None
    assert row["total_tokens"] is None


def test_write_failure_is_swallowed_and_only_counted(
    db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """库不可写时埋点安静失败：调用照常返回，只累计失败数（不阻断答题）。"""
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("占位：让下面的子路径必然打不开", encoding="utf-8")
    monkeypatch.setattr("app.llm_calls.database_path", lambda: blocker / "learning.sqlite3")

    before = llm_calls.write_failures
    record_call(
        llm_calls.LLMCall(
            ts="2026-12-10T00:00:00+00:00",
            agent="question_gen",
            provider="deepseek",
            model="deepseek-chat",
            usage=None,
            outcome="ok",
            error_kind=None,
            latency_ms=3,
        )
    )
    provider = MeteredProvider(_UsageProvider())
    assert provider.complete(LLMRequest(system="s", user="u")) == "3 + 4 = ?"

    assert llm_calls.write_failures == before + 2
