"""学习循环端点：图谱内容、例题、取题、作答、进度与答题记录。

端点只做 HTTP 适配；学习循环（诊断→规划→练习）由协调者编排。
"""

from fastapi import APIRouter, Header, HTTPException

from app.content import load_knowledge_graph
from app.coordinator import Coordinator, QuestionMoved, UnknownQuestion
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
    def get_example(learner_id: str = Header(alias="X-Learner-Id")) -> CurrentExampleOut:
        """练习前先看当前知识点的例题讲解。"""
        point = coordinator.current_point(learner_id)
        return CurrentExampleOut(
            knowledge_point=KnowledgePointOut(id=point.id, name=point.name),
            stem=point.example.stem,
            explanation=point.example.explanation,
        )

    @router.get("/question", response_model=QuestionOut)
    def get_question(learner_id: str = Header(alias="X-Learner-Id")) -> QuestionOut:
        """当前知识点的练习题。"""
        return QuestionOut.from_question(coordinator.current_question(learner_id))

    @router.post("/answers", response_model=FeedbackOut)
    def submit_answer(
        submission: AnswerIn,
        learner_id: str = Header(alias="X-Learner-Id"),
    ) -> FeedbackOut:
        """提交作答，立即返回对错；是否换点由协调者按掌握度重新规划。

        ``question_id`` 与当前题不符即 409「这题已翻页」且不落记录：同一道题
        重复提交只会成功一次，停在不刷新的旧页面上作答也不会判到新题上。
        """
        try:
            correct = coordinator.submit_answer(
                learner_id, submission.question_id, submission.answer
            )
        except QuestionMoved as moved:
            raise HTTPException(status_code=409, detail="这题已翻页") from moved
        return FeedbackOut(correct=correct)

    @router.get("/progress", response_model=ProgressOut)
    def get_current_progress(
        learner_id: str = Header(alias="X-Learner-Id"),
    ) -> ProgressOut:
        """当前在图谱上的位置与各知识点掌握度；凭匿名 ID 重开即可回到这里。"""
        return ProgressOut.from_progress(coordinator.progress(learner_id))

    @router.get("/answers", response_model=list[AnswerRecordOut])
    def get_answers(
        learner_id: str = Header(alias="X-Learner-Id"),
    ) -> list[AnswerRecordOut]:
        """当前匿名学习者的答题记录，按提交顺序。"""
        return [AnswerRecordOut.from_record(record) for record in records_for_learner(learner_id)]

    @router.post("/tutor", response_model=TutorReplyOut)
    def ask_tutor(
        request: TutorAskIn,
        learner_id: str = Header(alias="X-Learner-Id"),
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

    @router.get("/tutor", response_model=list[TutorMessageOut])
    def get_tutor_history(
        learner_id: str = Header(alias="X-Learner-Id"),
        question_id: str | None = None,
    ) -> list[TutorMessageOut]:
        """某道题上的答疑对话历史，按时间顺序，供刷新后回看；缺省取当前题。"""
        try:
            messages = coordinator.tutor_history(learner_id, question_id)
        except UnknownQuestion as unknown:
            raise HTTPException(status_code=404, detail="找不到这道题") from unknown
        return [TutorMessageOut.from_message(message) for message in messages]

    return router
