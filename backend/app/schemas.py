"""HTTP 请求/响应模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.agent_traces import AgentTrace
from app.config import MasteryAlgorithm, load_config
from app.coordinator import LearningProgress, TutorExchange
from app.guide_messages import MAX_MESSAGE_CHARS, GuideMessage
from app.models import AnswerRecord, Difficulty, Question
from app.task_advice import TaskDraft
from app.tasks import MAX_TASK_TARGET_COUNT, TaskProgress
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
    """参与掌握度估计的一次作答：逐条对错与时间，掌握度面板按条渲染（#13）。"""

    question_id: str
    correct: bool
    ts: str


class EloParamsOut(BaseModel):
    """ELO + 遗忘曲线的参数口径（权威值在 config.json）。"""

    k_factor: float
    rating_scale: float
    initial_rating: float
    reference_rating: float
    half_life_days: float
    difficulty_ratings: dict[str, float]


class MasteryModelOut(BaseModel):
    """当前生效的掌握度算法口径：前端据此渲染说明，不写死滑动窗口假设。

    ``window_size`` 只在滑动窗口算法下有值；``elo`` 只在 ELO 算法下有值。
    """

    algorithm: MasteryAlgorithm
    threshold: float
    prior: float
    window_size: int | None
    elo: EloParamsOut | None


class MasteryOut(BaseModel):
    """单个知识点的掌握度连同它的估计口径。

    先验、达标阈值与算法参数都由后端随行下发（权威值在 config.json）——前端
    不再写死 0.8/3，改配置一处生效（#13 D1）。``mastery`` 为 null 表示还没
    练过、没有估计；``sample_sufficient=False`` 时它只是中性先验。
    ``rating`` 与 ``retention`` 是 ELO 算法的能力评分与记忆保持率，滑动窗口下为 null。
    ``review_due`` 表示该知识点按遗忘曲线已到期待复习。
    """

    knowledge_point: KnowledgePointOut
    mastery: float | None
    prior: float
    threshold: float
    window_size: int | None
    sample_sufficient: bool
    recent_attempts: list[RecentAttemptOut]
    rating: float | None = None
    retention: float | None = None
    review_due: bool = False


class ProgressOut(BaseModel):
    """学习循环的当前状态：在练的知识点、已掌握数量与各知识点掌握度，用于断点续练与进度视图。"""

    knowledge_point: KnowledgePointOut
    mastered_points: int
    total_points: int
    completed: bool
    mastery_model: MasteryModelOut
    mastery: list[MasteryOut]
    task: TaskOut | None

    @classmethod
    def from_progress(cls, progress: LearningProgress) -> ProgressOut:
        config = load_config()
        sliding = progress.mastery_algorithm is MasteryAlgorithm.SLIDING_WINDOW
        window_size = config.mastery_window_size if sliding else None
        elo = (
            None
            if sliding
            else EloParamsOut(
                k_factor=config.elo_k_factor,
                rating_scale=config.elo_rating_scale,
                initial_rating=config.elo_initial_rating,
                reference_rating=config.elo_reference_rating,
                half_life_days=config.elo_half_life_days,
                difficulty_ratings={
                    "low": config.elo_difficulty_low,
                    "medium": config.elo_difficulty_medium,
                    "high": config.elo_difficulty_high,
                },
            )
        )
        return cls(
            knowledge_point=KnowledgePointOut(
                id=progress.knowledge_point.id,
                name=progress.knowledge_point.name,
            ),
            mastered_points=progress.mastered_points,
            total_points=progress.total_points,
            completed=progress.completed,
            mastery_model=MasteryModelOut(
                algorithm=progress.mastery_algorithm,
                threshold=config.mastery_threshold,
                prior=config.neutral_prior_mastery,
                window_size=window_size,
                elo=elo,
            ),
            mastery=[
                MasteryOut(
                    knowledge_point=KnowledgePointOut(
                        id=entry.knowledge_point.id,
                        name=entry.knowledge_point.name,
                    ),
                    mastery=entry.mastery,
                    prior=config.neutral_prior_mastery,
                    threshold=config.mastery_threshold,
                    window_size=window_size,
                    sample_sufficient=entry.sample_sufficient,
                    recent_attempts=[
                        RecentAttemptOut(
                            question_id=attempt.question_id,
                            correct=attempt.correct,
                            ts=attempt.ts,
                        )
                        for attempt in entry.recent_attempts
                    ],
                    rating=entry.rating,
                    retention=entry.retention,
                    review_due=entry.review_due,
                )
                for entry in progress.mastery
            ],
            task=None if progress.task is None else TaskOut.from_progress(progress.task),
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
    """对错反馈：答对即附完整解题步骤，答错不给（spec 实现决策 19）。

    答错时 ``solution`` 为 None，序列化时整字段省略：判分响应里不出现答案与
    步骤，学习者点「看步骤」才按题取回。反馈详情块本身仍不含答案与步骤。
    """

    correct: bool
    solution: str | None = None


class SolutionOut(BaseModel):
    """按题取回的解题步骤：只含步骤，不含答案与题面。"""

    solution: str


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


# —— 学习任务与留言（#7）——


class TaskOut(BaseModel):
    """一条学习任务连同进度：学习者任务页与指导者任务页看的是同一条。

    ``answered_count`` 不是存下来的计数，而是布置之后学习者在任务知识点上
    的作答数，每次都从答题记录数出来；``completed`` 就是作答数达到了题量。
    """

    id: int
    learner_id: str
    knowledge_point: KnowledgePointOut
    target_count: int
    answered_count: int
    completed: bool
    due_at: str | None
    guide_name: str
    created_at: str
    cancelled_at: str | None

    @classmethod
    def from_progress(cls, progress: TaskProgress) -> TaskOut:
        task = progress.task
        return cls(
            id=task.id,
            learner_id=task.learner_id,
            knowledge_point=KnowledgePointOut(
                id=task.knowledge_point.id,
                name=task.knowledge_point.name,
            ),
            target_count=task.target_count,
            answered_count=progress.answered_count,
            completed=progress.completed,
            due_at=task.due_at,
            guide_name=task.guide_name,
            created_at=task.created_at,
            cancelled_at=task.cancelled_at,
        )


class TaskIn(BaseModel):
    """指导者布置的学习任务：给谁、练哪个知识点、多少题、何时截止（可不填）。

    ``due_at`` 带时区；不带时区的按 UTC 算，免得同一个钟点因浏览器时区不同
    而排出不同的先后。
    """

    learner_id: str = Field(min_length=1, max_length=64)
    knowledge_point_id: str = Field(min_length=1)
    target_count: int = Field(ge=1, le=MAX_TASK_TARGET_COUNT)
    due_at: datetime | None = None


class TaskDraftIn(BaseModel):
    """要 AI 起草一条任务时，指导者能提供的额外信息：学校进度（可不填）。

    课表是指导者才知道的事实——系统看不到孩子这周在课堂上练什么，所以由人
    补上这一格；模型据此挑点，挑完仍由人确认。
    """

    schedule_note: str = Field(default="", max_length=500)


class TaskDraftOut(BaseModel):
    """一条任务草案：练哪个知识点、多少题、依据是什么，以及它是不是降级来的。

    ``degraded`` 为 true 表示模型没给出可用草案、这条是按系统规划兜底生成的；
    指导者照样可以改，只是「AI 依据学情」这一层没有生效。
    """

    knowledge_point: KnowledgePointOut
    target_count: int
    reason: str
    degraded: bool

    @classmethod
    def from_draft(cls, draft: TaskDraft) -> TaskDraftOut:
        return cls(
            knowledge_point=KnowledgePointOut(
                id=draft.knowledge_point.id,
                name=draft.knowledge_point.name,
            ),
            target_count=draft.target_count,
            reason=draft.reason,
            degraded=draft.degraded,
        )


class GuideMessageOut(BaseModel):
    """一条留言：谁写的、写给谁、说了什么、何时写的。

    学习者只读它，指导者发完也从同一个模型看到自己刚说的那句——两端看的是
    同一条记录，不会一边说发出去了、一边没收到。
    """

    id: int
    guide_name: str
    learner_id: str
    text: str
    created_at: str

    @classmethod
    def from_message(cls, message: GuideMessage) -> GuideMessageOut:
        return cls(
            id=message.id,
            guide_name=message.guide_name,
            learner_id=message.learner_id,
            text=message.text,
            created_at=message.created_at,
        )


class GuideMessageIn(BaseModel):
    """指导者要发的留言正文；空白与超长都在请求体这一层拦下。"""

    text: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
