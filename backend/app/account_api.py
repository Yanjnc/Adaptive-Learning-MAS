"""学习者账号端点：可选注册、登录、会话查询与邀请码，挂在 /api 区。

未注册的学习者完全不需要碰这些端点：练习、进度、答疑仍只认匿名请求头。
注册成功只换 Cookie，不重写任何答题记录；换设备登录时 Cookie 盖过新生成的匿名头。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from app.accounts import (
    LEARNER_COOKIE,
    LearnerAlreadyRegistered,
    UsernameTaken,
    authenticate_learner,
    create_session,
    delete_session,
    get_learner,
    register_learner,
    session_subject,
)
from app.identity import learner_id_for, set_session_cookie
from app.schemas import CredentialsIn, LearnerAuthOut, LearnerSessionOut
from app.security import hash_password


def _clean_username(username: str) -> str:
    """账号名去首尾空格；Pydantic 已限长，这里只拦「全空格」这种情况。"""
    cleaned = username.strip()
    if len(cleaned) < 2:
        raise HTTPException(status_code=400, detail="账号名至少 2 个字")
    return cleaned


def build_learner_account_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.post("/learners/register", response_model=LearnerAuthOut)
    def register(
        body: CredentialsIn,
        response: Response,
        learner_id: str = Depends(learner_id_for),
    ) -> LearnerAuthOut:
        """把当前匿名进度绑定成账号：注册后仍是同一个 learner_id。"""
        username = _clean_username(body.username)
        try:
            account = register_learner(learner_id, username, hash_password(body.password))
        except LearnerAlreadyRegistered as exc:
            raise HTTPException(status_code=409, detail="这位学习者已经注册，请直接登录") from exc
        except UsernameTaken as exc:
            raise HTTPException(status_code=409, detail="这个账号名已被使用") from exc
        set_session_cookie(response, LEARNER_COOKIE, create_session("learner", account.learner_id))
        return LearnerAuthOut(
            learner_id=account.learner_id,
            username=account.username,
            invite_code=account.invite_code,
        )

    @router.post("/learners/login", response_model=LearnerAuthOut)
    def login(body: CredentialsIn, response: Response) -> LearnerAuthOut:
        """学习者登录：换设备时用账号取回原匿名 ID 下的进度。"""
        account = authenticate_learner(_clean_username(body.username), body.password)
        if account is None:
            raise HTTPException(status_code=401, detail="账号名或密码不对")
        set_session_cookie(response, LEARNER_COOKIE, create_session("learner", account.learner_id))
        return LearnerAuthOut(
            learner_id=account.learner_id,
            username=account.username,
            invite_code=account.invite_code,
        )

    @router.get("/learners/session", response_model=LearnerSessionOut)
    def session(
        request: Request,
        x_learner_id: str | None = Header(default=None, alias="X-Learner-Id"),
    ) -> LearnerSessionOut:
        """当前身份：有登录 Cookie 才回账号与邀请码，匿名只回本地 ID。"""
        registered_id = session_subject(request.cookies.get(LEARNER_COOKIE), "learner")
        if registered_id is not None:
            account = get_learner(registered_id)
            if account is not None:
                return LearnerSessionOut(
                    registered=True,
                    learner_id=account.learner_id,
                    username=account.username,
                    invite_code=account.invite_code,
                )
        return LearnerSessionOut(registered=False, learner_id=x_learner_id or "")

    @router.post("/learners/logout", status_code=204)
    def logout(request: Request, response: Response) -> None:
        """退出只作废当前会话：匿名 ID 与答题记录都还在，下次打开照常练。"""
        delete_session(request.cookies.get(LEARNER_COOKIE), "learner")
        response.delete_cookie(LEARNER_COOKIE, path="/")

    return router
