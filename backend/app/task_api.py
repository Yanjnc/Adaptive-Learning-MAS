"""学习任务端点：学习者在任务页只读查看，指导者布置（#7）。

学习者看到的是所有指导者布置给 TA 的任务，没有写入路径；布置在指导者的
``/guide`` 区，要过指导者会话闸门，而且只能布置给绑定过的学习者。
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException

from app.accounts import GuideAccount, is_bound
from app.config import load_config
from app.coordinator import Coordinator
from app.guide_api import GUIDE
from app.identity import learner_id_for
from app.schemas import TaskDraftIn, TaskDraftOut, TaskIn, TaskOut
from app.task_advice import NoPointToAssign, TaskAdvisor
from app.tasks import (
    DuplicateOpenTask,
    TaskAlreadyCompleted,
    TaskProgress,
    UnknownTask,
    cancel_task,
    create_task,
    tasks_by_guide,
    tasks_for_learner,
)


def _due_at_in_utc(due_at: datetime | None) -> str | None:
    """截止时间统一存成 UTC：不带时区的按 UTC 算，排序时才能直接比字符串。"""
    if due_at is None:
        return None
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=UTC)
    moment = due_at.astimezone(UTC)
    if moment <= datetime.now(UTC):
        raise HTTPException(status_code=422, detail="截止时间要晚于现在")
    return moment.isoformat()


def _learner_sees(entry: TaskProgress) -> bool:
    """学习者任务页上看得见的：没撤销，并且要么做完了、要么布置人还绑定着。"""
    return entry.task.cancelled_at is None and (entry.completed or entry.guide_bound)


def build_learner_task_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/tasks", response_model=list[TaskOut])
    def learner_tasks(learner_id: str = Depends(learner_id_for)) -> list[TaskOut]:
        """布置给这名学习者的任务，按布置先后。"""
        return [
            TaskOut.from_progress(entry)
            for entry in tasks_for_learner(learner_id)
            if _learner_sees(entry)
        ]

    return router


def build_guide_task_router(coordinator: Coordinator, advisor: TaskAdvisor) -> APIRouter:
    router = APIRouter(prefix="/guide")

    @router.get("/tasks", response_model=list[TaskOut])
    def assigned_tasks(guide: GuideAccount = GUIDE) -> list[TaskOut]:
        """已布置的任务与进度，最近布置的在前；已撤销的也列出来，带撤销时间。"""
        return [TaskOut.from_progress(entry) for entry in tasks_by_guide(guide.id)]

    @router.post("/learners/{learner_id}/task-draft", response_model=TaskDraftOut)
    def draft_task(
        learner_id: str,
        body: TaskDraftIn,
        guide: GuideAccount = GUIDE,
    ) -> TaskDraftOut:
        """AI 任务建议：按学情与指导者填的学校进度起草一条任务，**不落库**。

        「AI 建议、人拍板」（spec 实现决策 16）：这里只回草案，指导者在表单里
        改过、点了确认（走 ``POST /guide/tasks``）才成为学习任务。模型不可用或
        输出不合规时照常回 200，给一条按系统规划得出的确定性草案并标 ``degraded``
        ——建议是辅助，连不上不该把布置任务这条路堵死。
        """
        if not is_bound(guide.id, learner_id):
            raise HTTPException(status_code=404, detail="没有绑定这位学习者")
        taken = frozenset(
            entry.task.knowledge_point.id for entry in tasks_for_learner(learner_id) if entry.open
        )
        try:
            draft = advisor.draft(
                coordinator.mastery_profile(learner_id),
                load_config(),
                body.schedule_note,
                taken,
            )
        except NoPointToAssign as exc:
            raise HTTPException(
                status_code=409, detail="可以布置的知识点都已有进行中的任务"
            ) from exc
        return TaskDraftOut.from_draft(draft)

    @router.post("/tasks", response_model=TaskOut, status_code=201)
    def assign_task(body: TaskIn, guide: GuideAccount = GUIDE) -> TaskOut:
        """布置一条学习任务：指导者点了确认才走到这里，布置即生效。"""
        if not is_bound(guide.id, body.learner_id):
            raise HTTPException(status_code=404, detail="没有绑定这位学习者")
        point = coordinator.knowledge_point(body.knowledge_point_id)
        if point is None:
            raise HTTPException(status_code=404, detail="图谱里没有这个知识点")
        try:
            created = create_task(
                guide.id, body.learner_id, point, body.target_count, _due_at_in_utc(body.due_at)
            )
        except DuplicateOpenTask as exc:
            raise HTTPException(status_code=409, detail="这个知识点已有进行中的任务") from exc
        return TaskOut.from_progress(created)

    @router.post("/tasks/{task_id}/cancel", response_model=TaskOut)
    def cancel_assigned_task(task_id: int, guide: GuideAccount = GUIDE) -> TaskOut:
        """撤销一条任务：它不再接管学习循环，学习者任务页也不再显示。"""
        try:
            entry = cancel_task(guide.id, task_id)
        except UnknownTask as exc:
            raise HTTPException(status_code=404, detail="没有这条任务") from exc
        except TaskAlreadyCompleted as exc:
            raise HTTPException(status_code=409, detail="任务已经做完，不能撤销") from exc
        return TaskOut.from_progress(entry)

    return router
