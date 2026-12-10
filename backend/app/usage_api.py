"""指导者端 Token 统计端点（#8 C）。

骨架只建路由壳：路径与函数名按 design.md §3.3 冻结，C 特性在文件内换实现。
数据源是 ``llm_calls``（骨架已埋好），这里只负责聚合与下发。
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.accounts import GuideAccount
from app.guide_api import GUIDE


def build_guide_usage_router() -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-usage"])

    @router.get("/token-stats")
    def token_stats(
        days: int = Query(default=30, ge=1, le=90),
        guide: GuideAccount = GUIDE,
    ) -> dict[str, object]:
        """#8 C 特性填充：总量 + 按 agent + 按日（UTC）的调用与 Token 统计。"""
        _ = days
        return {
            "days": days,
            "totals": {
                "calls": 0,
                "failed": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
            "by_agent": [],
            "by_day": [],
        }

    return router
