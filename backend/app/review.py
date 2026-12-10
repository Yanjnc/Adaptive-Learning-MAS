"""变式题审核仓储（#8 A）：审核状态的读写与来源统计。

审核态落在 ``generated_questions`` 的两列上（骨架已加）：``review_status``
取值 pending / approved / blocked，``reviewed_at`` 记录最近一次人工决定的时刻。
**待审核的题照常出给学习者**，只有 blocked 不再被选中（见 coordinator）——否则
新库永远无题可做。屏蔽不是删行：题与它的审核记录都留着，指导者可以改主意。

统计口径与 design §4 A 一致：总数、按状态计数、按来源（llm / fallback）计数与
占比（0–1，保留 3 位）。来源是出题路径的如实记录，不是按题面猜出来的。
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from app.db import connect, ensure_schema
from app.generated import GeneratedQuestion, get_generated_by_id, row_to_generated

REVIEW_STATUSES = ("pending", "approved", "blocked")
"""审核状态的合法取值：待审核 / 已通过 / 已屏蔽。"""

REVIEW_SOURCES = ("llm", "fallback")
"""变式题的来源：出题智能体生成 / 例题程序化变形（降级）。"""


@dataclass(frozen=True)
class ReviewStats:
    """审核面板的统计条：总数、按状态、按来源与来源占比。"""

    total: int
    by_status: dict[str, int]
    by_source: dict[str, int]
    source_ratio: dict[str, float]


def list_generated(
    status: str | None = None,
    knowledge_point_id: str | None = None,
    source: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[GeneratedQuestion], int]:
    """按状态 / 知识点 / 来源筛选变式题，新生成的在前；返回本页与总数。

    总数是筛选后的条数，分页时界面据此算页数——不是全库条数。
    """
    ensure_schema()
    conditions: list[str] = []
    parameters: list[str | int] = []
    if status is not None:
        conditions.append("review_status = ?")
        parameters.append(status)
    if knowledge_point_id is not None:
        conditions.append("knowledge_point_id = ?")
        parameters.append(knowledge_point_id)
    if source is not None:
        conditions.append("source = ?")
        parameters.append(source)
    where = "" if not conditions else " WHERE " + " AND ".join(conditions)

    with closing(connect()) as connection:
        total = int(
            connection.execute(
                f"SELECT COUNT(*) FROM generated_questions{where}", parameters
            ).fetchone()[0]
        )
        rows = connection.execute(
            f"SELECT * FROM generated_questions{where} ORDER BY rowid DESC LIMIT ? OFFSET ?",
            [*parameters, limit, offset],
        ).fetchall()
    return [row_to_generated(row) for row in rows], total


def set_review_status(question_id: str, status: str) -> GeneratedQuestion | None:
    """把一道题的审核状态改成 ``status``，并记下决定时刻；题不存在返回 None。

    可重复审核（指导者改主意）：每次都覆盖状态并刷新 ``reviewed_at``。非法状态
    抛 ``ValueError``——HTTP 层据此回 422，而不是把脏值写进库。
    """
    if status not in REVIEW_STATUSES:
        raise ValueError(f"非法审核状态: {status!r}")
    ensure_schema()
    reviewed_at = datetime.now(UTC).isoformat()
    with closing(connect()) as connection, connection:
        cursor = connection.execute(
            "UPDATE generated_questions SET review_status = ?, reviewed_at = ? "
            "WHERE question_id = ?",
            (status, reviewed_at, question_id),
        )
        changed = cursor.rowcount
    if changed == 0:
        return None
    return get_generated_by_id(question_id)


def stats() -> ReviewStats:
    """审核统计：总数、按状态、按来源计数与来源占比（0–1，保留 3 位）。"""
    ensure_schema()
    with closing(connect()) as connection:
        total = int(connection.execute("SELECT COUNT(*) FROM generated_questions").fetchone()[0])
        status_rows = connection.execute(
            "SELECT review_status, COUNT(*) FROM generated_questions GROUP BY review_status"
        ).fetchall()
        source_rows = connection.execute(
            "SELECT source, COUNT(*) FROM generated_questions GROUP BY source"
        ).fetchall()

    by_status = {status: 0 for status in REVIEW_STATUSES}
    for row in status_rows:
        by_status[str(row[0])] = int(row[1])
    by_source = {source: 0 for source in REVIEW_SOURCES}
    for row in source_rows:
        by_source[str(row[0])] = int(row[1])
    source_ratio = {
        source: round(count / total, 3) if total else 0.0 for source, count in by_source.items()
    }
    return ReviewStats(
        total=total,
        by_status=by_status,
        by_source=by_source,
        source_ratio=source_ratio,
    )
