"""指导者端系统日志查询端点（#8 D）。

骨架只建路由壳：路径与函数名按 design.md §3.3 冻结，D 特性在文件内换实现。
写入入口在 ``app.system_log``（骨架已给），查询与筛选归 D。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.accounts import GuideAccount
from app.guide_api import GUIDE


def build_guide_logs_router() -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-logs"])

    @router.get("/logs")
    def list_logs(guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 D 特性填充：按级别 / 事件 / 来源筛选并分页（新在前）。"""
        return {"items": [], "total": 0, "limit": 0, "offset": 0}

    return router
