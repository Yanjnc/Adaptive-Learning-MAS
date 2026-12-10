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

from app.db import connect, ensure_schema
from app.models import KnowledgePoint

MAX_TASK_TARGET_COUNT = 100
"""一条学习任务的题量上限：拦住手滑多按一位数，正常布置远用不到。

放在仓储这一层是因为两个入口都要它：布置任务的请求体校验（schemas）与
AI 草案的题量夹取（task_advice）。
"""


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
    """一条任务连同它做到哪了：布置之后在任务知识点上的作答数。

    ``guide_bound`` 是布置它的指导者此刻是否仍与这位学习者绑定。解绑只动绑定
    关系、任务留在表里，但不再生效——重新绑定即恢复，学习者不会被一位已经
    解绑的指导者留下的任务卡住。
    """

    task: LearningTask
    answered_count: int
    guide_bound: bool

    @property
    def completed(self) -> bool:
        return self.answered_count >= self.task.target_count

    @property
    def open(self) -> bool:
        """进行中：没撤销、题量没做完，而且布置它的指导者还绑定着这位学习者。"""
        return self.task.cancelled_at is None and not self.completed and self.guide_bound


# 任务连同进度一起取：进度是布置之后同知识点的作答数，不另存。
# 布置人称呼用 LEFT JOIN：账号万一不在了，任务还在，称呼退回「指导者」。
_SELECT = """
SELECT t.id, t.guide_id, g.username AS guide_name, t.learner_id,
       t.knowledge_point_id, t.knowledge_point_name, t.target_count, t.due_at,
       t.created_at, t.cancelled_at,
       (SELECT COUNT(*) FROM answer_records a
         WHERE a.learner_id = t.learner_id
           AND a.knowledge_point_id = t.knowledge_point_id
           AND a.id > t.start_record_id) AS answered_count,
       EXISTS (SELECT 1 FROM guide_learners b
                WHERE b.guide_id = t.guide_id AND b.learner_id = t.learner_id) AS guide_bound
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
        guide_bound=bool(row["guide_bound"]),
    )


# 「题量还没做完」写成 SQL 条件：撤销与学习者作答并发时，由 SQLite 的单写者
# 保证判断与写入之间不会插进一条让任务刚好做完的作答。
_STILL_SHORT_OF_TARGET = """
target_count > (SELECT COUNT(*) FROM answer_records a
                 WHERE a.learner_id = learning_tasks.learner_id
                   AND a.knowledge_point_id = learning_tasks.knowledge_point_id
                   AND a.id > learning_tasks.start_record_id)
"""


class DuplicateOpenTask(Exception):
    """这位学习者在这个知识点上已经有一条进行中的任务。"""


class UnknownTask(Exception):
    """任务不存在，或不是这位指导者布置的——对外不区分，免得探出别人的任务。"""


class TaskAlreadyCompleted(Exception):
    """任务已经做完，是历史记录，不能再撤销。"""


def create_task(
    guide_id: int,
    learner_id: str,
    knowledge_point: KnowledgePoint,
    target_count: int,
    due_at: str | None,
) -> TaskProgress:
    """布置一条任务；进度从布置之后算起，布置前练过的不算。

    同一学习者同一知识点已有进行中的任务时抛 ``DuplicateOpenTask``：两条任务
    会数同一批作答，孩子等于被布置了两遍，指导者那边却看不出区别。
    """
    ensure_schema()
    created_at = _now()
    with closing(connect()) as connection, connection:
        clash = connection.execute(
            _SELECT + " WHERE t.learner_id = ? AND t.knowledge_point_id = ?",
            (learner_id, knowledge_point.id),
        ).fetchall()
        if any(_row_to_progress(row).open for row in clash):
            raise DuplicateOpenTask(knowledge_point.id)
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
    return get_task(task_id) or _vanished(task_id)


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


def cancel_task(guide_id: int, task_id: int) -> TaskProgress:
    """撤销一条任务；撤销后它不再接管学习循环，作答记录原样保留。

    重复撤销直接返回现状。已经做完的任务抛 ``TaskAlreadyCompleted``；
    任务不存在或不是这位指导者布置的抛 ``UnknownTask``。
    """
    ensure_schema()
    with closing(connect()) as connection, connection:
        owned = connection.execute(
            "SELECT 1 FROM learning_tasks WHERE id = ? AND guide_id = ?", (task_id, guide_id)
        ).fetchone()
        if owned is None:
            raise UnknownTask(task_id)
        cursor = connection.execute(
            f"""
            UPDATE learning_tasks SET cancelled_at = ?
            WHERE id = ? AND cancelled_at IS NULL AND {_STILL_SHORT_OF_TARGET}
            """,
            (_now(), task_id),
        )
        settled = cursor.rowcount > 0 or (
            connection.execute(
                "SELECT cancelled_at FROM learning_tasks WHERE id = ?", (task_id,)
            ).fetchone()["cancelled_at"]
            is not None
        )
    # 回读必须等事务提交之后：另开一条连接在提交前读，读到的是撤销前的旧值。
    # 没撤销成又没有撤销记录，只剩一种可能——题量刚好做完；撤销过的直接返回现状。
    if not settled:
        raise TaskAlreadyCompleted(task_id)
    return get_task(task_id) or _vanished(task_id)


def _vanished(task_id: int) -> TaskProgress:
    """刚写进去却读不回来，只可能是库被外部改动；别返回一个半截对象。"""
    raise RuntimeError(f"学习任务 {task_id} 写入后读不到")


def _run_order_key(entry: TaskProgress) -> tuple[bool, str, int]:
    """先后规则：有截止的先、截止早的先；没截止的排在最后，彼此按布置先后。"""
    task = entry.task
    return (task.due_at is None, task.due_at or "", task.id)


def active_task(learner_id: str) -> TaskProgress | None:
    """协调者现在该排进学习循环的那条任务（spec 实现决策 8）；没有进行中的任务就是 None。"""
    open_tasks = sorted(
        (entry for entry in tasks_for_learner(learner_id) if entry.open), key=_run_order_key
    )
    return open_tasks[0] if open_tasks else None
