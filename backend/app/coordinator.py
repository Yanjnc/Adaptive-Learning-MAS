"""协调者：驱动学习循环（诊断→规划→练习；答疑见工单 08）。

学习循环不另存一份会话状态：每次请求都由学情分析从答题记录重新诊断，再交
路径规划选点。于是中断后凭匿名 ID 回来自然接上，掌握度与难度档也不会和答题
记录对不上。各智能体是独立模块（学情分析 mastery、路径规划 graph.select_knowledge_point、
难度档 difficulty、出题 question_generation），协调者只负责阶段流转（ADR-0001）。
"""

from __future__ import annotations

import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import UTC, datetime

from app import system_log
from app.agent_traces import TraceContext, record_outcome
from app.config import AppConfig, MasteryAlgorithm, load_config
from app.content import load_knowledge_graph
from app.difficulty import practice_slot
from app.generated import (
    GeneratedQuestion,
    generated_question_id,
    get_generated,
    get_generated_by_id,
    save_generated,
    slot_of,
)
from app.graph import (
    KnowledgeGraph,
    KnowledgePointNode,
    knowledge_point_order,
    select_knowledge_point,
)
from app.mastery import MasteryProfile, RecentAttempt, analyse
from app.models import AnswerRecord, Difficulty, KnowledgePoint, Question
from app.providers import LLMProvider
from app.question_fallback import fallback_draft
from app.question_generation import QuestionGenerationError, QuestionGenerator
from app.records import records_for_learner, save_answer
from app.tasks import TaskProgress, active_task
from app.tutor import Tutor, TutorError, TutorLeak, fallback_hint
from app.tutor_messages import TutorMessage, messages_for, save_message


@dataclass(frozen=True)
class TutorExchange:
    """一次答疑的对外结果：给学习者的回复，以及它是不是兜底提示。"""

    reply: str
    degraded: bool


@dataclass(frozen=True)
class SubmissionResult:
    """一次判分的结果：对错，以及答对时随判分一起公布的解题步骤。

    答错时 ``solution`` 为 None——反馈块不推送答案，学习者要自己点「看步骤」
    才按题取回（spec 实现决策 19）。步骤与引导分属两处，互不覆盖。
    """

    correct: bool
    solution: str | None


class QuestionMoved(Exception):
    """提交指向的题已经不是当前题：上一次作答已把出题位推走（连点、双标签页、旧页面）。

    这种提交不能判分：判到推进后的出题位上会记下学习者没见过的题目快照，
    答案碰巧相等还会记成答对，污染掌握度与连对计数。
    """


class UnknownQuestion(Exception):
    """答疑指向的题目不存在：ID 拼错，或库被换过（换了库，旧题快照也就没了）。"""


class SolutionLocked(Exception):
    """学习者还没作答这道题就请求解题步骤：先自己算，答错再看步骤。

    这不是「题不存在」，但同样回 404：不让未作答者凭一个猜到的/别处看到的
    题目 ID 绕过「先自己算」直接拿答案。
    """


@dataclass(frozen=True)
class PointMastery:
    """单个知识点的掌握度与它的口径：None 表示还没练过、没有估计。

    ``sample_sufficient`` 说明这份估计是不是有证据的估计；不足时 ``mastery``
    只是中性先验。    ``recent_attempts`` 是参与展示的作答，逐条对错给掌握度面板
    展示（#13）——前端不再自己写死「阈值 0.8 / 窗口 3」。``rating`` 与
    ``retention`` 只在 ELO + 遗忘曲线算法下有值；``review_due`` 表示按遗忘
    曲线已到期待复习。
    """

    knowledge_point: KnowledgePoint
    mastery: float | None
    sample_sufficient: bool
    recent_attempts: list[RecentAttempt]
    rating: float | None
    retention: float | None
    review_due: bool


@dataclass(frozen=True)
class LearningProgress:
    """学习循环的当前状态：在练哪个知识点、已掌握多少、各知识点掌握度。

    ``task`` 是此刻排进学习循环的那条学习任务（没有任务就是系统规划在选点）：
    练习页页首据此显示任务行，而不是另发一次请求。
    """

    knowledge_point: KnowledgePoint
    mastered_points: int
    total_points: int
    completed: bool
    mastery: list[PointMastery]
    task: TaskProgress | None
    mastery_algorithm: MasteryAlgorithm


@dataclass(frozen=True)
class _Location:
    """诊断→规划的结论：该练哪个知识点、学情如何、全图谱是否已掌握。"""

    point: KnowledgePointNode
    profile: MasteryProfile
    completed: bool


class Coordinator:
    """协调者（agent）：调度学情分析与路径规划，维护学习循环。"""

    def __init__(
        self,
        graph: KnowledgeGraph,
        provider: LLMProvider,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._graph = graph
        self._provider = provider
        self._points = {point.id: point for point in graph.knowledge_points}
        self._clock = clock

    def _now(self) -> datetime:
        """当前时刻；离线评估可注入确定性时钟，生产默认读系统 UTC 时间。"""
        return self._clock() if self._clock is not None else datetime.now(UTC)

    @property
    def provider(self) -> LLMProvider:
        """装配好的 provider（含记账包装）；教材草案（#8 B）复用同一套调用口径。"""
        return self._provider

    def reload_graph(self) -> None:
        """重新加载图谱并重建节点索引，让新接受的先修边立即生效（#8 B）。

        合并或校验失败只记一行日志并保留旧图：指导者刚接受一条边，不该因此
        让正在答题的学习者收到 500。``content.load_knowledge_graph`` 每次重读，
        这里重建的是协调者手里的快照。
        """
        try:
            graph = load_knowledge_graph()
        except Exception as exc:  # 读文件/解析/校验失败都不换图，只留痕
            system_log.log_event(
                "warning",
                "graph_reload_failed",
                "图谱重载失败，保留旧图继续运行",
                detail=f"{type(exc).__name__}: {exc}"[:500],
                source="coordinator",
            )
            return
        self._graph = graph
        self._points = {point.id: point for point in graph.knowledge_points}

    def current_point(self, learner_id: str) -> KnowledgePointNode:
        """诊断→规划：学习者现在该练的知识点。"""
        return self._locate(learner_id).point

    def knowledge_point(self, point_id: str) -> KnowledgePoint | None:
        """按 ID 找图谱里的知识点；没有这个点返回 None（布置学习任务时校验用）。"""
        found = self._points.get(point_id)
        return None if found is None else KnowledgePoint(id=found.id, name=found.name)

    def mastery_profile(self, learner_id: str) -> MasteryProfile:
        """诊断阶段的结论：各知识点掌握度（AI 任务建议据此挑点、说依据）。

        与学习循环用的是同一次诊断，所以「AI 建议练这个点」与「系统规划练这个点」
        看到的是同一份学情，不会各说各话。
        """
        return self._locate(learner_id).profile

    def current_question(self, learner_id: str) -> Question:
        """诊断→规划→练习（出题）：当前知识点在它当前难度档上的下一道变式题。

        变式题按出题位缓存：先查缓存，没有再调出题智能体生成、过校验门、落库。
        协调者本身不存会话状态，缓存的是内容而非学习者进度，所以同一出题位
        任何学习者拿到的都是同一道题，而掌握度与档位仍由答题记录推演。

        被指导者屏蔽的题不再出（#8 A）：**屏蔽不是删行，而是让该出题位不再被
        选中**——题与审核记录都留着，指导者能改主意，审核页也还看得见它。命中
        屏蔽位就顺延到档内下一个题位继续查；没缓存的位置照常现场生成，新生成的
        题是待审核（pending），所以顺延必然终止。``submit_answer`` 调的也是这个
        函数，「看到的那道题」与「判分的那道题」因此仍是同一道。
        """
        located = self._locate(learner_id)
        config = load_config()
        answers = located.profile.answers_for(located.point.id)
        slot = practice_slot(answers, config)
        generated = self._servable_generated(
            located.point, slot.difficulty, slot.served, answers, config, learner_id
        )
        return Question(
            id=generated.id,
            knowledge_point=KnowledgePoint(id=located.point.id, name=located.point.name),
            stem=generated.stem,
            answer=generated.answer,
            difficulty=generated.difficulty,
            degraded=generated.source == "fallback",
            solution=generated.solution,
        )

    def _servable_generated(
        self,
        point: KnowledgePointNode,
        difficulty: Difficulty,
        served: int,
        answers: list[AnswerRecord],
        config: AppConfig,
        learner_id: str,
    ) -> GeneratedQuestion:
        """从当前出题位往后找第一道可出的题，被屏蔽的位与已做过的位都跳过。

        - 屏蔽位跳过：指导者否掉的题不能再给任何学习者看到（#8 A）。
        - 已做过的位跳过：顺延出题后，学习者的作答数（``served``）与被顺延到的
          题位不再一一对应——答完 slot 1 之后 ``served`` 才到 1，若不再跳过就会
          把刚做过的 slot 1 再发一遍。答题记录里的题号是判断「做过没有」的唯一
          事实，不另存「已发过」计数。
        """
        answered = _answered_slots(answers, difficulty)
        candidate = served
        while True:
            generated = get_generated(point.id, difficulty, candidate)
            if generated is None:
                return self._generate_and_store(
                    point,
                    difficulty,
                    candidate,
                    config.question_generation_attempts,
                    trace=TraceContext(
                        agent="question_gen",
                        learner_id=learner_id,
                        question_id=generated_question_id(point.id, difficulty, candidate),
                        knowledge_point=point.id,
                        difficulty=difficulty.value,
                        input_kind="question_generation",
                    ),
                )
            if generated.review_status == "blocked" or candidate in answered:
                candidate += 1
                continue
            return generated

    def _generate_and_store(
        self,
        point: KnowledgePointNode,
        difficulty: Difficulty,
        slot: int,
        max_attempts: int,
        trace: TraceContext | None = None,
    ) -> GeneratedQuestion:
        """生成一道通过校验的变式题并落库；LLM 耗尽重试时降级为例题变形。

        降级题同样过校验门、同样落库：出题位此后复用这一道，判分不会错位。
        不事后用 LLM 题覆盖已缓存的降级题——取题与提交之间题面变了会判分错位；
        出题位随作答推进，下一个位会重新尝试 LLM，所以降级是逐位、可自愈的。

        ``trace`` 由协调者构造（只有它同时知道学习者与出题位），交给出题智能体
        在 provider 调用边界记轨迹。降级本身也记一行（#13 D2）：provider=fallback、
        outcome=degraded，attempt 接在重试序号之后，摘要就是实际下发的降级题面
        ——时间线不能只有一串失败却没有「最后用了兜底」这一行。
        """
        generator = QuestionGenerator(self._provider, max_attempts=max_attempts)
        try:
            draft = generator.generate(point, difficulty, trace=trace)
            source = "llm"
        except QuestionGenerationError as exc:
            started = time.perf_counter()
            draft = fallback_draft(point, difficulty, slot)
            record_outcome(
                trace,
                attempt=exc.attempts,
                started=started,
                provider="fallback",
                outcome="degraded",
                degraded_reason=str(exc),
                output_summary=draft.stem,
            )
            source = "fallback"
            # 系统日志（#8 D）：降级不只是轨迹上的一行，也要进指导者能筛的那张表。
            # 机制层面的 provider 失败已由 MeteredProvider 记 provider_error，这里
            # 记的是业务后果——「学习者拿到的题来自例题变形」，两者互补不重复。
            system_log.log_event(
                "warning",
                "question_degraded",
                f"出题重试耗尽，改用例题变形：{point.name}"
                f"（{difficulty.value} 档第 {slot + 1} 题）",
                detail=str(exc),
                source="coordinator",
            )

        return save_generated(
            GeneratedQuestion(
                id=generated_question_id(point.id, difficulty, slot),
                knowledge_point_id=point.id,
                difficulty=difficulty,
                slot=slot,
                stem=draft.stem,
                answer=draft.answer,
                solution=draft.solution,
                source=source,
            )
        )

    def submit_answer(self, learner_id: str, question_id: str, answer: str) -> SubmissionResult:
        """练习：程序判定对错，答题记录（含难度档）落库；答对时一并给出解题步骤。

        判分钉在 ``question_id`` 指向的那道题上：它必须就是当前题，否则抛
        ``QuestionMoved`` 且不落记录。重复提交（连点、回车、双标签页、停在旧
        页面作答）因此只会成功一次，也不会把作答记到学习者没见过的题上。

        答对即公布完整步骤（随本次响应返回）；答错只回对错，步骤留到学习者
        主动「看步骤」时再由 ``reveal_solution`` 取回——不推送、也不扣着不放。

        掌握度与难度档不在这里改：下一次诊断会从答题记录重算，达标即换点。
        """
        question = self.current_question(learner_id)
        if question.id != question_id:
            raise QuestionMoved(f"提交的题 {question_id} 已不是当前题 {question.id}")
        correct = question.is_correct(answer)
        save_answer(learner_id, question, answer, correct, answered_at=self._now())
        solution = question.solution if correct and question.solution else None
        return SubmissionResult(correct=correct, solution=solution)

    def reveal_solution(self, learner_id: str, question_id: str) -> str:
        """按题取回解题步骤：仅限这名学习者已经作答过的题。

        凭 ``question_id`` 回查已生成题（决策 17），找不到即 ``UnknownQuestion``。
        再核对答题记录里确有这道题——否则学习者可以对着还没做的题直接要答案，
        把「先自己算一算」的引导绕过去。步骤为空（升级前的旧缓存题）同样视为
        没有可公布步骤，回 ``UnknownQuestion``，不让界面展示一块空白。
        """
        stored = get_generated_by_id(question_id)
        if stored is None or not stored.solution:
            raise UnknownQuestion(question_id)
        answered = any(
            record.question_id == question_id for record in records_for_learner(learner_id)
        )
        if not answered:
            raise SolutionLocked(question_id)
        return stored.solution

    def ask_tutor(
        self, learner_id: str, message: str | None, question_id: str | None = None
    ) -> TutorExchange:
        """答疑：让 Tutor 就指定的题给出引导性回复，并把对话按题落库。

        ``question_id`` 指向要答疑的题。答错后出题位已经推进，界面换出的新题
        学习者还没做，所以前端把刚作答的那道题传进来；缺省用当前题（正在做的
        这道），不传就是「就屏幕上的题答疑」。

        ``message`` 为空是「答错后自动进入答疑」的触发：此时若最后一条已存
        消息就是 Tutor 的回复，直接返回它、不再调 provider——界面刷新不会
        重复追加自动提示。Tutor 调不通或回复泄题时换成确定性兜底提示，
        仍照常落库，练习循环不受影响。
        """
        question = self._question_for(learner_id, question_id)
        point = self._points[question.knowledge_point.id]
        history = messages_for(learner_id, question.id)
        text = (message or "").strip()

        if not text:
            replay = self._replay_last_reply(history)
            if replay is not None:
                return replay
        else:
            self._save_learner_message(learner_id, point, question, text)

        trace = TraceContext(
            agent="tutor",
            learner_id=learner_id,
            question_id=question.id,
            knowledge_point=point.id,
            difficulty=question.difficulty.value,
            input_kind="tutor_reply",
        )
        try:
            reply = Tutor(self._provider).reply(point, question, history, text, trace=trace)
        except TutorError as exc:
            # 故障兜底行（#13 D2）：与出题兜底同构。Tutor 自己那行只说明「这次调用
            # 没成」，学习者实际拿到的是这里换上的兜底提示——摘要必须落它。
            reply_text = self._record_tutor_fallback(trace, point, question, exc)
            degraded = True
        else:
            reply_text, degraded = reply.text, reply.degraded

        return self._save_tutor_message(learner_id, point, question, reply_text, degraded)

    def stream_tutor(
        self, learner_id: str, message: str | None, question_id: str | None = None
    ) -> Generator[str, None, TutorExchange]:
        """答疑（流式）：规则与 ``ask_tutor`` 同一套，回复改成逐片给出（#4）。

        题目解析在本方法里同步完成——找不到题当场抛 ``UnknownQuestion``，HTTP
        层才能回 404，而不是先开一条 SSE 再在里面报错。真正的取流、泄题护栏
        与落库在返回的生成器里进行，所以本方法本身不是生成器函数。

        生成器正常结束时的返回值（``StopIteration.value``）就是这次答疑的最终
        结果：完整正文与是否降级。客户端应当以它为准——中途泄题时前面的分片
        会被丢弃、换成兜底提示。

        学习者中途关掉页面（生成器被关闭）时回复不落库：宁可让这半句不存在，
        也不把一句被截断的讲解留在历史里。
        """
        question = self._question_for(learner_id, question_id)
        point = self._points[question.knowledge_point.id]
        history = messages_for(learner_id, question.id)
        return self._stream_reply(learner_id, point, question, history, (message or "").strip())

    def _stream_reply(
        self,
        learner_id: str,
        point: KnowledgePointNode,
        question: Question,
        history: list[TutorMessage],
        text: str,
    ) -> Generator[str, None, TutorExchange]:
        """流式答疑的生成器本体：分片照发，收尾落库，降级换成兜底提示。

        ``text`` 为空且最后一条已是 Tutor 回复时，把那条回复原样再放一遍、
        不调 provider——与 ``ask_tutor`` 的幂等一致，刷新页面不会重复生成。
        """
        if not text:
            replay = self._replay_last_reply(history)
            if replay is not None:
                yield replay.reply
                return replay
        else:
            self._save_learner_message(learner_id, point, question, text)

        chunks: list[str] = []
        degraded = False
        trace = TraceContext(
            agent="tutor",
            learner_id=learner_id,
            question_id=question.id,
            knowledge_point=point.id,
            difficulty=question.difficulty.value,
            input_kind="tutor_stream",
        )
        try:
            for chunk in Tutor(self._provider).stream(point, question, history, text, trace=trace):
                chunks.append(chunk)
                yield chunk
        except TutorLeak:
            # 中途泄题：学习者看到的是被截断的半句，换成确定性兜底提示。这条
            # 降级行已由 Tutor 在护栏命中处记下（摘要就是兜底提示），这里不再
            # 补第二行——否则一次答疑在时间线上像是降级了两回。
            degraded = True
            chunks = [fallback_hint(point.example.stem, question.stem)]
            yield chunks[0]
        except TutorError as exc:
            # 一片都没发出去（provider 故障）或中途失败：学习者本来就没拿到可用
            # 回复，同样换成兜底提示，并像出题兜底那样补一行说清「最后用了兜底」。
            degraded = True
            chunks = [self._record_tutor_fallback(trace, point, question, exc)]
            yield chunks[0]

        return self._save_tutor_message(learner_id, point, question, "".join(chunks), degraded)

    def _record_tutor_fallback(
        self,
        trace: TraceContext,
        point: KnowledgePointNode,
        question: Question,
        exc: TutorError,
    ) -> str:
        """Tutor 故障时补记一行兜底轨迹，返回学习者实际收到的兜底提示（#13 D2）。

        与出题兜底行同构：provider=fallback（这是协调者换上的内容，不是一次
        provider 调用）、outcome=degraded、原因照抄 Tutor 的失败说明；Tutor 只有
        一次调用（attempt=0），兜底行因此接在它之后记 attempt=1。摘要必须落实际
        下发的那句提示——只留一行 output_summary="" 的 degraded，指导者看不出
        学习者最后到底看到了什么。
        """
        hint = fallback_hint(point.example.stem, question.stem)
        started = time.perf_counter()
        record_outcome(
            trace,
            attempt=1,
            started=started,
            provider="fallback",
            outcome="degraded",
            degraded_reason=str(exc),
            output_summary=hint,
        )
        return hint

    def _replay_last_reply(self, history: list[TutorMessage]) -> TutorExchange | None:
        """空消息进来时的幂等：最后一条已是 Tutor 回复就原样返回它，不调 provider。

        答错后前端会自动请一次引导，界面刷新、连点都可能再触发一次；没有这道
        闸，每次都会重新生成一段话，历史里就会堆出好几条自动提示。
        """
        if history and history[-1].role == "tutor":
            last = history[-1]
            return TutorExchange(reply=last.text, degraded=last.degraded)
        return None

    def _save_learner_message(
        self, learner_id: str, point: KnowledgePointNode, question: Question, text: str
    ) -> None:
        """把学习者这句话按（学习者, 题目）落库：空消息是自动引导，不落。"""
        save_message(
            TutorMessage(
                learner_id=learner_id,
                question_id=question.id,
                knowledge_point_id=point.id,
                role="learner",
                text=text,
            )
        )

    def _save_tutor_message(
        self,
        learner_id: str,
        point: KnowledgePointNode,
        question: Question,
        text: str,
        degraded: bool,
    ) -> TutorExchange:
        """落库 Tutor 的这句回复并返回对外结果；流式与非流式共用一条落库路径。"""
        stored = save_message(
            TutorMessage(
                learner_id=learner_id,
                question_id=question.id,
                knowledge_point_id=point.id,
                role="tutor",
                text=text,
                degraded=degraded,
            )
        )
        return TutorExchange(reply=stored.text, degraded=stored.degraded)

    def tutor_history(self, learner_id: str, question_id: str | None = None) -> list[TutorMessage]:
        """答疑：这名学习者在指定题上的对话历史，按时间顺序；缺省用当前题。"""
        return messages_for(learner_id, self._question_for(learner_id, question_id).id)

    def _question_for(self, learner_id: str, question_id: str | None) -> Question:
        """要答疑的那道题：缺省或等于当前题就用当前题，否则回变式题缓存里按 ID 找。

        按 ID 找是为了答错后的引导：那时出题位已推进，当前题是学习者还没做的
        新题，而他要问的是刚答错的那道。
        """
        current = self.current_question(learner_id)
        if question_id is None or question_id == current.id:
            return current
        stored = get_generated_by_id(question_id)
        if stored is None or stored.knowledge_point_id not in self._points:
            raise UnknownQuestion(question_id)
        return Question(
            id=stored.id,
            knowledge_point=KnowledgePoint(
                id=stored.knowledge_point_id,
                name=self._points[stored.knowledge_point_id].name,
            ),
            stem=stored.stem,
            answer=stored.answer,
            difficulty=stored.difficulty,
            degraded=stored.source == "fallback",
            solution=stored.solution,
        )

    def progress(self, learner_id: str) -> LearningProgress:
        """诊断→规划，汇报学习者当前在图谱上的位置与各知识点掌握度。"""
        located = self._locate(learner_id)
        config = load_config()
        mastered = sum(
            1
            for estimate in located.profile.mastery.values()
            if estimate >= config.mastery_threshold
        )
        window_size = (
            config.mastery_window_size
            if located.profile.algorithm is MasteryAlgorithm.SLIDING_WINDOW
            else None
        )
        return LearningProgress(
            knowledge_point=KnowledgePoint(id=located.point.id, name=located.point.name),
            mastered_points=mastered,
            total_points=len(self._graph.knowledge_points),
            completed=located.completed,
            mastery=[
                PointMastery(
                    knowledge_point=KnowledgePoint(id=known.id, name=known.name),
                    mastery=located.profile.displayed_mastery(known.id),
                    sample_sufficient=located.profile.enough_evidence[known.id],
                    recent_attempts=located.profile.recent_attempts(known.id, window_size),
                    rating=located.profile.ratings[known.id],
                    retention=located.profile.retention[known.id],
                    review_due=known.id in located.profile.review_due,
                )
                for known in self._graph.knowledge_points
            ],
            task=active_task(learner_id),
            mastery_algorithm=located.profile.algorithm,
        )

    def _locate(self, learner_id: str) -> _Location:
        """诊断→规划，定位学习者：要练的知识点、学情结论、全图谱是否已掌握。"""
        records = records_for_learner(learner_id)
        config = load_config()
        profile = analyse(
            records,
            (point.id for point in self._graph.knowledge_points),
            config,
            now=self._now(),
        )

        # 任务优先于系统规划（spec 实现决策 8）：有未完成的任务就先练它的知识点，
        # 题量做完才轮到路径规划选点。任务指向图谱里已不存在的点时当作没有任务。
        assigned = active_task(learner_id)
        tasked = None if assigned is None else self._points.get(assigned.task.knowledge_point.id)
        if tasked is not None:
            return _Location(point=tasked, profile=profile, completed=False)

        planned = select_knowledge_point(
            self._graph,
            profile.mastery,
            config.mastery_threshold,
            review_due=profile.review_due,
            retention=profile.retention,
        )
        if planned is not None:
            return _Location(point=planned, profile=profile, completed=False)

        # 全部掌握后没有新点可规划：留在最后练过的知识点上温故。
        last_practised = (
            records[-1].knowledge_point.id if records else knowledge_point_order(self._graph)[0]
        )
        return _Location(point=self._points[last_practised], profile=profile, completed=True)


def _answered_slots(answers: list[AnswerRecord], difficulty: Difficulty) -> set[int]:
    """这名学习者在该知识点、该难度档上已经做过哪些出题位。

    只认答题记录里的题目 ID（稳定 ID 里带着出题位）：顺延出题后档内计数与被
    顺延到的题位会错开，凭计数判断「做过没有」不再可靠。解析不出的 ID 忽略。
    """
    slots: set[int] = set()
    for record in answers:
        if record.difficulty is not difficulty:
            continue
        slot = slot_of(record.question_id)
        if slot is not None:
            slots.add(slot)
    return slots
