"""学习进度仓储：按匿名学习者 ID 记录固定顺序位置与当前知识点已练题数。"""

from __future__ import annotations

from contextlib import closing

from pydantic import BaseModel

from app.db import connect, ensure_schema


class Progress(BaseModel):
    learner_id: str
    position: int
    answered_count: int


def get_progress(learner_id: str) -> Progress:
    """新学习者从入口知识点起步；老学习者凭匿名 ID 接上上次进度。"""
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT position, answered_count FROM learner_progress WHERE learner_id = ?",
            (learner_id,),
        ).fetchone()

    if row is None:
        return Progress(learner_id=learner_id, position=0, answered_count=0)
    return Progress(
        learner_id=learner_id,
        position=row["position"],
        answered_count=row["answered_count"],
    )


def save_progress(progress: Progress) -> None:
    """覆盖式保存，进度只有一份最新状态。"""
    ensure_schema()
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO learner_progress (learner_id, position, answered_count)
            VALUES (?, ?, ?)
            ON CONFLICT(learner_id) DO UPDATE SET
                position = excluded.position,
                answered_count = excluded.answered_count
            """,
            (progress.learner_id, progress.position, progress.answered_count),
        )
