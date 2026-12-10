"""系统日志的只读查询（#8 D）：按级别 / 事件 / 来源筛选并分页。

只读，不写：写入归 ``app.system_log``。排序按自增主键倒序而不是 ``ts`` 字符串
倒序——同一毫秒内的两条日志靠 ``id`` 才分得清先后，``ts`` 只负责给人看。
参数边界的把关（400 系列状态码、中文提示）在 ``log_api``，这里只管「给什么条件
就查什么」，便于单测与将来复用。
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass

from app.db import connect

DEFAULT_LIMIT = 50
# 上限与指导者端其余列表同一量级（500 的台账在 /guide/trace），日志页 200 足够。
MAX_LIMIT = 200


@dataclass(frozen=True)
class LogEntry:
    """一行系统日志的内存形态：字段与 ``system_logs`` 一一对应。"""

    id: int
    ts: str
    level: str
    event: str
    message: str
    detail: str | None
    source: str


@dataclass(frozen=True)
class LogPage:
    """一页查询结果：``total`` 是筛选后的总数，前端据此算有没有下一页。"""

    items: list[LogEntry]
    total: int
    limit: int
    offset: int


def query(
    level: str | None = None,
    event: str | None = None,
    source: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> LogPage:
    """按条件读一页日志，新在前；条件缺省即不过滤，多个条件是「且」。"""
    conditions: list[str] = []
    params: list[object] = []
    for column, value in (("level", level), ("event", event), ("source", source)):
        if value is not None:
            conditions.append(f"{column} = ?")
            params.append(value)
    where = "" if not conditions else f" WHERE {' AND '.join(conditions)}"

    with closing(connect()) as connection:
        count_row = connection.execute(
            f"SELECT COUNT(*) FROM system_logs{where}", params
        ).fetchone()
        total = 0 if count_row is None else int(count_row[0])
        rows = connection.execute(
            "SELECT id, ts, level, event, message, detail, source FROM system_logs"
            f"{where} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()

    return LogPage(
        items=[
            LogEntry(
                id=int(row["id"]),
                ts=str(row["ts"]),
                level=str(row["level"]),
                event=str(row["event"]),
                message=str(row["message"]),
                detail=None if row["detail"] is None else str(row["detail"]),
                source=str(row["source"]),
            )
            for row in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
