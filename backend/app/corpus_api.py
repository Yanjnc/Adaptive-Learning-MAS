"""指导者端教材语料与图谱构建端点（#8 B）。

上传走 JSON（base64 正文），不引入 multipart；草案逐条审核后按 kind 入库。
路径与函数名按 design.md §3.3 冻结；响应模型放在本文件，``schemas.py`` 不动。
"""

from __future__ import annotations

import base64
import binascii
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.accounts import GuideAccount
from app.content import load_knowledge_graph
from app.coordinator import Coordinator
from app.corpus import (
    AcceptResult,
    CorpusDrafter,
    Draft,
    DraftAlreadyAccepted,
    DraftNotApplicable,
    Fragment,
    UnknownDraft,
    UnknownUpload,
    UnreadableDocument,
    accept_draft,
    create_upload,
    drafts_of,
    extract_text,
    fragments,
    reject_draft,
    uploads,
)
from app.guide_api import GUIDE
from app.point_package import (
    PackageAlreadyAccepted,
    PackageNotApplicable,
    PackageNotFound,
    PackageRejected,
    PackageUnavailable,
    PointAlreadyInGraph,
    PointPackage,
    PointPackageError,
    PointPackageStatus,
    UnknownExtraPoint,
    accept_package,
    generate_package,
    list_packages,
    reject_package,
)


class UploadIn(BaseModel):
    """上传请求：文件名 + base64 编码的文件内容（PDF / TXT / Markdown）。"""

    filename: str
    content_base64: str


class DraftOut(BaseModel):
    """一条草案的对外形态；``payload`` 形状随 kind 变化。"""

    id: int
    upload_id: int
    kind: str
    payload: dict[str, Any]
    status: str
    created_at: str
    reviewed_at: str | None

    @classmethod
    def from_draft(cls, draft: Draft) -> DraftOut:
        return cls(
            id=draft.id,
            upload_id=draft.upload_id,
            kind=draft.kind,
            payload=draft.payload,
            status=draft.status,
            created_at=draft.created_at,
            reviewed_at=draft.reviewed_at,
        )


class UploadOut(BaseModel):
    """一次上传的结果：草案已生成，等指导者逐条审核。"""

    upload_id: int
    filename: str
    degraded: bool
    drafts: list[DraftOut]


class UploadSummaryOut(BaseModel):
    """上传列表的一行，附草案处理情况。"""

    id: int
    filename: str
    created_at: str
    draft_count: int
    pending_count: int


class UploadsOut(BaseModel):
    items: list[UploadSummaryOut]
    total: int


class DraftsOut(BaseModel):
    items: list[DraftOut]
    total: int


class AcceptResultOut(BaseModel):
    """接受结果：入库了什么、是否要刷新图谱、草案的新状态。"""

    draft_id: int
    kind: str
    status: str
    message: str
    already_in_graph: bool
    needs_graph_refresh: bool
    reviewed_at: str

    @classmethod
    def from_result(cls, result: AcceptResult) -> AcceptResultOut:
        return cls(
            draft_id=result.draft_id,
            kind=result.kind,
            status=result.status,
            message=result.message,
            already_in_graph=result.already_in_graph,
            needs_graph_refresh=result.needs_graph_refresh,
            reviewed_at=result.reviewed_at,
        )


class RejectOut(BaseModel):
    draft_id: int
    status: str
    reviewed_at: str


class FragmentOut(BaseModel):
    id: int
    upload_id: int
    title: str
    text: str
    created_at: str
    knowledge_point_ids: list[str]

    @classmethod
    def from_fragment(cls, fragment: Fragment) -> FragmentOut:
        return cls(
            id=fragment.id,
            upload_id=fragment.upload_id,
            title=fragment.title,
            text=fragment.text,
            created_at=fragment.created_at,
            knowledge_point_ids=fragment.knowledge_point_ids,
        )


class FragmentsOut(BaseModel):
    items: list[FragmentOut]
    total: int


class PointPackageOut(BaseModel):
    """新知识点题包的状态与内容；payload 为 null 表示尚未生成。"""

    knowledge_point_id: str
    knowledge_point_name: str
    status: PointPackageStatus
    payload: dict[str, Any] | None
    created_at: str | None
    reviewed_at: str | None

    @classmethod
    def from_package(cls, package: PointPackage) -> PointPackageOut:
        return cls(
            knowledge_point_id=package.knowledge_point_id,
            knowledge_point_name=package.knowledge_point_name,
            status=package.status,
            payload=package.payload,
            created_at=package.created_at,
            reviewed_at=package.reviewed_at,
        )


class PointPackagesOut(BaseModel):
    items: list[PointPackageOut]
    total: int


class PackageAcceptOut(BaseModel):
    knowledge_point_id: str
    status: PointPackageStatus
    message: str
    needs_graph_refresh: bool
    reviewed_at: str


class PackageRejectOut(BaseModel):
    knowledge_point_id: str
    status: PointPackageStatus
    reviewed_at: str


def build_guide_corpus_router(coordinator: Coordinator) -> APIRouter:
    router = APIRouter(prefix="/guide", tags=["guide-corpus"])

    @router.post("/corpus/uploads", response_model=UploadOut)
    def upload_corpus(body: UploadIn, guide: GuideAccount = GUIDE) -> UploadOut:
        """收下教材/课表文本（base64），抽文本后起草一份待审核草案。"""
        content = _decode(body.content_base64)
        try:
            text = extract_text(body.filename, content)
        except UnreadableDocument as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        bundle = CorpusDrafter(coordinator.provider).draft(
            body.filename, text, load_knowledge_graph()
        )
        upload_id, drafts = create_upload(guide.id, body.filename, text, bundle)
        return UploadOut(
            upload_id=upload_id,
            filename=body.filename,
            degraded=bundle.degraded,
            drafts=[DraftOut.from_draft(draft) for draft in drafts],
        )

    @router.get("/corpus/uploads", response_model=UploadsOut)
    def list_uploads(guide: GuideAccount = GUIDE) -> UploadsOut:
        """历次上传与草案处理情况，新在前。"""
        summaries = uploads()
        return UploadsOut(
            items=[
                UploadSummaryOut(
                    id=item.id,
                    filename=item.filename,
                    created_at=item.created_at,
                    draft_count=item.draft_count,
                    pending_count=item.pending_count,
                )
                for item in summaries
            ],
            total=len(summaries),
        )

    @router.get("/corpus/uploads/{upload_id}/drafts", response_model=DraftsOut)
    def list_drafts(upload_id: int, guide: GuideAccount = GUIDE) -> DraftsOut:
        """某次上传抽出的知识点 / 先修边 / 片段 / 映射草案。"""
        try:
            rows = drafts_of(upload_id)
        except UnknownUpload as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return DraftsOut(items=[DraftOut.from_draft(row) for row in rows], total=len(rows))

    @router.post("/corpus/drafts/{draft_id}/accept", response_model=AcceptResultOut)
    def accept(
        draft_id: int, body: dict[str, Any] | None = None, guide: GuideAccount = GUIDE
    ) -> AcceptResultOut:
        """接受草案并按 kind 入库；请求体平铺就是修改字段，空对象表示不改。"""
        overrides: dict[str, Any] = {} if body is None else body
        try:
            result = accept_draft(draft_id, overrides)
        except UnknownDraft as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftAlreadyAccepted as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except DraftNotApplicable as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if result.needs_graph_refresh:
            # 新边已落库，让协调者手里的图谱快照立即重载，学习者无需重启即可走到。
            coordinator.reload_graph()
        return AcceptResultOut.from_result(result)

    @router.post("/corpus/drafts/{draft_id}/reject", response_model=RejectOut)
    def reject(draft_id: int, guide: GuideAccount = GUIDE) -> RejectOut:
        """拒绝草案（可重复拒绝）；已接受的草案不能改判拒绝。"""
        try:
            _, status, reviewed_at = reject_draft(draft_id)
        except UnknownDraft as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftAlreadyAccepted as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return RejectOut(draft_id=draft_id, status=status, reviewed_at=reviewed_at)

    @router.get("/corpus/fragments", response_model=FragmentsOut)
    def list_fragments(
        knowledge_point_id: str | None = None, guide: GuideAccount = GUIDE
    ) -> FragmentsOut:
        """已入库的教材片段与知识点映射，可按知识点过滤。"""
        rows = fragments(knowledge_point_id)
        return FragmentsOut(items=[FragmentOut.from_fragment(row) for row in rows], total=len(rows))

    @router.get("/corpus/knowledge-points", response_model=PointPackagesOut)
    def list_point_packages(guide: GuideAccount = GUIDE) -> PointPackagesOut:
        """已登记的新知识点及其题包状态（缺失 / 待审 / 已启用 / 已拒绝）。"""
        items = list_packages()
        return PointPackagesOut(
            items=[PointPackageOut.from_package(item) for item in items], total=len(items)
        )

    @router.post("/corpus/knowledge-points/{point_id}/package", response_model=PointPackageOut)
    def draft_point_package(point_id: str, guide: GuideAccount = GUIDE) -> PointPackageOut:
        """为新知识点起草完整题包（例题 + 三档题 + 难度带），落为待审核。"""
        try:
            package = generate_package(point_id, coordinator.provider)
        except (UnknownExtraPoint, PointAlreadyInGraph, PackageAlreadyAccepted) as exc:
            status = 404 if isinstance(exc, UnknownExtraPoint) else 409
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except PackageUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return PointPackageOut.from_package(package)

    @router.post(
        "/corpus/knowledge-points/{point_id}/package/accept", response_model=PackageAcceptOut
    )
    def accept_point_package(
        point_id: str, body: dict[str, Any] | None = None, guide: GuideAccount = GUIDE
    ) -> PackageAcceptOut:
        """接受题包并启用知识点；成功后才进入知识图谱与学习循环。"""
        overrides: dict[str, Any] = {} if body is None else body
        try:
            result = accept_package(point_id, overrides)
        except (UnknownExtraPoint, PackageNotFound) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PackageNotApplicable as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except PackageRejected as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PointPackageError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if result.needs_graph_refresh:
            coordinator.reload_graph()
        return PackageAcceptOut(
            knowledge_point_id=result.knowledge_point_id,
            status=result.status,
            message=result.message,
            needs_graph_refresh=result.needs_graph_refresh,
            reviewed_at=result.reviewed_at,
        )

    @router.post(
        "/corpus/knowledge-points/{point_id}/package/reject", response_model=PackageRejectOut
    )
    def reject_point_package(point_id: str, guide: GuideAccount = GUIDE) -> PackageRejectOut:
        """拒绝待审题包；已启用的题包不能改判拒绝。"""
        try:
            _, status, reviewed_at = reject_package(point_id)
        except (UnknownExtraPoint, PackageNotFound) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PackageAlreadyAccepted as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return PackageRejectOut(knowledge_point_id=point_id, status=status, reviewed_at=reviewed_at)

    return router


def _decode(content_base64: str) -> bytes:
    """解 base64；非法内容回 400，不让它落库或去调模型。"""
    try:
        return base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="上传内容不是合法的 base64") from exc
