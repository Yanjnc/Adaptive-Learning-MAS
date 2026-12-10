"""结构化系统日志的写入口（#8 D 的底座）。

一条日志同时去两个地方：``system_logs`` 表（供指导者端筛选、分页）与
``logging.getLogger("app.events")``（供本地/部署侧旁路看）。写库用独立连接、
50ms 超时，任何 sqlite 异常都吞掉只计失败数——记日志绝不能把业务请求带崩。
读取与筛选属于 #8 D，这里只负责写。
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from app.db import database_path

logger = logging.getLogger(__name__)
# 事件日志专走这个 logger：既有的应用日志与事件流互不淹没。
events_logger = logging.getLogger("app.events")

WRITE_TIMEOUT_SECONDS = 0.05
# 合法级别就三档；派生自「给指导者看的筛选项」，不是 logging 的全套级别。
LEVELS = ("info", "warning", "error")

# 写失败计数：只累计、不抛出。仅供观测与测试断言，不进任何响应。
write_failures = 0


def now_iso() -> str:
    """统一的时间戳格式：UTC ISO 串，按字符串排序即按时间排序。"""
    return datetime.now(UTC).isoformat()


def log_event(
    level: str,
    event: str,
    message: str,
    *,
    detail: str | None = None,
    source: str = "app",
) -> None:
    """记一行结构化日志；``level`` 只收 info / warning / error。

    非法级别一律按 error 存：级别写错本身就是要人看见的问题，静默丢弃比
    误记成 error 更糟——宁可多一条错误，也不能让事件消失。
    """
    if level not in LEVELS:
        level = "error"
    _emit_python_log(level, event, message, source)
    _write_row(level, event, message, detail, source)


def _emit_python_log(level: str, event: str, message: str, source: str) -> None:
    """旁路打一条 logging：级别映射直接复用三档，不带堆栈（事件本身可查表）。"""
    record = f"[{source}] {event}: {message}"
    if level == "error":
        events_logger.error(record)
    elif level == "warning":
        events_logger.warning(record)
    else:
        events_logger.info(record)


def _write_row(level: str, event: str, message: str, detail: str | None, source: str) -> None:
    """独立连接 + 50ms 超时；失败吞掉只计数（照抄 agent_traces 的写入策略）。"""
    global write_failures
    try:
        with (
            closing(sqlite3.connect(database_path(), timeout=WRITE_TIMEOUT_SECONDS)) as connection,
            connection,
        ):
            connection.execute(
                """
                INSERT INTO system_logs (ts, level, event, message, detail, source)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now_iso(), level, event, message, detail, source),
            )
    except sqlite3.Error:
        write_failures += 1
        logger.warning("system_logs 写入失败（吞掉，不阻断请求）：累计 %d 次", write_failures)
