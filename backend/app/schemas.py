"""HTTP 请求/响应模型。"""

from __future__ import annotations

from pydantic import BaseModel

from app.models import AnswerRecord, Question


class KnowledgePointOut(BaseModel):
    id: str
    name: str


class GraphExampleOut(BaseModel):
    """图谱中随知识点一起下发的例题（不含 ID，前端只需讲解内容）。"""

    stem: str
    explanation: str


class GraphKnowledgePointOut(BaseModel):
    id: str
    name: str
    example: GraphExampleOut


class GraphEdgeOut(BaseModel):
    source: str
    target: str


class KnowledgeGraphOut(BaseModel):
    knowledge_points: list[GraphKnowledgePointOut]
    edges: list[GraphEdgeOut]


class CurrentExampleOut(BaseModel):
    """当前知识点的例题讲解，练习前可见。"""

    knowledge_point: KnowledgePointOut
    stem: str
    explanation: str


class MasteryOut(BaseModel):
    """单个知识点的掌握度：0.0–1.0 的滑动窗口正确率；null 表示还没练过、没有估计。"""

    knowledge_point: KnowledgePointOut
    mastery: float | None


class ProgressOut(BaseModel):
    """学习者在图谱上的当前位置与各知识点掌握度，用于断点续练与进度视图。"""

    knowledge_point: KnowledgePointOut
    position: int
    total_points: int
    answered_at_current: int
    questions_per_point: int
    completed: bool
    mastery: list[MasteryOut]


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
