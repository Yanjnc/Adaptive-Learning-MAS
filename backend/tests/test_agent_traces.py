"""agent_traces 模块的缝隙：写失败吞噬、摘要截断、读写回环（#13）。

「埋点失败吞掉只计数、绝不阻断答题」是有意不经 HTTP 观察的行为（答题方根本
不该感知到轨迹写失败），只能在模块公共函数上直接测。读写回环用的
``record_trace``/``traces_for`` 正是 /guide/trace 下发的那一对。
"""

from __future__ import annotations

from pathlib import Path

import pytest

import app.agent_traces as agent_traces
from app.agent_traces import (
    REASON_MAX_CHARS,
    SUMMARY_MAX_CHARS,
    TraceContext,
    record_trace,
    traces_for,
)
from app.db import ensure_schema


def context(**overrides: str) -> TraceContext:
    """一行轨迹的归属；overrides 换字段，默认是一名学习者的出题调用。"""
    values: dict[str, str] = {
        "agent": "question_gen",
        "learner_id": "learner-a",
        "question_id": "gen:add-within-10:medium:0",
        "knowledge_point": "add-within-10",
        "difficulty": "medium",
        "input_kind": "question_generation",
    }
    values.update(overrides)
    return TraceContext(**values)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _schema(db_path: Path) -> None:
    """每张测试独立库并建好表（含 agent_traces）。"""
    ensure_schema()


def write(outcome: str = "ok", attempt: int = 0, **overrides: str) -> None:
    """记一行可直接落库的轨迹：调用边界已在 HTTP 测试里覆盖，这里只管读写。"""
    record_trace(
        agent_traces.AgentTrace(
            ts="2026-12-10T00:00:00+00:00",
            context=context(**overrides),
            attempt=attempt,
            outcome=outcome,
            degraded_reason="未配置 DEEPSEEK_API_KEY" if outcome == "degraded" else None,
            provider="missing_key" if outcome == "degraded" else "scripted",
            latency_ms=5,
            output_summary="3 + 4 = ?",
        )
    )


def test_roundtrip_orders_newest_first_and_filters_by_learner(db_path: Path) -> None:
    """读写回环：新行在前；learner_id 过滤只留这一位（/guide/trace 同一条路）。"""
    write()
    write(learner_id="learner-b")
    write(attempt=1)  # 最新一行

    traces = traces_for(limit=10)
    assert [trace.attempt for trace in traces] == [1, 0, 0]
    assert all(trace.id is not None for trace in traces)

    only_b = traces_for(limit=10, learner_id="learner-b")
    assert len(only_b) == 1
    assert only_b[0].context.learner_id == "learner-b"

    assert [trace.attempt for trace in traces_for(limit=1)] == [1]


def test_summary_and_reason_are_clipped_to_contract_limits(db_path: Path) -> None:
    """只存摘要：超长的产出与原因按契约上限裁齐，恰好上限的原样保留。"""
    long_stem = "题" * (SUMMARY_MAX_CHARS + 50)
    long_reason = "原因" * (REASON_MAX_CHARS + 50)
    record_trace(
        agent_traces.AgentTrace(
            ts="2026-12-10T00:00:00+00:00",
            context=context(),
            attempt=0,
            outcome="degraded",
            degraded_reason=long_reason,
            provider="missing_key",
            latency_ms=1,
            output_summary=long_stem,
        )
    )

    (trace,) = traces_for(limit=1)
    assert len(trace.output_summary) == SUMMARY_MAX_CHARS
    assert trace.output_summary.endswith("…")
    assert len(trace.degraded_reason) == REASON_MAX_CHARS
    assert trace.degraded_reason is not None and trace.degraded_reason.endswith("…")

    exact = "答" * SUMMARY_MAX_CHARS
    record_trace(
        agent_traces.AgentTrace(
            ts="2026-12-10T00:00:01+00:00",
            context=context(),
            attempt=0,
            outcome="ok",
            degraded_reason=None,
            provider="scripted",
            latency_ms=1,
            output_summary=exact,
        )
    )
    assert traces_for(limit=1)[0].output_summary == exact


def test_write_failure_is_swallowed_and_only_counted(
    db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """库不可写时埋点安静失败：不抛异常、答题不受影响，只累计失败数。

    database_path 指向一个父级是普通文件的路径，SQLite 打开即报错——这是
    「50ms 超时、try/except 吞异常只计失败数」契约的极端形态。
    """
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("占位：让下面的子路径必然打不开", encoding="utf-8")
    monkeypatch.setattr(
        "app.agent_traces.database_path", lambda: blocker / "learning.sqlite3"
    )

    before = agent_traces.write_failures
    write()  # 不得抛出：埋点永远不阻断答题

    assert agent_traces.write_failures == before + 1
    assert traces_for(limit=10) == []
