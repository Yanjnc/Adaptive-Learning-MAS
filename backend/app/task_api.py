"""学习任务端点：学习者在任务页只读查看，指导者布置（#7）。

学习者看到的是所有指导者布置给 TA 的任务，没有写入路径；布置在指导者的
``/guide`` 区，要过指导者会话闸门。
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException

from app.coordinator import Coordinator
from app.guide_api import GUIDE, GuideAccount
from app.identity import learner_id_for
from app.schemas import TaskIn, TaskOut
from app.tasks import create_task, tasks_for_learner


def _due_at_in_utc(due_at: datetime | None) -> str | None:
    """截止时间统一存成 UTC：不带时区的按 UTC 算，排序时才能直接比字符串。"""
    if due_at is None:
        return None
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=UTC)
    return due_at.astimezone(UTC).isoformat()


def build_learner_task_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/tasks", response_model=list[TaskOut])
    def learner_tasks(learner_id: str = Depends(learner_id_for)) -> list[TaskOut]:
        """布置给这名学习者的任务，按布置先后；已撤销的不算。"""
        return [
            TaskOut.from_progress(entry)
            for entry in tasks_for_learner(learner_id)
            if entry.task.cancelled_at is None
        ]

    return router


def build_guide_task_router(coordinator: Coordinator) -> APIRouter:
    router = APIRouter(prefix="/guide")

    @router.post("/tasks", response_model=TaskOut, status_code=201)
    def assign_task(body: TaskIn, guide: GuideAccount = GUIDE) -> TaskOut:
        """布置一条学习任务：指导者点了确认才走到这里，布置即生效。"""
        point = coordinator.knowledge_point(body.knowledge_point_id)
        if point is None:
            raise HTTPException(status_code=404, detail="图谱里没有这个知识点")
        due_at = _due_at_in_utc(body.due_at)
        return TaskOut.from_progress(
            create_task(guide.id, body.learner_id, point, body.target_count, due_at)
        )

    return router
