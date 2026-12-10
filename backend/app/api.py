"""学习循环端点：图谱内容、例题、取题、作答、进度与答题记录。

端点只做 HTTP 适配；学习循环（诊断→规划→练习）由协调者编排。
答疑有两条路：``POST /api/tutor`` 一次回全文，``POST /api/tutor/stream`` 走
SSE 逐片回（#4）；两者共用同一套规则与降级契约。
"""

from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.content import load_knowledge_graph
from app.coordinator import (
    Coordinator,
    QuestionMoved,
    SolutionLocked,
    TutorExchange,
    UnknownQuestion,
)
from app.identity import learner_id_for
from app.records import records_for_learner
from app.schemas import (
    AnswerIn,
    AnswerRecordOut,
    CurrentExampleOut,
    FeedbackOut,
    GraphEdgeOut,
    GraphExampleOut,
    GraphKnowledgePointOut,
    KnowledgeGraphOut,
    KnowledgePointOut,
    ProgressOut,
    QuestionOut,
    SolutionOut,
    TutorAskIn,
    TutorMessageOut,
    TutorReplyOut,
)


def build_router(coordinator: Coordinator) -> APIRouter:
    """把学习循环端点挂到协调者上。"""
    router = APIRouter(prefix="/api")

    @router.get("/knowledge-graph", response_model=KnowledgeGraphOut)
    def get_knowledge_graph() -> KnowledgeGraphOut:
        """公共内容：人工整理的知识图谱（知识点、先修边、例题）。"""
        graph = load_knowledge_graph()
        return KnowledgeGraphOut(
            knowledge_points=[
                GraphKnowledgePointOut(
                    id=point.id,
                    name=point.name,
                    example=GraphExampleOut(
                        stem=point.example.stem,
                        explanation=point.example.explanation,
                    ),
                )
                for point in graph.knowledge_points
            ],
            edges=[GraphEdgeOut(source=edge.source, target=edge.target) for edge in graph.edges],
        )

    @router.get("/example", response_model=CurrentExampleOut)
    def get_example(learner_id: str = Depends(learner_id_for)) -> CurrentExampleOut:
        """练习前先看当前知识点的例题讲解。"""
        point = coordinator.current_point(learner_id)
        return CurrentExampleOut(
            knowledge_point=KnowledgePointOut(id=point.id, name=point.name),
            stem=point.example.stem,
            explanation=point.example.explanation,
        )

    @router.get("/question", response_model=QuestionOut)
    def get_question(learner_id: str = Depends(learner_id_for)) -> QuestionOut:
        """当前知识点的练习题。"""
        return QuestionOut.from_question(coordinator.current_question(learner_id))

    @router.post("/answers", response_model=FeedbackOut, response_model_exclude_none=True)
    def submit_answer(
        submission: AnswerIn,
        learner_id: str = Depends(learner_id_for),
    ) -> FeedbackOut:
        """提交作答，立即返回对错；答对时一并附上完整解题步骤。

        ``question_id`` 与当前题不符即 409「这题已翻页」且不落记录：同一道题
        重复提交只会成功一次，停在不刷新的旧页面上作答也不会判到新题上。

        答错时响应里不出现 ``solution`` 字段（``response_model_exclude_none``），
        所以未点「看步骤」前任何判分响应都不含答案与步骤；要看步骤得走下面的
        ``GET /api/questions/{question_id}/solution``。
        """
        try:
            result = coordinator.submit_answer(
                learner_id, submission.question_id, submission.answer
            )
        except QuestionMoved as moved:
            raise HTTPException(status_code=409, detail="这题已翻页") from moved
        return FeedbackOut(correct=result.correct, solution=result.solution)

    @router.get("/questions/{question_id}/solution", response_model=SolutionOut)
    def get_solution(
        question_id: str,
        learner_id: str = Depends(learner_id_for),
    ) -> SolutionOut:
        """按题取回解题步骤：答错后学习者主动「看步骤」才调用这一步。

        题目不存在或该学习者还没作答过这道题都回 404：后者防止绕过「先自己算
        一算」，直接凭题目 ID 要答案。响应只含步骤，不含答案与题面。
        """
        try:
            solution = coordinator.reveal_solution(learner_id, question_id)
        except SolutionLocked as locked:
            raise HTTPException(status_code=404, detail="先作答才能查看解题步骤") from locked
        except UnknownQuestion as unknown:
            raise HTTPException(status_code=404, detail="找不到这道题") from unknown
        return SolutionOut(solution=solution)

    @router.get("/progress", response_model=ProgressOut)
    def get_current_progress(
        learner_id: str = Depends(learner_id_for),
    ) -> ProgressOut:
        """当前在图谱上的位置与各知识点掌握度；凭匿名 ID 或登录会话都能回来。"""
        return ProgressOut.from_progress(coordinator.progress(learner_id))

    @router.get("/answers", response_model=list[AnswerRecordOut])
    def get_answers(
        learner_id: str = Depends(learner_id_for),
    ) -> list[AnswerRecordOut]:
        """当前学习者（匿名或已登录）的答题记录，按提交顺序。"""
        return [AnswerRecordOut.from_record(record) for record in records_for_learner(learner_id)]

    @router.post("/tutor", response_model=TutorReplyOut)
    def ask_tutor(
        request: TutorAskIn,
        learner_id: str = Depends(learner_id_for),
    ) -> TutorReplyOut:
        """答疑：就 ``question_id`` 指向的题向 Tutor 提问；``message`` 为空即「我答错了，引导我」。

        不传 ``question_id`` 就针对当前题；答错后前端传刚作答的那道题，于是引导
        的是学习者真正做过的题，而不是刚换出来的新题。

        provider 故障或回复泄题都会降级为兜底提示并照常回 200——答疑绝不
        把学习者挡在 500 前面。
        """
        try:
            exchange = coordinator.ask_tutor(learner_id, request.message, request.question_id)
        except UnknownQuestion as unknown:
            raise HTTPException(status_code=404, detail="找不到这道题") from unknown
        return TutorReplyOut.from_exchange(exchange)

    @router.post("/tutor/stream")
    def ask_tutor_stream(
        request: TutorAskIn,
        learner_id: str = Depends(learner_id_for),
    ) -> StreamingResponse:
        """答疑（SSE）：首片一到就下发，学习者不必等整段生成完。

        请求体与 ``POST /api/tutor`` 完全一致，区别只在响应：``text/event-stream``，
        两种事件——``delta`` 带增量文本，``done`` 带这次答疑的最终正文与
        ``degraded``。客户端应以 ``done.text`` 为准：中途泄题会被截断并换成兜底
        提示，此前收到的 ``delta`` 需要整体丢弃。

        降级契约与非流式一致：provider 故障、回复为空、泄题都照常回 200 + 兜底
        提示（``degraded=true``），答疑绝不把学习者挡在错误码前面。题目不存在
        仍在响应头之前回 404，不会先开一条流再在里面报错。
        """
        try:
            stream = coordinator.stream_tutor(learner_id, request.message, request.question_id)
        except UnknownQuestion as unknown:
            raise HTTPException(status_code=404, detail="找不到这道题") from unknown

        def events() -> Iterator[str]:
            while True:
                try:
                    chunk = next(stream)
                except StopIteration as stop:
                    exchange: TutorExchange = stop.value
                    yield _sse(
                        "done",
                        {"text": exchange.reply, "degraded": exchange.degraded},
                    )
                    return
                yield _sse("delta", {"text": chunk})

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                # 反代（nginx 一类）默认会缓冲响应体，缓冲会把流式变成一次性下发。
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/tutor", response_model=list[TutorMessageOut])
    def get_tutor_history(
        learner_id: str = Depends(learner_id_for),
        question_id: str | None = None,
    ) -> list[TutorMessageOut]:
        """某道题上的答疑对话历史，按时间顺序，供刷新后回看；缺省取当前题。"""
        try:
            messages = coordinator.tutor_history(learner_id, question_id)
        except UnknownQuestion as unknown:
            raise HTTPException(status_code=404, detail="找不到这道题") from unknown
        return [TutorMessageOut.from_message(message) for message in messages]

    return router


def _sse(event: str, payload: dict[str, object]) -> str:
    """一条 SSE 事件：``event:`` 分类型，``data:`` 是单行 JSON。

    正文里的换行由 JSON 转义掉，一条事件因此永远只占一行 ``data``——SSE 的
    多行 data 会被规范拼回带换行的字符串，白白给客户端添一层解析。
    """
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
