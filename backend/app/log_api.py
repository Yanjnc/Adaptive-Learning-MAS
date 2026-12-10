"""指导者端系统日志查询端点（#8 D）。

路径与函数名按 design.md §3.3 冻结：``GET /guide/logs``，鉴权沿用指导者会话
（``GUIDE``）。响应模型放在本文件——``schemas.py`` 是别人管的学习者端/指导者端
共享契约，日志页的三四个字段没必要挤进去。

参数校验在这一层做，回中文 422：越界与非法级别要一眼看懂，而不是把 FastAPI
默认的英文枚举说明丢给家长。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.accounts import GuideAccount
from app.guide_api import GUIDE
from app.log_query import DEFAULT_LIMIT, MAX_LIMIT, query
from app.system_log import LEVELS


class LogItemOut(BaseModel):
    """一行日志的对外形态：与表字段同名，前端据此渲染。"""

    id: int
    ts: str
    level: str
    event: str
    message: str
    detail: str | None
    source: str


class LogPageOut(BaseModel):
    """一页日志：``total`` 是筛选后的总数，前端翻页靠它。"""

    items: list[LogItemOut]
    total: int
    limit: int
    offset: int


def _optional(value: str | None) -> str | None:
    """空串当没填：前端「全部」一档发的是空值，不必让后端区分两种空。"""
    cleaned = (value or "").strip()
    return cleaned or None


def _check_filters(level: str | None, limit: int, offset: int) -> None:
    """边界一律 422 中文提示；不静默截成默认值，否则筛选条件会被悄悄改写。"""
    if level is not None and level not in LEVELS:
        raise HTTPException(status_code=422, detail=f"level 只能是 {' / '.join(LEVELS)}")
    if not 1 <= limit <= MAX_LIMIT:
        raise HTTPException(status_code=422, detail=f"limit 要在 1–{MAX_LIMIT} 之间")
    if offset < 0:
        raise HTTPException(status_code=422, detail="offset 不能小于 0")


def build_guide_logs_router() -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-logs"])

    @router.get("/logs", response_model=LogPageOut)
    def list_logs(
        level: str | None = None,
        event: str | None = None,
        source: str | None = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
        guide: GuideAccount = GUIDE,
    ) -> LogPageOut:
        """按级别 / 事件 / 来源筛选并分页，新在前（id 倒序）。"""
        clean_level = _optional(level)
        _check_filters(clean_level, limit, offset)
        page = query(
            level=clean_level,
            event=_optional(event),
            source=_optional(source),
            limit=limit,
            offset=offset,
        )
        return LogPageOut(
            items=[
                LogItemOut(
                    id=entry.id,
                    ts=entry.ts,
                    level=entry.level,
                    event=entry.event,
                    message=entry.message,
                    detail=entry.detail,
                    source=entry.source,
                )
                for entry in page.items
            ],
            total=page.total,
            limit=page.limit,
            offset=page.offset,
        )

    return router
