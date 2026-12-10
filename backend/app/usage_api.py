"""指导者端 Token 统计端点（#8 C）：``GET /guide/token-stats``。

数据源是骨架埋好的 ``llm_calls``，聚合口径与补零在 ``usage_stats`` 里；这里只做
参数校验、鉴权与下发。响应模型放在本文件——``schemas.py`` 是共享文件，本特性
不往那里加东西（design §2 文件归属）。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.accounts import GuideAccount
from app.guide_api import GUIDE
from app.usage_stats import (
    DEFAULT_DAYS,
    MAX_DAYS,
    MIN_DAYS,
    AgentUsage,
    TokenStats,
    TokenTotals,
    summarise,
)


class TokenTotalsOut(BaseModel):
    calls: int
    failed: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class AgentUsageOut(BaseModel):
    agent: str
    calls: int
    failed: int
    total_tokens: int
    prompt_tokens: int
    completion_tokens: int


class DayUsageOut(BaseModel):
    date: str
    calls: int
    total_tokens: int


class TokenStatsOut(BaseModel):
    """总量 + 按 agent + 按日的三块聚合；前端直接按这三个键渲染，不自己补算。"""

    days: int
    totals: TokenTotalsOut
    by_agent: list[AgentUsageOut]
    by_day: list[DayUsageOut]

    @classmethod
    def from_stats(cls, stats: TokenStats) -> TokenStatsOut:
        return cls(
            days=stats.days,
            totals=_totals_out(stats.totals),
            by_agent=[_agent_out(entry) for entry in stats.by_agent],
            by_day=[
                DayUsageOut(date=entry.date, calls=entry.calls, total_tokens=entry.total_tokens)
                for entry in stats.by_day
            ],
        )


def _totals_out(totals: TokenTotals) -> TokenTotalsOut:
    return TokenTotalsOut(
        calls=totals.calls,
        failed=totals.failed,
        prompt_tokens=totals.prompt_tokens,
        completion_tokens=totals.completion_tokens,
        total_tokens=totals.total_tokens,
    )


def _agent_out(entry: AgentUsage) -> AgentUsageOut:
    return AgentUsageOut(
        agent=entry.agent,
        calls=entry.calls,
        failed=entry.failed,
        total_tokens=entry.total_tokens,
        prompt_tokens=entry.prompt_tokens,
        completion_tokens=entry.completion_tokens,
    )


def build_guide_usage_router() -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-usage"])

    @router.get("/token-stats", response_model=TokenStatsOut)
    def token_stats(
        days: int = Query(default=DEFAULT_DAYS),
        guide: GuideAccount = GUIDE,
    ) -> TokenStatsOut:
        """总量 + 按 agent + 按日（UTC）的调用与 Token 统计。

        ``days`` 只收 1–90 的整数：非整数由 FastAPI 回 422，越界在这里回 422
        并给中文原因——指导者端看到的错误提示要是人话。
        """
        _ = guide  # 鉴权已在依赖里完成，端点本身不按人过滤——统计是全系统口径。
        if not MIN_DAYS <= days <= MAX_DAYS:
            raise HTTPException(
                status_code=422, detail=f"统计天数要在 {MIN_DAYS}–{MAX_DAYS} 天之间"
            )
        return TokenStatsOut.from_stats(summarise(days))

    return router
