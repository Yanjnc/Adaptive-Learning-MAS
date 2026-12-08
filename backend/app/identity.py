"""学习者身份解析：注册会话优先，没登录就照旧用匿名请求头。

这层只做 HTTP 身份适配，不碰学习循环。演示范围的「打开即练」请求没有 Cookie、
只带 ``X-Learner-Id``，走的是原来那条分支；注册后同一浏览器多一个 Cookie，
换设备登录时由 Cookie 指定账号对应的匿名 ID，浏览器新生成的匿名头被忽略。
"""

from __future__ import annotations

from fastapi import Header, HTTPException, Request, Response

from app.accounts import LEARNER_COOKIE, SESSION_TTL_SECONDS, session_subject


def learner_id_for(
    request: Request,
    x_learner_id: str | None = Header(default=None, alias="X-Learner-Id"),
) -> str:
    """端点统一依赖：已登录取账号绑定的 ID，否则取匿名头。"""
    registered = session_subject(request.cookies.get(LEARNER_COOKIE), "learner")
    if registered is not None:
        return registered
    if x_learner_id is None or not x_learner_id.strip():
        raise HTTPException(status_code=422, detail="缺少 X-Learner-Id 请求头")
    return x_learner_id


def set_session_cookie(response: Response, name: str, token: str) -> None:
    """下发会话 Cookie：本地 HTTP 不加 Secure，HttpOnly 与 SameSite=Lax 防脚本读取和跨站携带。"""
    response.set_cookie(
        name,
        token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
    )
