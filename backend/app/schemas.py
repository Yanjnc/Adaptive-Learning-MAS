"""HTTP 请求/响应模型。"""

from __future__ import annotations

from pydantic import BaseModel

from app.models import AnswerRecord, Question


class KnowledgePointOut(BaseModel):
    id: str
    name: str


class QuestionOut(BaseModel):
    """下发给学习者的题目：不含答案。"""

    id: str
    knowledge_point: KnowledgePointOut
    stem: str

    @classmethod
    def from_question(cls, question: Question) -> QuestionOut:
        return cls(
            id=question.id,
            knowledge_point=KnowledgePointOut(
                id=question.knowledge_point.id,
                name=question.knowledge_point.name,
            ),
            stem=question.stem,
        )


class AnswerIn(BaseModel):
    answer: str


class FeedbackOut(BaseModel):
    """对错反馈。答错不公布答案：引导交给后续工单的 Tutor。"""

    correct: bool


class AnswerRecordOut(BaseModel):
    """下发给学习者的答题记录：含题目快照与作答时间，不含内部 ID。"""

    question_id: str
    question_stem: str
    knowledge_point: KnowledgePointOut
    answer: str
    correct: bool
    answered_at: str

    @classmethod
    def from_record(cls, record: AnswerRecord) -> AnswerRecordOut:
        return cls(
            question_id=record.question_id,
            question_stem=record.question_stem,
            knowledge_point=KnowledgePointOut(
                id=record.knowledge_point.id,
                name=record.knowledge_point.name,
            ),
            answer=record.answer,
            correct=record.correct,
            answered_at=record.answered_at,
        )
