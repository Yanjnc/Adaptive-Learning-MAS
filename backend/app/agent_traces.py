"""Agent 轨迹埋点（issue #13，trace schema v0）：provider 调用边界的结构化轨迹。

主路径与降级路径都埋点：出题/Tutor 每次 provider 调用各记一行；重试耗尽
改用例题变形（provider=fallback）、Tutor 故障换成兜底提示（协调者补记一行
provider=fallback）、Tutor 泄题护栏命中（换成兜底提示）也各记一行 degraded
——时间线上「失败」与「最后用了兜底」都看得见。泄题那条自己已落兜底提示，
不再另补兜底行，免得一次答疑像是降级了两回。落 ``agent_traces``
表，经 ``GET /guide/trace`` 只读下发（导师评审用）。字段契约（13 字段、三约束）
见 issue #13，此处只复述与实现强相关的两条：

- outcome 语义与 README 的降级契约同源——ok = provider 产出可用结果；
  failed = 产出被校验门拒绝（该次尝试失败，会重试）；degraded = provider
  不可用（缺 key、故障、空回复）或走了兜底（例题变形、泄题护栏），与响应里
  的 ``degraded: true`` 对应。
- output_summary 与 degraded_reason 由后端生成并截断成摘要，前端不参与、
  不补全；``outcome=degraded`` 时 ``degraded_reason`` 必填（契约约束）。

写入策略（issue #13 锁定）：独立连接、同步写、50ms 超时；任何 sqlite 异常
吞掉只计失败数，绝不阻断答题。
"""

from __future__ import annotations

import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.db import connect, database_path

logger = logging.getLogger(__name__)

WRITE_TIMEOUT_SECONDS = 0.05
SUMMARY_MAX_CHARS = 120
REASON_MAX_CHARS = 200

# 埋点写失败计数：只累计、不抛出。仅供观测与测试断言，不进任何响应。
write_failures = 0


@dataclass(frozen=True)
class TraceContext:
    """一次 agent 调用的归属：哪个 agent、为谁（学习者）、就哪道题。

    由协调者构造（只有它同时知道学习者、题目与知识点），传给出题/答疑的
    调用边界；agent 用字符串而非库枚举，4 个月周期加新 agent 不用改表。
    """

    agent: str
    learner_id: str
    question_id: str
    knowledge_point: str
    difficulty: str
    input_kind: str


@dataclass(frozen=True)
class AgentTrace:
    """一行轨迹的内存形态：落库前无 id，读回时带上自增主键。"""

    ts: str
    context: TraceContext
    attempt: int
    outcome: str
    degraded_reason: str | None
    provider: str
    latency_ms: int
    output_summary: str
    id: int | None = field(default=None)


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def elapsed_ms(started: float) -> int:
    """从 ``started = time.perf_counter()`` 起的毫秒数（调用边界计时用）。"""
    return int((time.perf_counter() - started) * 1000)


def record_trace(trace: AgentTrace) -> None:
    """同步写一行轨迹；失败吞掉只计数——埋点永远不阻断答题。

    用独立连接与 50ms 超时：请求自身的连接可能正持着写锁（判分落库等），
    轨迹抢不到锁就放弃，宁可少一行也不让答题等轨迹。
    """
    global write_failures
    try:
        with (
            closing(sqlite3.connect(database_path(), timeout=WRITE_TIMEOUT_SECONDS)) as connection,
            connection,
        ):
            connection.execute(
                """
                INSERT INTO agent_traces (
                    ts, learner_id, agent, question_id, knowledge_point, difficulty,
                    attempt, outcome, degraded_reason, provider, latency_ms,
                    input_kind, output_summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace.ts,
                    trace.context.learner_id,
                    trace.context.agent,
                    trace.context.question_id,
                    trace.context.knowledge_point,
                    trace.context.difficulty,
                    trace.attempt,
                    trace.outcome,
                    _clip(trace.degraded_reason, REASON_MAX_CHARS),
                    trace.provider,
                    trace.latency_ms,
                    trace.context.input_kind,
                    _clip(trace.output_summary, SUMMARY_MAX_CHARS),
                ),
            )
    except sqlite3.Error:
        write_failures += 1
        logger.warning("agent_traces 写入失败（吞掉，不阻断答题）：累计 %d 次", write_failures)


def record_outcome(
    context: TraceContext | None,
    *,
    attempt: int,
    started: float,
    provider: str,
    outcome: str,
    degraded_reason: str | None,
    output_summary: str,
) -> None:
    """provider 调用边界的统一记账：一次调用（返回或抛错处）记一行。

    ``context`` 为 None 表示这次调用没接埋点（单测直调智能体的老路径），
    安静跳过；否则按 outcome 语义记账——ok = 产出可用结果；failed = 产出被
    校验门拒绝（degraded_reason 如实记拒绝原因）；degraded = provider 不可用
    （缺 key、故障、空回复），degraded_reason 必填（契约约束）。
    """
    if context is None:
        return
    record_trace(
        AgentTrace(
            ts=now_iso(),
            context=context,
            attempt=attempt,
            outcome=outcome,
            degraded_reason=degraded_reason,
            provider=provider,
            latency_ms=elapsed_ms(started),
            output_summary=output_summary,
        )
    )


def traces_for(limit: int, learner_id: str | None = None) -> list[AgentTrace]:
    """读轨迹：按落库顺序倒序（新在前），可按学习者过滤；供 /guide/trace。"""
    query = "SELECT * FROM agent_traces"
    parameters: list[str | int] = []
    if learner_id:
        query += " WHERE learner_id = ?"
        parameters.append(learner_id)
    query += " ORDER BY id DESC LIMIT ?"
    parameters.append(limit)
    with closing(connect()) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [
        AgentTrace(
            id=int(row["id"]),
            ts=str(row["ts"]),
            context=TraceContext(
                agent=str(row["agent"]),
                learner_id=str(row["learner_id"]),
                question_id=str(row["question_id"]),
                knowledge_point=str(row["knowledge_point"]),
                difficulty=str(row["difficulty"]),
                input_kind=str(row["input_kind"]),
            ),
            attempt=int(row["attempt"]),
            outcome=str(row["outcome"]),
            degraded_reason=(
                None if row["degraded_reason"] is None else str(row["degraded_reason"])
            ),
            provider=str(row["provider"]),
            latency_ms=int(row["latency_ms"]),
            output_summary=str(row["output_summary"]),
        )
        for row in rows
    ]


def _clip(text: str | None, limit: int) -> str | None:
    """摘要截断：契约要求只存摘要，超长的原因/总结在这里裁齐。"""
    if text is None:
        return None
    return text if len(text) <= limit else f"{text[: limit - 1]}…"
