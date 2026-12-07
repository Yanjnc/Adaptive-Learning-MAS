"""Tutor 会话仓储：对话历史按**学习者 + 题目**落库，可按题回看。

历史按题隔离而不是按整段会话：换到新题时对话自然从空白开始，答错留在原题
上继续时历史接着长。``role`` 只有 ``learner`` 与 ``tutor`` 两种。
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from app.db import connect, ensure_schema

Role = Literal["learner", "tutor"]


@dataclass(frozen=True)
class TutorMessage:
    """一条对话消息：谁说的、说了什么、是否为降级兜底、何时写入。

    ``created_at`` 由 ``save_message`` 按写入时刻填充，从库里读回时才有值。
    """

    learner_id: str
    question_id: str
    knowledge_point_id: str
    role: Role
    text: str
    degraded: bool = False
    created_at: str = field(default="")


def save_message(message: TutorMessage) -> TutorMessage:
    """落库一条消息；``created_at`` 由仓库按写入时刻填，调用方不必关心时钟。"""
    ensure_schema()
    created_at = datetime.now(UTC).isoformat()
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO tutor_messages (
                learner_id, question_id, knowledge_point_id, role, text, degraded, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message.learner_id,
                message.question_id,
                message.knowledge_point_id,
                message.role,
                message.text,
                int(message.degraded),
                created_at,
            ),
        )
    return TutorMessage(
        learner_id=message.learner_id,
        question_id=message.question_id,
        knowledge_point_id=message.knowledge_point_id,
        role=message.role,
        text=message.text,
        degraded=message.degraded,
        created_at=created_at,
    )


def messages_for(learner_id: str, question_id: str) -> list[TutorMessage]:
    """某学习者在某道题上的对话历史，按写入顺序。"""
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT * FROM tutor_messages WHERE learner_id = ? AND question_id = ? ORDER BY id",
            (learner_id, question_id),
        ).fetchall()
    return [_row_to_message(row) for row in rows]


def _row_to_message(row: sqlite3.Row) -> TutorMessage:
    role: Role = "tutor" if row["role"] == "tutor" else "learner"
    return TutorMessage(
        learner_id=row["learner_id"],
        question_id=row["question_id"],
        knowledge_point_id=row["knowledge_point_id"],
        role=role,
        text=row["text"],
        degraded=bool(row["degraded"]),
        created_at=row["created_at"],
    )
