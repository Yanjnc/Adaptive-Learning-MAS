"""答题记录仓储：SQLite 持久化，按匿名学习者 ID 隔离。

答题记录是学习循环唯一的事实来源：掌握度、难度档与当前位置都从它重算。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime

from app.db import connect, ensure_schema
from app.models import AnswerRecord, Difficulty, KnowledgePoint, Question


def save_answer(
    learner_id: str,
    question: Question,
    answer: str,
    correct: bool,
    *,
    answered_at: datetime | None = None,
) -> None:
    """写入一条答题记录；``answered_at`` 缺省取当前 UTC，离线评估可注入确定性时刻。"""
    ensure_schema()
    moment = answered_at if answered_at is not None else datetime.now(UTC)
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO answer_records (
                learner_id, question_id, question_stem,
                knowledge_point_id, knowledge_point_name,
                difficulty, answer, correct, answered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                learner_id,
                question.id,
                question.stem,
                question.knowledge_point.id,
                question.knowledge_point.name,
                question.difficulty.value,
                answer,
                int(correct),
                moment.isoformat(),
            ),
        )


def records_for_learner(learner_id: str) -> list[AnswerRecord]:
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT * FROM answer_records WHERE learner_id = ? ORDER BY id",
            (learner_id,),
        ).fetchall()

    return [_row_to_record(row) for row in rows]


def delete_records_for_learners(learner_ids: Sequence[str]) -> None:
    """删除指定学习者的答题记录；离线评估重复使用同一 SQLite 时先清旧数据。"""
    if not learner_ids:
        return
    ensure_schema()
    placeholders = ", ".join("?" for _ in learner_ids)
    with closing(connect()) as connection, connection:
        connection.execute(
            f"DELETE FROM answer_records WHERE learner_id IN ({placeholders})",
            tuple(learner_ids),
        )


def _row_to_record(row: sqlite3.Row) -> AnswerRecord:
    return AnswerRecord(
        learner_id=row["learner_id"],
        question_id=row["question_id"],
        question_stem=row["question_stem"],
        knowledge_point=KnowledgePoint(
            id=row["knowledge_point_id"],
            name=row["knowledge_point_name"],
        ),
        difficulty=Difficulty(row["difficulty"]),
        answer=row["answer"],
        correct=bool(row["correct"]),
        answered_at=row["answered_at"],
    )
