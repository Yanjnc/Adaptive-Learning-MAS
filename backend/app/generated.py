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
    """一道已通过校验、已落库的变式题。

    ``review_status`` / ``reviewed_at`` 是人工审核态（#8 A）：默认 ``pending``，
    由指导者改成 ``approved`` 或 ``blocked``。待审核的题照常出给学习者，只有
    ``blocked`` 不再被选中——否则新库永远无题可做（design §3.1）。
    """

    id: str
    knowledge_point_id: str
    difficulty: Difficulty
    slot: int
    stem: str
    answer: int
    solution: str
    source: str
    review_status: str = "pending"
    reviewed_at: str | None = None


def generated_question_id(knowledge_point_id: str, difficulty: Difficulty, slot: int) -> str:
    """变式题的稳定 ID：同一出题位永远得到同一个 ID，便于缓存与复盘。"""
    return f"gen:{knowledge_point_id}:{difficulty.value}:{slot}"


def slot_of(question_id: str) -> int | None:
    """从稳定 ID 反解出题位（档内第几题）；不是本模块生成的 ID 返回 None。

    协调者判断「这个出题位学习者是不是已经做过」时要用它：被屏蔽的题顺延
    出题后，答题记录里的题号与档内计数不再自然对齐，只能凭 ID 找回出题位。
    """
    parts = question_id.split(":")
    if len(parts) < 4 or parts[0] != "gen":
        return None
    try:
        return int(parts[-1])
    except ValueError:
        return None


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
    return None if row is None else row_to_generated(row)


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
    return None if row is None else row_to_generated(row)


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


def row_to_generated(row: sqlite3.Row) -> GeneratedQuestion:
    """把 ``generated_questions`` 的一行读成内存形态（含审核状态）。"""
    return GeneratedQuestion(
        id=row["question_id"],
        knowledge_point_id=row["knowledge_point_id"],
        difficulty=Difficulty(row["difficulty"]),
        slot=int(row["slot"]),
        stem=row["stem"],
        answer=int(row["answer"]),
        solution=row["solution"],
        source=row["source"],
        review_status=row["review_status"],
        reviewed_at=None if row["reviewed_at"] is None else str(row["reviewed_at"]),
    )
