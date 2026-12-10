"""Token 用量埋点（#8 C）：每次 provider 调用落一行 ``llm_calls``。

一个逻辑调用一行，成败都记：成功带上游 usage（没给就 NULL），失败带 error_kind；
``RetryingProvider`` 的内部重试不额外拆行，用量取最后一次上报的值。
``MeteredProvider`` 是唯一的记账点——生产 provider 与测试注入的假 provider 都包它，
于是统计口径与实现无关。

写入策略照抄 ``agent_traces``：独立连接、50ms 超时、sqlite 异常吞掉只计数；
埋点失败绝不阻断答题，也不因此回 5xx。
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass

from app import system_log
from app.db import database_path
from app.providers.base import (
    LLMOutputError,
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMTimeoutError,
    LLMUsage,
    collect_usage,
)

logger = logging.getLogger(__name__)

WRITE_TIMEOUT_SECONDS = 0.05

# 写失败计数：只累计、不抛出。仅供观测与测试断言，不进任何响应。
write_failures = 0


@dataclass(frozen=True)
class LLMCall:
    """一行调用记录的内存形态：落库前无 id，读回时带自增主键。"""

    ts: str
    agent: str
    provider: str
    model: str
    usage: LLMUsage | None
    outcome: str
    error_kind: str | None
    latency_ms: int


def record_call(call: LLMCall) -> None:
    """同步写一行调用记录；失败吞掉只计数——统计永远不阻断答题。

    独立连接与 50ms 超时：请求自身的连接可能正持着写锁（判分落库等），
    抢不到锁就放弃，宁可少一行也不让答题等埋点。
    """
    global write_failures
    usage = call.usage
    try:
        with (
            closing(sqlite3.connect(database_path(), timeout=WRITE_TIMEOUT_SECONDS)) as connection,
            connection,
        ):
            connection.execute(
                """
                INSERT INTO llm_calls (
                    ts, agent, provider, model, prompt_tokens, completion_tokens,
                    total_tokens, outcome, error_kind, latency_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    call.ts,
                    call.agent,
                    call.provider,
                    call.model,
                    None if usage is None else usage.prompt_tokens,
                    None if usage is None else usage.completion_tokens,
                    None if usage is None else usage.total_tokens,
                    call.outcome,
                    call.error_kind,
                    call.latency_ms,
                ),
            )
    except sqlite3.Error:
        write_failures += 1
        logger.warning("llm_calls 写入失败（吞掉，不阻断答题）：累计 %d 次", write_failures)


class MeteredProvider(LLMProvider):
    """给任意 provider 叠加 Token 埋点；接口与返回类型不变。

    - 透传 ``provider_name`` / ``model_name``，调用方（含轨迹埋点）看到的仍是内层实现；
    - 计时、收集 usage：成功记 ``ok``，抛错记 ``error`` 并以 ``system_log`` 记一行
      ``provider_error``（level=error），异常原样抛出——记账不改变失败语义；
    - 流式等整段迭代结束才记账，中途失败记 ``error``；调用方提前关闭生成器
      （学习者刷新/关页）不算失败，也不记账。
    """

    def __init__(self, inner: LLMProvider, *, model: str = "") -> None:
        self._inner = inner
        self._model = model

    @property
    def provider_name(self) -> str:
        return self._inner.provider_name

    @property
    def model_name(self) -> str:
        """显式给了 model 就用它（聚合口径可能不同于实现），否则问内层。"""
        return self._model or self._inner.model_name

    def complete(self, request: LLMRequest) -> str:
        started = time.perf_counter()
        collected: list[LLMUsage] = []
        try:
            with collect_usage(collected.append):
                text = self._inner.complete(request)
        except Exception as exc:
            self._record(
                request,
                outcome="error",
                error_kind=_error_kind(exc),
                usage=collected,
                started=started,
            )
            _log_provider_error(request, exc)
            raise
        self._record(request, outcome="ok", error_kind=None, usage=collected, started=started)
        return text

    def stream(self, request: LLMRequest) -> Iterator[str]:
        started = time.perf_counter()
        collected: list[LLMUsage] = []
        chunks = self._inner.stream(request)
        try:
            while True:
                # 每个分片各自开一次收集器，而不是整段套一个 ``with``：流式响应
                # 由 Starlette 在线程池里逐片驱动，每次 ``next()`` 可能落在不同的
                # 上下文副本里，跨片持有 ContextVar token 会「reset 到别的 Context」。
                # 逐片 set/reset 保证上报就在同一上下文内被收下。
                with collect_usage(collected.append):
                    try:
                        chunk = next(chunks)
                    except StopIteration:
                        break
                yield chunk
        except Exception as exc:
            self._record(
                request,
                outcome="error",
                error_kind=_error_kind(exc),
                usage=collected,
                started=started,
            )
            _log_provider_error(request, exc)
            raise
        self._record(request, outcome="ok", error_kind=None, usage=collected, started=started)

    def _record(
        self,
        request: LLMRequest,
        *,
        outcome: str,
        error_kind: str | None,
        usage: list[LLMUsage],
        started: float,
    ) -> None:
        """一次调用一行；usage 取最后一次上报（重试时以最后一次成功为准）。"""
        record_call(
            LLMCall(
                ts=system_log.now_iso(),
                agent=request.agent,
                provider=self.provider_name,
                model=self.model_name,
                usage=usage[-1] if usage else None,
                outcome=outcome,
                error_kind=error_kind,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        )


def _error_kind(exc: BaseException) -> str:
    """失败归类（llm_calls.error_kind）：与轨迹埋点的降级原因同一套粗细。"""
    if isinstance(exc, LLMTimeoutError):
        return "timeout"
    if isinstance(exc, LLMOutputError):
        return "output"
    if isinstance(exc, LLMProviderError):
        return "provider"
    return "unknown"


def _log_provider_error(request: LLMRequest, exc: BaseException) -> None:
    """失败同时进系统日志：Token 统计只看得出「有失败」，原因得去日志里找。"""
    system_log.log_event(
        "error",
        "provider_error",
        f"{request.agent} 调用失败：{exc}",
        detail=f"{type(exc).__name__}: {exc}",
        source="provider",
    )
