"""学情分析（MVP）：按滑动窗口正确率更新并记录各知识点的掌握度。

每次作答后，取该学习者在某知识点上的对错序列，用最近 N 题（N 来自集中配置）
的正确率作为掌握度落库；这里只记录与展示，消费方（自适应选点）留待 04。
正赛升级为 ELO + 遗忘曲线时，替换本模块的算法即可。
"""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime

from app.config import load_config
from app.db import connect, ensure_schema
from app.records import correct_flags_for
from app.sliding_window import sliding_window_mastery


def update_mastery(learner_id: str, knowledge_point_id: str) -> None:
    """作答后更新该知识点掌握度；还没有作答记录时不写无据的估计。"""
    ensure_schema()
    mastery = sliding_window_mastery(
        correct_flags_for(learner_id, knowledge_point_id),
        window_size=load_config().mastery_window_size,
    )
    if mastery is None:
        return

    with closing(connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO knowledge_point_mastery
                (learner_id, knowledge_point_id, mastery, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(learner_id, knowledge_point_id) DO UPDATE SET
                mastery = excluded.mastery,
                updated_at = excluded.updated_at
            """,
            (
                learner_id,
                knowledge_point_id,
                mastery,
                datetime.now(UTC).isoformat(),
            ),
        )


def mastery_for_learner(learner_id: str) -> dict[str, float]:
    """已记录的各知识点掌握度；没练过的知识点不在其中，展示层按无数据处理。"""
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            """
            SELECT knowledge_point_id, mastery FROM knowledge_point_mastery
            WHERE learner_id = ?
            """,
            (learner_id,),
        ).fetchall()

    return {row["knowledge_point_id"]: row["mastery"] for row in rows}
