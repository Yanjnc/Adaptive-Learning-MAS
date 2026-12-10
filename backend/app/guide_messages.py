"""留言仓储：指导者写给学习者的单向留言，落 SQLite（Story 15、17）。

留言是「说过的话」，不是任务：没有完成状态、没有撤销，也不接管学习循环。
学习者只读——想回应就在练习页跟 Tutor 说，那一段是另一张表。

解绑只动绑定关系，留言照旧留在学习者的留言页上：一句话不因为大人解绑了
就变成没说过。
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from app.db import connect, ensure_schema

MAX_MESSAGE_CHARS = 500
"""一条留言的字数上限：够写几句叮嘱，又不至于把留言页变成一篇文章。"""


class EmptyMessage(Exception):
    """留言正文为空（或只有空白）：发出去孩子也只看到一片空白。"""


@dataclass(frozen=True)
class GuideMessage:
    """一条留言：谁写的、写给谁、说了什么、何时写的。"""

    id: int
    guide_id: int
    guide_name: str
    learner_id: str
    text: str
    created_at: str


# 留言人称呼用 LEFT JOIN：账号万一不在了，留言还在，称呼退回「指导者」。
_SELECT = """
SELECT m.id, m.guide_id, g.username AS guide_name, m.learner_id, m.text, m.created_at
FROM guide_messages m
LEFT JOIN guide_accounts g ON g.id = m.guide_id
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _row_to_message(row: sqlite3.Row) -> GuideMessage:
    return GuideMessage(
        id=int(row["id"]),
        guide_id=int(row["guide_id"]),
        guide_name=str(row["guide_name"] or "指导者"),
        learner_id=str(row["learner_id"]),
        text=str(row["text"]),
        created_at=str(row["created_at"]),
    )


def send_message(guide_id: int, learner_id: str, text: str) -> GuideMessage:
    """写一条留言；正文去掉首尾空白后不能为空。

    长度在请求体那一层就拦住了（``GuideMessageIn``），这里只挡空白：空白
    在 schema 里看不出「其实什么都没写」。
    """
    cleaned = text.strip()
    if not cleaned:
        raise EmptyMessage(learner_id)
    ensure_schema()
    with closing(connect()) as connection, connection:
        cursor = connection.execute(
            """
            INSERT INTO guide_messages (guide_id, learner_id, text, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (guide_id, learner_id, cleaned, _now()),
        )
        if cursor.lastrowid is None:
            raise RuntimeError("留言写入后拿不到 ID")
        message_id = int(cursor.lastrowid)
    message = get_message(message_id)
    if message is None:  # 刚插入却读不到，只可能是库被外部改动；别返回一个半截对象。
        raise RuntimeError(f"留言 {message_id} 写入后读不到")
    return message


def get_message(message_id: int) -> GuideMessage | None:
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(_SELECT + " WHERE m.id = ?", (message_id,)).fetchone()
    return None if row is None else _row_to_message(row)


def messages_for_learner(learner_id: str) -> list[GuideMessage]:
    """某位学习者收到的全部留言，按写下的先后——留言页是时间线，不是收件箱。"""
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            _SELECT + " WHERE m.learner_id = ? ORDER BY m.id", (learner_id,)
        ).fetchall()
    return [_row_to_message(row) for row in rows]


def messages_by_guide(guide_id: int) -> list[GuideMessage]:
    """某位指导者写过的全部留言，最近写的在前——发完能立刻看到自己刚说的那句。"""
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            _SELECT + " WHERE m.guide_id = ? ORDER BY m.id DESC", (guide_id,)
        ).fetchall()
    return [_row_to_message(row) for row in rows]
