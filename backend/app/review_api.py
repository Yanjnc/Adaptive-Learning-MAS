"""指导者端变式题审核端点（#8 A）。

骨架只建路由壳：路径与函数名按 design.md §3.3 冻结，A 特性在文件内换实现，
不改路径、不改函数名，也不改 ``main.py`` 的挂载方式。

审核对象是已生成的变式题（``generated_questions`` + ``review_status``）：
待审核照常出给学习者，只有 blocked 不再出；来源占比按 llm / fallback 拆。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.accounts import GuideAccount
from app.coordinator import Coordinator
from app.guide_api import GUIDE


def build_guide_review_router(coordinator: Coordinator) -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-review"])

    @router.get("/questions")
    def list_questions(
        guide: GuideAccount = GUIDE,
    ) -> dict[str, object]:
        """#8 A 特性填充：按状态 / 知识点 / 来源筛选的变式题列表（新在前）。"""
        _ = coordinator
        return {"items": [], "total": 0, "limit": 0, "offset": 0}

    @router.get("/questions/stats")
    def question_stats(guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 A 特性填充：审核状态分布与来源（llm / fallback）占比。"""
        return {"total": 0, "by_status": {}, "by_source": {}, "source_ratio": {}}

    @router.post("/questions/{question_id}/review")
    def review_question(question_id: str, guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 A 特性填充：通过 / 屏蔽一道变式题（可重复决定）。"""
        return {"question_id": question_id, "review_status": None, "reviewed_at": None}

    return router
