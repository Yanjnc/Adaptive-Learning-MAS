"""留言端点：指导者在教学组单向发送，学习者在留言页只读（Story 15、17）。

写的一侧在 ``/guide`` 区，要过指导者会话闸门，而且只能写给绑定过的学习者；
读的一侧在 ``/api`` 区，凭匿名 ID 或登录会话都能回来——留言不要求孩子注册，
「打开就看到爸妈说的话」正是这条动线的意义。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.accounts import GuideAccount, is_bound
from app.guide_api import GUIDE
from app.guide_messages import (
    EmptyMessage,
    GuideMessage,
    messages_by_guide,
    messages_for_learner,
    send_message,
)
from app.identity import learner_id_for
from app.schemas import GuideMessageIn, GuideMessageOut


def build_learner_message_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/messages", response_model=list[GuideMessageOut])
    def learner_messages(learner_id: str = Depends(learner_id_for)) -> list[GuideMessageOut]:
        """指导者写给这名学习者的留言，按写下的先后。只读：没有 POST 路径。"""
        return [GuideMessageOut.from_message(entry) for entry in messages_for_learner(learner_id)]

    return router


def build_guide_message_router() -> APIRouter:
    router = APIRouter(prefix="/guide")

    @router.get("/messages", response_model=list[GuideMessageOut])
    def sent_messages(guide: GuideAccount = GUIDE) -> list[GuideMessageOut]:
        """自己写过的留言，最近写的在前。"""
        return [GuideMessageOut.from_message(entry) for entry in messages_by_guide(guide.id)]

    @router.post("/learners/{learner_id}/messages", response_model=GuideMessageOut, status_code=201)
    def write_message(
        learner_id: str,
        body: GuideMessageIn,
        guide: GuideAccount = GUIDE,
    ) -> GuideMessageOut:
        """给一位已绑定的学习者写一条留言；留言立即出现在 TA 的留言页上。"""
        if not is_bound(guide.id, learner_id):
            raise HTTPException(status_code=404, detail="没有绑定这位学习者")
        try:
            message: GuideMessage = send_message(guide.id, learner_id, body.text)
        except EmptyMessage as exc:
            raise HTTPException(status_code=422, detail="留言不能是空的") from exc
        return GuideMessageOut.from_message(message)

    return router
