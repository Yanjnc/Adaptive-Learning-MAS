"""学习任务仓储：指导者布置给学习者的练习安排，落 SQLite。

存下来的只有「布置了什么」——给哪位学习者、哪个知识点、多少题、何时截止，
以及布置那一刻该学习者最后一条答题记录的 ID。做到哪了不另存计数：布置之后
学习者在任务知识点上作答了几道，进度就是几（spec 实现决策 1/12——学习循环
的状态全由答题记录推演，任务进度也不另记一份）。于是指导者看到的进度、
学习者任务页的进度、协调者判断「做完了没」用的都是同一个数。

协调者用 ``active_task`` 决定先把哪个任务排进学习循环（决策 8）。
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from app.accounts import is_bound
from app.db import connect, ensure_schema
from app.models import KnowledgePoint


@dataclass(frozen=True)
class LearningTask:
    """一条布置下去的学习任务。"""

    id: int
    guide_id: int
    guide_name: str
    learner_id: str
    knowledge_point: KnowledgePoint
    target_count: int
    due_at: str | None
    created_at: str
    cancelled_at: str | None


@dataclass(frozen=True)
class TaskProgress:
    """一条任务连同它做到哪了：布置之后在任务知识点上的作答数。"""

    task: LearningTask
    answered_count: int

    @property
    def completed(self) -> bool:
        return self.answered_count >= self.task.target_count


# 任务连同进度一起取：进度是布置之后同知识点的作答数，不另存。
# 布置人称呼用 LEFT JOIN：账号万一不在了，任务还在，称呼退回「指导者」。
_SELECT = """
SELECT t.id, t.guide_id, g.username AS guide_name, t.learner_id,
       t.knowledge_point_id, t.knowledge_point_name, t.target_count, t.due_at,
       t.created_at, t.cancelled_at,
       (SELECT COUNT(*) FROM answer_records a
         WHERE a.learner_id = t.learner_id
           AND a.knowledge_point_id = t.knowledge_point_id
           AND a.id > t.start_record_id) AS answered_count
FROM learning_tasks t
LEFT JOIN guide_accounts g ON g.id = t.guide_id
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _row_to_progress(row: sqlite3.Row) -> TaskProgress:
    return TaskProgress(
        task=LearningTask(
            id=int(row["id"]),
            guide_id=int(row["guide_id"]),
            guide_name=str(row["guide_name"] or "指导者"),
            learner_id=str(row["learner_id"]),
            knowledge_point=KnowledgePoint(
                id=str(row["knowledge_point_id"]), name=str(row["knowledge_point_name"])
            ),
            target_count=int(row["target_count"]),
            due_at=None if row["due_at"] is None else str(row["due_at"]),
            created_at=str(row["created_at"]),
            cancelled_at=None if row["cancelled_at"] is None else str(row["cancelled_at"]),
        ),
        answered_count=int(row["answered_count"]),
    )


def create_task(
    guide_id: int,
    learner_id: str,
    knowledge_point: KnowledgePoint,
    target_count: int,
    due_at: str | None,
) -> TaskProgress:
    """布置一条任务；进度从布置之后算起，布置前练过的不算。"""
    ensure_schema()
    created_at = _now()
    with closing(connect()) as connection, connection:
        anchor = connection.execute(
            "SELECT COALESCE(MAX(id), 0) FROM answer_records WHERE learner_id = ?",
            (learner_id,),
        ).fetchone()[0]
        cursor = connection.execute(
            """
            INSERT INTO learning_tasks (
                guide_id, learner_id, knowledge_point_id, knowledge_point_name,
                target_count, due_at, start_record_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                guide_id,
                learner_id,
                knowledge_point.id,
                knowledge_point.name,
                target_count,
                due_at,
                int(anchor),
                created_at,
            ),
        )
        if cursor.lastrowid is None:
            raise RuntimeError("学习任务写入后拿不到 ID")
        task_id = int(cursor.lastrowid)
    created = get_task(task_id)
    if created is None:  # 刚插入却读不到，只可能是库被外部改动；别返回一个半截对象。
        raise RuntimeError("学习任务写入后读不到")
    return created


def get_task(task_id: int) -> TaskProgress | None:
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(_SELECT + " WHERE t.id = ?", (task_id,)).fetchone()
    return None if row is None else _row_to_progress(row)


def tasks_for_learner(learner_id: str) -> list[TaskProgress]:
    """某位学习者的全部任务（含已撤销的，由调用方决定看不看），按布置先后。"""
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            _SELECT + " WHERE t.learner_id = ? ORDER BY t.id", (learner_id,)
        ).fetchall()
    return [_row_to_progress(row) for row in rows]


def tasks_by_guide(guide_id: int) -> list[TaskProgress]:
    """某位指导者布置过的全部任务，最近布置的在前。"""
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            _SELECT + " WHERE t.guide_id = ? ORDER BY t.id DESC", (guide_id,)
        ).fetchall()
    return [_row_to_progress(row) for row in rows]


def _run_order(entry: TaskProgress) -> tuple[bool, str, int]:
    """先后规则：有截止的先、截止早的先；没截止的排在最后，彼此按布置先后。"""
    task = entry.task
    return (task.due_at is None, task.due_at or "", task.id)


def active_task(learner_id: str) -> TaskProgress | None:
    """协调者现在该排进学习循环的那条任务（spec 实现决策 8）。

    只认「有效的」任务：没撤销、题量没做完，而且布置它的指导者仍与学习者
    绑定——解绑后那些任务不再接管学习循环，重新绑定即恢复，学习者不会被
    一位已经解绑的指导者留下的任务卡住。
    """
    open_tasks = [
        entry
        for entry in tasks_for_learner(learner_id)
        if entry.task.cancelled_at is None
        and not entry.completed
        and is_bound(entry.task.guide_id, learner_id)
    ]
    open_tasks.sort(key=_run_order)
    return open_tasks[0] if open_tasks else None
