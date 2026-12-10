"""HTTP 请求/响应模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.agent_traces import AgentTrace
from app.coordinator import LearningProgress, TutorExchange
from app.config import load_config
from app.models import AnswerRecord, Difficulty, Question
from app.tutor_messages import TutorMessage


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


class RecentAttemptOut(BaseModel):
    """滑动窗口里的一次作答：逐条对错与时间，掌握度面板按条渲染（#13）。"""

    question_id: str
    correct: bool
    ts: str


class MasteryOut(BaseModel):
    """单个知识点的掌握度连同它的估计口径。

    先验、达标阈值、窗口大小都由后端随行下发（权威值在 config.json）——前端
    不再写死 0.8/3，改配置一处生效（#13 D1）。``mastery`` 为 null 表示还没
    练过、没有估计；``sample_sufficient=False`` 时它只是中性先验。
    """

    knowledge_point: KnowledgePointOut
    mastery: float | None
    prior: float
    threshold: float
    window_size: int
    sample_sufficient: bool
    recent_attempts: list[RecentAttemptOut]


class ProgressOut(BaseModel):
    """学习循环的当前状态：在练的知识点、已掌握数量与各知识点掌握度，用于断点续练与进度视图。"""

    knowledge_point: KnowledgePointOut
    mastered_points: int
    total_points: int
    completed: bool
    mastery: list[MasteryOut]

    @classmethod
    def from_progress(cls, progress: LearningProgress) -> ProgressOut:
        config = load_config()
        return cls(
            knowledge_point=KnowledgePointOut(
                id=progress.knowledge_point.id,
                name=progress.knowledge_point.name,
            ),
            mastered_points=progress.mastered_points,
            total_points=progress.total_points,
            completed=progress.completed,
            mastery=[
                MasteryOut(
                    knowledge_point=KnowledgePointOut(
                        id=entry.knowledge_point.id,
                        name=entry.knowledge_point.name,
                    ),
                    mastery=entry.mastery,
                    prior=config.neutral_prior_mastery,
                    threshold=config.mastery_threshold,
                    window_size=config.mastery_window_size,
                    sample_sufficient=entry.sample_sufficient,
                    recent_attempts=[
                        RecentAttemptOut(
                            question_id=attempt.question_id,
                            correct=attempt.correct,
                            ts=attempt.ts,
                        )
                        for attempt in entry.recent_attempts
                    ],
                )
                for entry in progress.mastery
            ],
        )


class QuestionOut(BaseModel):
    """下发给学习者的题目：不含答案，但带上难度档与降级标记。

    ``degraded`` 为 true 表示这道题来自降级路径（LLM 不可用时的例题变形），
    界面应统一提示「备用题」，让学习者知道变化的原因；难度档照常标注。
    """

    id: str
    knowledge_point: KnowledgePointOut
    stem: str
    difficulty: Difficulty
    degraded: bool

    @classmethod
    def from_question(cls, question: Question) -> QuestionOut:
        return cls(
            id=question.id,
            knowledge_point=KnowledgePointOut(
                id=question.knowledge_point.id,
                name=question.knowledge_point.name,
            ),
            stem=question.stem,
            difficulty=question.difficulty,
            degraded=question.degraded,
        )


class AnswerIn(BaseModel):
    """一次作答。

    ``question_id`` 是学习者屏幕上那道题的 ID：判分钉在它上面，出题位已推进
    （连点、双标签页、停在旧页面作答）时不能再判到新题上，否则会记下学习者
    没见过的题目快照，答案碰巧相等还会被记成答对。
    """

    question_id: str
    answer: str


class FeedbackOut(BaseModel):
    """对错反馈。答错不公布答案：引导交给后续工单的 Tutor。"""

    correct: bool


class TutorAskIn(BaseModel):
    """学习者这次想说的话；空字符串表示「我答错了，请自动引导我」。

    ``question_id`` 指向要答疑的那道题：答错后出题位已经推进，缺省会对着
    学习者还没做的新题答疑，所以前端把刚作答的题传进来；不传就用当前题。
    """

    message: str = ""
    question_id: str | None = None


class TutorReplyOut(BaseModel):
    """Tutor 的回复；``degraded`` 表示这是兜底提示而非模型原话。"""

    reply: str
    degraded: bool

    @classmethod
    def from_exchange(cls, exchange: TutorExchange) -> TutorReplyOut:
        return cls(reply=exchange.reply, degraded=exchange.degraded)


class TutorMessageOut(BaseModel):
    """对话历史里的一条消息：角色、正文、是否降级、时间。"""

    role: str
    text: str
    degraded: bool
    created_at: str

    @classmethod
    def from_message(cls, message: TutorMessage) -> TutorMessageOut:
        return cls(
            role=message.role,
            text=message.text,
            degraded=message.degraded,
            created_at=message.created_at,
        )


class AnswerRecordOut(BaseModel):
    """下发给学习者的答题记录：含题目快照、难度档与作答时间，不含内部 ID。"""

    question_id: str
    question_stem: str
    knowledge_point: KnowledgePointOut
    difficulty: Difficulty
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
            difficulty=record.difficulty,
            answer=record.answer,
            correct=record.correct,
            answered_at=record.answered_at,
        )


# —— 账号体系（#5）——


class CredentialsIn(BaseModel):
    """注册/登录共用：账号名与明文口令只在请求体里走一趟，落库前即哈希。"""

    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=8, max_length=128)


class LearnerAuthOut(BaseModel):
    """学习者注册/登录成功：ID 就是原匿名 ID，邀请码只给本人看。"""

    learner_id: str
    username: str
    invite_code: str


class LearnerSessionOut(BaseModel):
    """当前学习者身份：未注册时只有匿名 ID，注册后才带账号与邀请码。"""

    registered: bool
    learner_id: str
    username: str | None = None
    invite_code: str | None = None


class GuideAuthOut(BaseModel):
    """指导者注册/登录成功：会话放在 Cookie 里，响应只回账号名。"""

    username: str


class InviteCodeIn(BaseModel):
    """指导者添加学习者时输入的 6 位邀请码。"""

    invite_code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class BoundLearnerOut(BaseModel):
    """指导者端「添加学习者」列表里的一条：绑定信息 + 一点点进度摘要。"""

    learner_id: str
    username: str
    invite_code: str
    bound_at: str
    current_knowledge_point: KnowledgePointOut
    mastered_points: int
    total_points: int


# —— agent 轨迹（#13 导师评审包 D1）——


class AgentTraceOut(BaseModel):
    """一行 agent 轨迹：trace schema v0 的 13 字段契约，指导者端只读下发。

    字段即 issue #13 的锁定契约；``knowledge_point``/``difficulty`` 是字符串
    ID 与档位值，前端要显示名称时拿图谱端点的数据来拼，轨迹行本身不冗余存。
    """

    id: int
    ts: str
    learner_id: str
    agent: str
    question_id: str
    knowledge_point: str
    difficulty: str
    attempt: int
    outcome: str
    degraded_reason: str | None
    provider: str
    latency_ms: int
    input_kind: str
    output_summary: str

    @classmethod
    def from_trace(cls, trace: AgentTrace) -> AgentTraceOut:
        if trace.id is None:
            raise ValueError("轨迹尚未落库、没有 ID：/guide/trace 只下发已落库的行")
        return cls(
            id=trace.id,
            ts=trace.ts,
            learner_id=trace.context.learner_id,
            agent=trace.context.agent,
            question_id=trace.context.question_id,
            knowledge_point=trace.context.knowledge_point,
            difficulty=trace.context.difficulty,
            attempt=trace.attempt,
            outcome=trace.outcome,
            degraded_reason=trace.degraded_reason,
            provider=trace.provider,
            latency_ms=trace.latency_ms,
            input_kind=trace.context.input_kind,
            output_summary=trace.output_summary,
        )
