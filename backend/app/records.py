"""答题记录仓储：SQLite 持久化，按匿名学习者 ID 隔离。"""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime

from app.db import connect, ensure_schema
from app.models import AnswerRecord, KnowledgePoint, Question


def save_answer(
    learner_id: str, question: Question, answer: str, correct: bool
) -> None:
    ensure_schema()
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO answer_records (
                learner_id, question_id, question_stem,
                knowledge_point_id, knowledge_point_name,
                answer, correct, answered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                learner_id,
                question.id,
                question.stem,
                question.knowledge_point.id,
                question.knowledge_point.name,
                answer,
                int(correct),
                datetime.now(UTC).isoformat(),
            ),
        )


def records_for_learner(learner_id: str) -> list[AnswerRecord]:
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT * FROM answer_records WHERE learner_id = ? ORDER BY id",
            (learner_id,),
        ).fetchall()

    return [
        AnswerRecord(
            learner_id=row["learner_id"],
            question_id=row["question_id"],
            question_stem=row["question_stem"],
            knowledge_point=KnowledgePoint(
                id=row["knowledge_point_id"],
                name=row["knowledge_point_name"],
            ),
            answer=row["answer"],
            correct=bool(row["correct"]),
            answered_at=row["answered_at"],
        )
        for row in rows
    ]


def correct_flags_for(learner_id: str, knowledge_point_id: str) -> list[bool]:
    """某知识点上按时间先后排列的对错序列，供学情分析计算掌握度。"""
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            """
            SELECT correct FROM answer_records
            WHERE learner_id = ? AND knowledge_point_id = ?
            ORDER BY id
            """,
            (learner_id, knowledge_point_id),
        ).fetchall()

    return [bool(row["correct"]) for row in rows]
