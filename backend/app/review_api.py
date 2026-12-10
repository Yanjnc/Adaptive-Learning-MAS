"""指导者端变式题审核端点（#8 A）。

路径与函数名按 design.md §3.3 冻结；响应模型定义在本文件内部，不改
``schemas.py``（那是四特性共用的契约层，审核只读它、不往里加东西）。

审核对象是已生成的变式题（``generated_questions`` + ``review_status``）：
待审核照常出给学习者，只有 blocked 不再出；来源占比按 llm / fallback 拆。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.accounts import GuideAccount
from app.coordinator import Coordinator
from app.generated import GeneratedQuestion
from app.guide_api import GUIDE
from app.models import Difficulty
from app.review import REVIEW_SOURCES, REVIEW_STATUSES, list_generated, set_review_status, stats


class ReviewedQuestionOut(BaseModel):
    """变式题在审核页上的样子：题面、答案、知识点名称、难度、来源与审核状态。"""

    question_id: str
    stem: str
    answer: int
    knowledge_point_id: str
    knowledge_point_name: str
    difficulty: Difficulty
    source: str
    review_status: str
    reviewed_at: str | None


class QuestionListOut(BaseModel):
    """一页变式题：本页条目与筛选后的总数，前端据此翻页。"""

    items: list[ReviewedQuestionOut]
    total: int
    limit: int
    offset: int


class StatusCountsOut(BaseModel):
    """按审核状态计数：待审核 / 已通过 / 已屏蔽。"""

    pending: int
    approved: int
    blocked: int


class SourceCountsOut(BaseModel):
    """按来源计数：llm（出题智能体生成）/ fallback（例题变形降级）。"""

    llm: int
    fallback: int


class SourceRatioOut(BaseModel):
    """来源占比（0–1，保留 3 位）：审核页统计条上的两个数。"""

    llm: float
    fallback: float


class QuestionStatsOut(BaseModel):
    """审核统计条：总数、按状态、按来源与来源占比。"""

    total: int
    by_status: StatusCountsOut
    by_source: SourceCountsOut
    source_ratio: SourceRatioOut


class ReviewStatusIn(BaseModel):
    """审核请求体：只允许通过或屏蔽，非法取值回 422（中文提示）。"""

    status: str


def _item(coordinator: Coordinator, generated: GeneratedQuestion) -> ReviewedQuestionOut:
    """把一道已生成的题转成审核页的条目；知识点名称从图谱取，查不到退回 ID。"""
    point = coordinator.knowledge_point(generated.knowledge_point_id)
    return ReviewedQuestionOut(
        question_id=generated.id,
        stem=generated.stem,
        answer=generated.answer,
        knowledge_point_id=generated.knowledge_point_id,
        knowledge_point_name=(generated.knowledge_point_id if point is None else point.name),
        difficulty=generated.difficulty,
        source=generated.source,
        review_status=generated.review_status,
        reviewed_at=generated.reviewed_at,
    )


def build_guide_review_router(coordinator: Coordinator) -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-review"])

    @router.get("/questions", response_model=QuestionListOut)
    def list_questions(
        status: str | None = None,
        knowledge_point_id: str | None = None,
        source: str | None = None,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        guide: GuideAccount = GUIDE,
    ) -> QuestionListOut:
        """按状态 / 知识点 / 来源筛选的变式题列表，新生成的在前。"""
        if status is not None and status not in REVIEW_STATUSES:
            raise HTTPException(
                status_code=422, detail="审核状态只能是 pending、approved 或 blocked"
            )
        if source is not None and source not in REVIEW_SOURCES:
            raise HTTPException(status_code=422, detail="来源只能是 llm 或 fallback")
        items, total = list_generated(status, knowledge_point_id, source, limit, offset)
        return QuestionListOut(
            items=[_item(coordinator, generated) for generated in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.get("/questions/stats", response_model=QuestionStatsOut)
    def question_stats(guide: GuideAccount = GUIDE) -> QuestionStatsOut:
        """审核状态分布与来源（llm / fallback）占比。"""
        summary = stats()
        return QuestionStatsOut(
            total=summary.total,
            by_status=StatusCountsOut(
                pending=summary.by_status["pending"],
                approved=summary.by_status["approved"],
                blocked=summary.by_status["blocked"],
            ),
            by_source=SourceCountsOut(
                llm=summary.by_source["llm"],
                fallback=summary.by_source["fallback"],
            ),
            source_ratio=SourceRatioOut(
                llm=summary.source_ratio["llm"],
                fallback=summary.source_ratio["fallback"],
            ),
        )

    @router.post("/questions/{question_id}/review", response_model=ReviewedQuestionOut)
    def review_question(
        question_id: str,
        body: ReviewStatusIn,
        guide: GuideAccount = GUIDE,
    ) -> ReviewedQuestionOut:
        """通过 / 屏蔽一道变式题；可重复决定（改主意），返回更新后的单项。"""
        if body.status not in ("approved", "blocked"):
            raise HTTPException(
                status_code=422, detail="审核状态只能是 approved（通过）或 blocked（屏蔽）"
            )
        updated = set_review_status(question_id, body.status)
        if updated is None:
            raise HTTPException(status_code=404, detail="没有这道题")
        return _item(coordinator, updated)

    return router
