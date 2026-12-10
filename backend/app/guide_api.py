"""指导者端端点（/guide 区）：注册登录、会话与凭邀请码添加学习者。

指导者是独立账号，和匿名/注册学习者互不串号。绑定关系只回答「看谁的进度」，
不学习者身份；管理别人的学习任务与留言在 ``task_api`` / ``message_api`` 里。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.accounts import (
    GUIDE_COOKIE,
    AlreadyBound,
    GuideAccount,
    UnknownInviteCode,
    UsernameTaken,
    authenticate_guide,
    bind_learner,
    bound_learners,
    create_session,
    delete_session,
    get_guide_by_id,
    is_bound,
    register_guide,
    session_subject,
    unbind_learner,
)
from app.agent_traces import traces_for
from app.coordinator import Coordinator
from app.identity import set_session_cookie
from app.records import records_for_learner
from app.schemas import (
    AgentTraceOut,
    AnswerRecordOut,
    BoundLearnerOut,
    CredentialsIn,
    GuideAuthOut,
    InviteCodeIn,
    KnowledgePointOut,
    ProgressOut,
)
from app.security import hash_password


def _clean_username(username: str) -> str:
    cleaned = username.strip()
    if len(cleaned) < 2:
        raise HTTPException(status_code=400, detail="账号名至少 2 个字")
    return cleaned


def require_guide(request: Request) -> GuideAccount:
    """指导者端统一会话闸门：没有有效 Cookie 一律 401。"""
    token = request.cookies.get(GUIDE_COOKIE)
    subject = session_subject(token, "guide")
    account = None if subject is None else get_guide_by_id(int(subject))
    if account is None:
        raise HTTPException(status_code=401, detail="请先登录指导者端")
    return account


# 复用的依赖对象：避免在每个端点默认参数里再调用一次 Depends（ruff B008）。
GUIDE = Depends(require_guide)


def build_guide_router(coordinator: Coordinator) -> APIRouter:
    router = APIRouter(prefix="/guide")

    @router.post("/register", response_model=GuideAuthOut)
    def register(body: CredentialsIn, response: Response) -> GuideAuthOut:
        username = _clean_username(body.username)
        try:
            account = register_guide(username, hash_password(body.password))
        except UsernameTaken as exc:
            raise HTTPException(status_code=409, detail="这个账号名已被使用") from exc
        set_session_cookie(response, GUIDE_COOKIE, create_session("guide", str(account.id)))
        return GuideAuthOut(username=account.username)

    @router.post("/login", response_model=GuideAuthOut)
    def login(body: CredentialsIn, response: Response) -> GuideAuthOut:
        account = authenticate_guide(_clean_username(body.username), body.password)
        if account is None:
            raise HTTPException(status_code=401, detail="账号名或密码不对")
        set_session_cookie(response, GUIDE_COOKIE, create_session("guide", str(account.id)))
        return GuideAuthOut(username=account.username)

    @router.get("/session", response_model=GuideAuthOut)
    def session(guide: GuideAccount = GUIDE) -> GuideAuthOut:
        return GuideAuthOut(username=guide.username)

    @router.post("/logout", status_code=204)
    def logout(request: Request, response: Response) -> None:
        delete_session(request.cookies.get(GUIDE_COOKIE), "guide")
        response.delete_cookie(GUIDE_COOKIE, path="/")

    @router.get("/learners", response_model=list[BoundLearnerOut])
    def learners(guide: GuideAccount = GUIDE) -> list[BoundLearnerOut]:
        """已绑定的学习者列表，附当前知识点与掌握数量，方便总览页选人。"""
        result: list[BoundLearnerOut] = []
        for entry in bound_learners(guide.id):
            progress = coordinator.progress(entry.learner_id)
            result.append(
                BoundLearnerOut(
                    learner_id=entry.learner_id,
                    username=entry.username,
                    invite_code=entry.invite_code,
                    bound_at=entry.bound_at,
                    current_knowledge_point=KnowledgePointOut(
                        id=progress.knowledge_point.id,
                        name=progress.knowledge_point.name,
                    ),
                    mastered_points=progress.mastered_points,
                    total_points=progress.total_points,
                )
            )
        return result

    @router.post("/learners", response_model=BoundLearnerOut, status_code=201)
    def add_learner(
        body: InviteCodeIn,
        guide: GuideAccount = GUIDE,
    ) -> BoundLearnerOut:
        """凭 6 位邀请码绑定学习者；邀请码不是登录凭据，只认出「绑定谁」。"""
        try:
            entry = bind_learner(guide.id, body.invite_code)
        except UnknownInviteCode as exc:
            raise HTTPException(status_code=404, detail="邀请码不正确") from exc
        except AlreadyBound as exc:
            raise HTTPException(status_code=409, detail="已经绑定过这位学习者") from exc
        progress = coordinator.progress(entry.learner_id)
        return BoundLearnerOut(
            learner_id=entry.learner_id,
            username=entry.username,
            invite_code=entry.invite_code,
            bound_at=entry.bound_at,
            current_knowledge_point=KnowledgePointOut(
                id=progress.knowledge_point.id,
                name=progress.knowledge_point.name,
            ),
            mastered_points=progress.mastered_points,
            total_points=progress.total_points,
        )

    @router.delete("/learners/{learner_id}", status_code=204)
    def remove_learner(
        learner_id: str,
        guide: GuideAccount = GUIDE,
    ) -> None:
        if not unbind_learner(guide.id, learner_id):
            raise HTTPException(status_code=404, detail="没有绑定这位学习者")

    @router.get("/learners/{learner_id}/progress", response_model=ProgressOut)
    def learner_progress(
        learner_id: str,
        guide: GuideAccount = GUIDE,
    ) -> ProgressOut:
        """指导者看某位已绑定学习者的掌握度，数据仍由答题记录推演。"""
        if not is_bound(guide.id, learner_id):
            raise HTTPException(status_code=404, detail="没有绑定这位学习者")
        return ProgressOut.from_progress(coordinator.progress(learner_id))

    @router.get("/trace", response_model=list[AgentTraceOut])
    def guide_traces(
        limit: int = Query(default=50, ge=1, le=500),
        learner_id: str | None = None,
        guide: GuideAccount = GUIDE,
    ) -> list[AgentTraceOut]:
        """agent 轨迹时间线（#13）：新行在前，只读，导师评审用。

        ``limit`` 默认 50；``learner_id`` 缺省看全部学习者的轨迹（总览），
        指定了就只看这一位，且必须是已绑定的（与 /learners/{id}/progress
        同一口径），否则 404——轨迹跟进度一样，不跨过绑定关系看别人。
        """
        if learner_id and not is_bound(guide.id, learner_id):
            raise HTTPException(status_code=404, detail="没有绑定这位学习者")
        return [
            AgentTraceOut.from_trace(trace)
            for trace in traces_for(limit=limit, learner_id=learner_id)
        ]

    @router.get("/learners/{learner_id}/answers", response_model=list[AnswerRecordOut])
    def learner_answers(
        learner_id: str,
        guide: GuideAccount = GUIDE,
    ) -> list[AnswerRecordOut]:
        """指导者看某位已绑定学习者的练习记录明细（Story 13 收尾），按作答先后。

        与学习者自己的 ``GET /api/answers`` 是同一份记录、同一个模型：指导者看到
        的题面、作答与对错，就是孩子刚才做的那道，不另算一套。
        """
        if not is_bound(guide.id, learner_id):
            raise HTTPException(status_code=404, detail="没有绑定这位学习者")
        return [AnswerRecordOut.from_record(record) for record in records_for_learner(learner_id)]

    return router
