"""变式题缓存：按（知识点, 难度档, 档内第几题）落库，供学习循环复用。

这是**内容缓存，不是学习者会话状态**：同一个（知识点, 档位, 档内第几题）
无论哪个学习者来取，拿到的都是同一道变式题；学习者状态仍然只由答题记录
推演（见 coordinator）。之所以必须落库，是因为 LLM 输出不可复现，而协调者
不保存会话状态——没有缓存，取题与提交作答会各自生成一道题，判分就对不上。
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass

from app.db import connect, ensure_schema
from app.models import Difficulty


@dataclass(frozen=True)
class GeneratedQuestion:
    """一道已通过校验、已落库的变式题。"""

    id: str
    knowledge_point_id: str
    difficulty: Difficulty
    slot: int
    stem: str
    answer: int
    solution: str
    source: str


def generated_question_id(knowledge_point_id: str, difficulty: Difficulty, slot: int) -> str:
    """变式题的稳定 ID：同一出题位永远得到同一个 ID，便于缓存与复盘。"""
    return f"gen:{knowledge_point_id}:{difficulty.value}:{slot}"


def get_generated(
    knowledge_point_id: str, difficulty: Difficulty, slot: int
) -> GeneratedQuestion | None:
    """按出题位取已缓存的变式题；没有则返回 None，由调用方生成。"""
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT * FROM generated_questions "
            "WHERE knowledge_point_id = ? AND difficulty = ? AND slot = ?",
            (knowledge_point_id, difficulty.value, slot),
        ).fetchone()
    return None if row is None else _row_to_generated(row)


def get_generated_by_id(question_id: str) -> GeneratedQuestion | None:
    """按题目 ID 取已缓存的变式题；没有则返回 None。

    答疑要用它：答错后出题位已推进，学习者要问的仍是刚才那道题，只能凭 ID 回查。
    """
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT * FROM generated_questions WHERE question_id = ?",
            (question_id,),
        ).fetchone()
    return None if row is None else _row_to_generated(row)


def save_generated(question: GeneratedQuestion) -> GeneratedQuestion:
    """落库并返回真正存下来的那一道；并发下已有同出题位的题时以库里为准。"""
    ensure_schema()
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO generated_questions (
                question_id, knowledge_point_id, difficulty, slot, stem, answer, solution, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                question.id,
                question.knowledge_point_id,
                question.difficulty.value,
                question.slot,
                question.stem,
                question.answer,
                question.solution,
                question.source,
            ),
        )

    stored = get_generated(question.knowledge_point_id, question.difficulty, question.slot)
    if stored is None:
        raise RuntimeError("变式题落库后读不回来")
    return stored


def _row_to_generated(row: sqlite3.Row) -> GeneratedQuestion:
    return GeneratedQuestion(
        id=row["question_id"],
        knowledge_point_id=row["knowledge_point_id"],
        difficulty=Difficulty(row["difficulty"]),
        slot=int(row["slot"]),
        stem=row["stem"],
        answer=int(row["answer"]),
        solution=row["solution"],
        source=row["source"],
    )
