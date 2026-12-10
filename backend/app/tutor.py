"""Tutor 智能体：以小学生能理解的口吻做引导性答疑。

提示词要求「引导优先、不直接给出答案」，但提示词永远不能当保证：回复是否
泄露答案由 ``app.tutor_guidance.reveals_answer`` 在程序侧再判一次，命中就
换成 ``fallback_hint`` 的确定性提示。provider 报错、回复为空同样兜底，练习
循环因此不会被答疑拖垮（与出题降级同一套思路，见 coordinator）。

提示里的 ``角色: Tutor`` / ``知识点:`` / ``题目:`` / ``例题:`` /
``例题讲解:`` 是稳定结构化标记，测试与假 provider 靠它认出答疑请求，不必
解析自然语言（沿用出题提示的约定）。
"""

from __future__ import annotations

import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from app import system_log
from app.agent_traces import TraceContext, record_outcome
from app.graph import KnowledgePointNode
from app.models import Question
from app.providers import LLMProvider, LLMProviderError, LLMRequest
from app.tutor_guidance import pending_reveal_chars, reveals_answer
from app.tutor_messages import TutorMessage

SYSTEM_PROMPT = (
    "你是人教版小学数学 Tutor，陪小学生想明白一道错题。"
    "引导优先，不直接给出答案：用提问、类比和例题一步一步带他想，"
    "一次只问一个小问题，用小学生能听懂的话，"
    "术语按人教版教材的口径（如「进位」「退位」「凑十法」）。"
    "不要说出最终答案，也不要替他把计算做完。"
    "只输出要对小学生说的那段话，不要 JSON、不要标题、不要解释你的做法。"
)


class TutorError(Exception):
    """provider 报错，或回复不可用（空/只有空白）——由协调者换成兜底提示。"""


class TutorLeak(Exception):
    """流式回复中途说出了最终答案——由协调者截断并换成兜底提示。

    只在流式路径出现：非流式拿到的是一整段，命中就整段换掉，没有「中途」
    这回事。
    """


@dataclass(frozen=True)
class TutorReply:
    """一次答疑的结果：对学习者说的话，以及是否用了兜底提示。"""

    text: str
    degraded: bool


class Tutor:
    """Tutor（agent）：拼提示、调一次 provider、守住「不泄露答案」这条线。"""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    def reply(
        self,
        point: KnowledgePointNode,
        question: Question,
        history: Sequence[TutorMessage],
        message: str | None,
        trace: TraceContext | None = None,
    ) -> TutorReply:
        """给出引导回复；provider 只调用一次（生产 provider 自己包了重试）。

        失败或回复无用抛 ``TutorError``；回复明确泄题时换成内置兜底提示。
        泄题走 ``degraded=True``：学习者看到的不是模型原话，值得如实标注。

        ``trace`` 接了埋点（#13 D1 主路径）时，provider 调用的返回/抛错处记
        一行轨迹（attempt=0）：故障与空回复记 degraded，可用记 ok。泄题护栏
        命中同样记 degraded（D2）——学习者看到的是后端换上的兜底提示，不是
        模型原话，记 ok 会让时间线与实际回复对不上。
        """
        request = build_request(point, question, history, message)
        started = time.perf_counter()
        try:
            raw = self._provider.complete(request)
        except LLMProviderError as exc:
            record_outcome(
                trace,
                attempt=0,
                started=started,
                provider=self._provider.provider_name,
                outcome="degraded",
                degraded_reason=str(exc),
                output_summary="",
            )
            _log_degraded("Tutor 调用失败，已换成兜底提示", str(exc))
            raise TutorError(f"答疑调用失败: {exc}") from exc

        text = raw.strip()
        if not text:
            record_outcome(
                trace,
                attempt=0,
                started=started,
                provider=self._provider.provider_name,
                outcome="degraded",
                degraded_reason="答疑回复为空",
                output_summary="",
            )
            _log_degraded("Tutor 回复为空，已换成兜底提示", "答疑回复为空")
            raise TutorError("答疑回复为空")
        if reveals_answer(text, question.answer):
            hint = fallback_hint(point.example.stem, question.stem)
            record_outcome(
                trace,
                attempt=0,
                started=started,
                provider=self._provider.provider_name,
                outcome="degraded",
                degraded_reason="回复泄露最终答案，已换成兜底提示",
                output_summary=hint,
            )
            _log_degraded("Tutor 回复泄露答案，已换成兜底提示", "回复泄露答案")
            return TutorReply(text=hint, degraded=True)
        record_outcome(
            trace,
            attempt=0,
            started=started,
            provider=self._provider.provider_name,
            outcome="ok",
            degraded_reason=None,
            output_summary=text,
        )
        return TutorReply(text=text, degraded=False)

    def stream(
        self,
        point: KnowledgePointNode,
        question: Question,
        history: Sequence[TutorMessage],
        message: str | None,
        trace: TraceContext | None = None,
    ) -> Iterator[str]:
        """流式给出引导回复：逐片产出，泄题护栏逐片复查（#4）。

        提示与红线跟 ``reply`` 完全同一套，差别只在时机：每收一片先判一次，
        命中就停止产出并抛 ``TutorLeak``。判据是**整段已收到的文本**（不是
        单片），所以和一次性判整段等价。

        比非流式多一道「提前量」：末尾正在报出的那截（「答案是 1」这类）先
        压住不发，等下一个字符到了再定。否则答案 15 会先吐出「答案是 1」——
        数字虽不完整，误导已经发生。压住的内容最后仍要过同一道判据。

        provider 故障抛 ``TutorError``；一片内容都没有同样算失败。

        ``trace`` 接了埋点（#13 D1 主路径）时，provider 流的收尾/抛错处记一
        行轨迹（attempt=0，时长从取流开始算到收尾）：故障与空回复记 degraded，
        完整收下记 ok；泄题护栏命中同样记 degraded（D2），摘要落下发的兜底提示。
        """
        request = build_request(point, question, history, message)
        seen = ""
        pending = ""
        started = time.perf_counter()
        try:
            for chunk in self._provider.stream(request):
                if not chunk:
                    continue
                # 开头只有空白的分片先压住：学习者不该先看到一段空气，等第一句
                # 有字的话到了再开始；已经出过字之后，空白照常透传（排版要用）。
                if not seen.strip() and not chunk.strip():
                    continue
                seen += chunk
                if reveals_answer(seen, question.answer):
                    # 命中护栏：协调者会把整段换成兜底提示，这里连降级行一起记
                    # （D2）——摘要是协调者即将下发的那句确定性提示，与回复一致。
                    record_outcome(
                        trace,
                        attempt=0,
                        started=started,
                        provider=self._provider.provider_name,
                        outcome="degraded",
                        degraded_reason="流式回复泄露最终答案，已换成兜底提示",
                        output_summary=fallback_hint(point.example.stem, question.stem),
                    )
                    _log_degraded("Tutor 流式回复泄露答案，已换成兜底提示", "回复泄露答案")
                    raise TutorLeak(f"流式回复泄题：{seen}")
                pending += chunk
                hold = pending_reveal_chars(pending)
                if len(pending) > hold:
                    yield pending[: len(pending) - hold]
                    pending = pending[len(pending) - hold :]
        except LLMProviderError as exc:
            record_outcome(
                trace,
                attempt=0,
                started=started,
                provider=self._provider.provider_name,
                outcome="degraded",
                degraded_reason=str(exc),
                output_summary="",
            )
            _log_degraded("Tutor 流式调用失败，已换成兜底提示", str(exc))
            raise TutorError(f"答疑调用失败: {exc}") from exc

        if not seen.strip():
            record_outcome(
                trace,
                attempt=0,
                started=started,
                provider=self._provider.provider_name,
                outcome="degraded",
                degraded_reason="答疑回复为空",
                output_summary="",
            )
            _log_degraded("Tutor 流式回复为空，已换成兜底提示", "答疑回复为空")
            raise TutorError("答疑回复为空")
        # 收尾：被压住的那截已经过 ``seen`` 的判定，照常发出去。
        if pending:
            yield pending
        record_outcome(
            trace,
            attempt=0,
            started=started,
            provider=self._provider.provider_name,
            outcome="ok",
            degraded_reason=None,
            output_summary=seen,
        )


def _log_degraded(message: str, detail: str) -> None:
    """降级进系统日志（#8 D）：warning 级、事件 ``tutor_degraded``、来源 tutor。

    ``provider_error`` 那行说明「这次调用没成」，这行说明「学习者拿到的是后端
    换上的兜底提示」——机制与业务后果两件事，都要有据可查。
    """
    system_log.log_event(
        "warning",
        "tutor_degraded",
        message,
        detail=detail,
        source="tutor",
    )


def fallback_hint(example_stem: str, question_stem: str) -> str:
    """确定性兜底提示：引用例题与当前题面，不调 LLM、不含最终答案。

    纯函数：同样输入永远得到同一句提示。
    """
    return (
        f"先别急着算完。看看例题：{example_stem}。"
        f"再读一遍这道题：{question_stem}。你觉得第一步该先算什么？"
    )


def build_request(
    point: KnowledgePointNode,
    question: Question,
    history: Sequence[TutorMessage],
    message: str | None,
) -> LLMRequest:
    """拼答疑提示：稳定标记 + 例题 + 对话历史 + 学习者这次的话。"""
    lines = [
        "角色: Tutor",
        f"知识点: {point.id}",
        f"知识点名称: {point.name}",
        f"题目: {question.stem}",
        f"例题: {point.example.stem}",
        f"例题讲解: {point.example.explanation}",
        "对话历史:",
    ]
    if history:
        lines.extend(
            f"- {'学习者' if entry.role == 'learner' else 'Tutor'}: {entry.text}"
            for entry in history
        )
    else:
        lines.append("- （还没有对话）")
    said = message.strip() if message and message.strip() else "（我答错了，想请你引导我）"
    lines.append(f"学习者这次的话: {said}")
    return LLMRequest(system=SYSTEM_PROMPT, user="\n".join(lines), agent="tutor")
