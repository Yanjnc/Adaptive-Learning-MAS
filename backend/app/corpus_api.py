"""指导者端教材语料与图谱构建端点（#8 B）。

骨架只建路由壳：路径与函数名按 design.md §3.3 冻结，B 特性在文件内换实现。
上传走 JSON（base64 正文），不引入 multipart；草案逐条审核后按 kind 入库。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.accounts import GuideAccount
from app.coordinator import Coordinator
from app.guide_api import GUIDE


def build_guide_corpus_router(coordinator: Coordinator) -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-corpus"])

    @router.post("/corpus/uploads")
    def upload_corpus(guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 B 特性填充：收下教材/课表文本（base64），抽文本后起草。"""
        _ = coordinator
        return {"upload_id": None, "drafts": []}

    @router.get("/corpus/uploads")
    def list_uploads(guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 B 特性填充：历次上传与草案处理情况。"""
        return {"items": [], "total": 0}

    @router.get("/corpus/uploads/{upload_id}/drafts")
    def list_drafts(upload_id: str, guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 B 特性填充：某次上传抽出的知识点 / 先修边 / 片段 / 映射草案。"""
        _ = upload_id
        return {"items": [], "total": 0}

    @router.post("/corpus/drafts/{draft_id}/accept")
    def accept_draft(draft_id: str, guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 B 特性填充：接受草案（可带修改后的字段）并按 kind 入库。"""
        _ = draft_id
        return {"draft_id": draft_id, "status": None}

    @router.post("/corpus/drafts/{draft_id}/reject")
    def reject_draft(draft_id: str, guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 B 特性填充：拒绝草案（可重复决定）。"""
        _ = draft_id
        return {"draft_id": draft_id, "status": None}

    @router.get("/corpus/fragments")
    def list_fragments(guide: GuideAccount = GUIDE) -> dict[str, object]:
        """#8 B 特性填充：已入库的教材片段与知识点映射（可按知识点过滤）。"""
        return {"items": [], "total": 0}

    return router
