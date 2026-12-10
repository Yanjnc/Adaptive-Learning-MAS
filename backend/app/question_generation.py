"""出题智能体：按知识点 + 难度档 + 例题结构生成变式题，并过校验门。

LLM 输出不可信，所以每次生成都要重算题面、核对数值范围与档位；不合格就
重新调用 provider，最多 ``question_generation_attempts`` 次。用尽仍失败抛
``QuestionGenerationError``，由协调者降级为例题变形（工单 07）；只有连降级
都做不出时，才由 API 层转成 503。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from app.agent_traces import TraceContext, record_outcome
from app.graph import KnowledgePointNode
from app.models import Difficulty
from app.providers import LLMOutputError, LLMProvider, LLMProviderError, LLMRequest
from app.question_validation import QuestionInvalid, validate_question, validate_solution

SYSTEM_PROMPT = (
    "你是人教版小学数学出题老师。请沿用给定例题的题型结构，按指定难度档生成一道变式题。"
    "术语与表述按人教版教材的口径（如「20以内进位加法」「十几减几」），"
    '只输出一个 JSON 对象，格式为 {"stem": "题面", "answer": 整数答案, '
    '"solution": "分步解题过程"}。'
    "solution 用中文分步写出计算过程，每一步写成等式（如「3 + 4 = 7」），"
    "最后一步给出答案；不要输出单位或 Markdown。"
)


class QuestionGenerationError(Exception):
    """连续多次生成都未通过校验或 provider 一直报错。

    ``attempts`` 是已经用掉的尝试次数：协调者的降级埋点据此把兜底行接在重试
    序号之后（轨迹的 attempt 不重号）。默认 0 覆盖「连降级都做不出」的抛法
    ——例题结构解析不了时一次尝试都没发生。
    """

    def __init__(self, message: str, *, attempts: int = 0) -> None:
        super().__init__(message)
        self.attempts = attempts


@dataclass(frozen=True)
class QuestionDraft:
    """一道刚生成、已通过校验但尚未落库的变式题。

    ``solution`` 是分步解题过程：答对时随判分一起公布，答错时按需取回。
    它和题面、答案走同一道校验门，不合格的草稿不会走到学习者面前。
    """

    stem: str
    answer: int
    solution: str


class QuestionGenerator:
    """出题智能体：调 provider、解析 JSON、过校验门，失败重试。"""

    def __init__(self, provider: LLMProvider, *, max_attempts: int) -> None:
        self._provider = provider
        self._max_attempts = max_attempts

    def generate(
        self,
        point: KnowledgePointNode,
        difficulty: Difficulty,
        *,
        trace: TraceContext | None = None,
    ) -> QuestionDraft:
        """生成并校验一道题；每次尝试都重新调用 provider。

        ``trace`` 接了埋点（#13 D1 主路径）时，每次 provider 调用的返回/抛错处
        各记一行轨迹：attempt 从 0 起数，产出被校验门拒绝记 failed（摘要存被
        拒的原文），provider 不可用记 degraded，可用记 ok。
        """
        request = build_request(point, difficulty)
        band = point.difficulty_bands[difficulty]
        last_error = "未尝试"

        for attempt in range(self._max_attempts):
            started = time.perf_counter()
            # 每轮先置空再调 provider：provider 可能在 complete 内部就抛
            # LLMOutputError（DeepSeek 返回空内容），那时根本不存在「拿到的原文」，
            # 摘要应如实为空，而不是沿用上一轮的 raw 或未绑定。
            raw = ""
            try:
                raw = self._provider.complete(request)
                draft = _parse_draft(raw)
                validate_question(draft.stem, draft.answer, band)
                validate_solution(draft.stem, draft.answer, draft.solution)
            except LLMOutputError as exc:
                # 两种事实共用这个异常类型：拿到文本但被解析拒绝 → failed（会重试）；
                # provider 压根没给出文本（空回复）→ degraded，与 Tutor 同一口径。
                outcome = "failed" if raw.strip() else "degraded"
                record_outcome(
                    trace,
                    attempt=attempt,
                    started=started,
                    provider=self._provider.provider_name,
                    outcome=outcome,
                    degraded_reason=str(exc),
                    output_summary=raw,
                )
                last_error = str(exc)
                continue
            except QuestionInvalid as exc:
                record_outcome(
                    trace,
                    attempt=attempt,
                    started=started,
                    provider=self._provider.provider_name,
                    outcome="failed",
                    degraded_reason=str(exc),
                    output_summary=raw,
                )
                last_error = str(exc)
                continue
            except LLMProviderError as exc:
                record_outcome(
                    trace,
                    attempt=attempt,
                    started=started,
                    provider=self._provider.provider_name,
                    outcome="degraded",
                    degraded_reason=str(exc),
                    output_summary="",
                )
                last_error = str(exc)
                continue

            record_outcome(
                trace,
                attempt=attempt,
                started=started,
                provider=self._provider.provider_name,
                outcome="ok",
                degraded_reason=None,
                output_summary=draft.stem,
            )
            return draft

        raise QuestionGenerationError(
            f"连续 {self._max_attempts} 次出题失败：{last_error}", attempts=self._max_attempts
        )


def build_request(point: KnowledgePointNode, difficulty: Difficulty) -> LLMRequest:
    """拼出题提示：知识点、例题、目标档位与该档参考题。

    ``知识点:`` / ``难度:`` 是稳定的结构化标记，测试里的假 provider 靠它
    认出该出哪一档的题，不必解析自然语言。
    """
    reference = point.question_at(difficulty, 0)
    band = point.difficulty_bands[difficulty]
    user = "\n".join(
        [
            f"知识点: {point.id}",
            f"知识点名称: {point.name}",
            f"难度: {difficulty.value}",
            f"例题: {point.example.stem}",
            f"例题讲解: {point.example.explanation}",
            f"该档参考题: {reference.stem}",
            (
                f"数值要求: 运算项数 {band.terms}，"
                f"每个数不超过 {band.max_operand}，结果不超过 {band.max_result}"
            ),
        ]
    )
    # agent 标进请求（#8 C）：Token 统计按智能体分组，调用边界不必再传一遍。
    return LLMRequest(system=SYSTEM_PROMPT, user=user, agent="question_gen")


def _parse_draft(raw: str) -> QuestionDraft:
    """把模型输出解析成题面、整数答案与解题步骤；容忍 Markdown 围栏，其余严格拒绝。"""
    data = _load_json_object(raw)
    stem = data.get("stem")
    answer = data.get("answer")
    solution = data.get("solution")

    if not isinstance(stem, str) or not stem.strip():
        raise LLMOutputError(f"出题结果缺少非空题面: {raw!r}")
    if not isinstance(answer, int) or isinstance(answer, bool):
        raise LLMOutputError(f"出题结果的答案必须是整数: {raw!r}")
    if not isinstance(solution, str) or not solution.strip():
        raise LLMOutputError(f"出题结果缺少非空解题步骤: {raw!r}")
    return QuestionDraft(stem=stem.strip(), answer=answer, solution=solution.strip())


def _load_json_object(raw: str) -> dict[str, object]:
    """读取一个 JSON 对象；允许模型用 ```json 围栏包住结果。"""
    text = raw.strip()
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMOutputError(f"出题结果不是合法 JSON: {raw!r}") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise LLMOutputError(f"出题结果不是合法 JSON: {raw!r}") from None

    if not isinstance(data, dict):
        raise LLMOutputError(f"出题结果必须是 JSON 对象: {raw!r}")
    return data
