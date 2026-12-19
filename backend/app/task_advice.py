"""任务建议（spec 实现决策 16）：指导者布置学习任务时的 AI 草案。

「AI 建议、人拍板」：这里只出草案——练哪个知识点、多少题、依据是什么——
指导者在表单里改过、点了确认才成为学习任务。它不参与学习循环：运行时练
哪个点仍由路径规划按掌握度决定，任务优先（决策 8）也是人拍板的结果。

分工照出题那一套：学情分析与路径规划先把事实算好（各知识点的掌握度、先修
是否达标、系统规划的下一个点），LLM 只在这些事实里挑一个点、定个题量、说明
依据；输出再过一道程序化校验（知识点必须在可布置的范围里、题量是整数、有
依据）。provider 不可用或输出不合规时退回确定性草案，并标明是降级。

提示里的 ``角色: 任务建议`` 是稳定标记，测试里的假 provider 靠它认出这类请求。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.config import AppConfig, MasteryAlgorithm
from app.graph import KnowledgeGraph, KnowledgePointNode
from app.mastery import MasteryProfile
from app.models import KnowledgePoint
from app.providers import LLMOutputError, LLMProvider, LLMProviderError, LLMRequest
from app.tasks import MAX_TASK_TARGET_COUNT

MARKER = "角色: 任务建议"

SYSTEM_PROMPT = (
    "你是小学数学指导者（家长或老师）的学习任务助手。请依据给定的学情，"
    "为这位学习者起草一条练习任务草案：从标注「可以布置」的知识点里选一个最该练的，"
    "定一个题量，并用一两句中文向指导者说明依据。"
    "系统规划的下一个知识点是默认选择；指导者填了学校进度、且与某个可以布置的知识点"
    "对应时，可以优先选它。不要选先修未达标或已有进行中任务的知识点。"
)

OUTPUT_FORMAT_PROMPT = (
    '只输出一个 JSON 对象，格式为 {"knowledge_point_id": "知识点ID", '
    '"target_count": 整数题量, "reason": "依据"}，不要输出解释或 Markdown。'
)

# 输出不合规重试一次，仍不合格就降级：建议是辅助，不值得为一个点反复调模型。
# provider 本身报错不在这里重试——生产 provider 已经自带重试，再叠一层只会让
# 指导者多点一次「AI 建议」就多等一轮。
MAX_ATTEMPTS = 2
REASON_MAX_CHARS = 200
SCHEDULE_NOTE_MAX_CHARS = 500


class NoPointToAssign(Exception):
    """现在没有可以建议的知识点：可布置的知识点都已经有进行中的任务。"""


@dataclass(frozen=True)
class TaskDraft:
    """一条任务草案；``degraded`` 表示它来自确定性兜底而不是模型。"""

    knowledge_point: KnowledgePoint
    target_count: int
    reason: str
    degraded: bool


class TaskAdvisor:
    """任务建议：拼学情提示、调 provider、过校验门，不行就退回确定性草案。"""

    def __init__(self, graph: KnowledgeGraph, provider: LLMProvider) -> None:
        self._graph = graph
        self._provider = provider
        self._points = {point.id: point for point in graph.knowledge_points}

    def draft(
        self,
        profile: MasteryProfile,
        config: AppConfig,
        schedule_note: str,
        taken: frozenset[str] = frozenset(),
    ) -> TaskDraft:
        """起草一条任务。

        ``profile`` 是学情分析对这位学习者的结论；``taken`` 是已经有进行中任务的
        知识点——不重复建议，布置了也会被判重复。没有可建议的点时抛
        ``NoPointToAssign``，这时不会去调模型。
        """
        frontier = _frontier(self._graph, profile, config, taken)
        # 都掌握了就没有「下一个点」：改成复习，最久没练的排前面。
        ordered = frontier or _least_recently_practised_first(self._graph, profile)
        candidates = [point_id for point_id in ordered if point_id not in taken]
        if not candidates:
            raise NoPointToAssign(ordered)

        request = build_request(self._graph, profile, candidates, set(taken), schedule_note, config)
        allowed = set(candidates)
        for _ in range(MAX_ATTEMPTS):
            try:
                raw = self._provider.complete(request)
            except LLMProviderError:
                break
            try:
                return _parse_draft(raw, self._points, allowed)
            except LLMOutputError:
                continue
        return _fallback_draft(self._points[candidates[0]], reviewing=not frontier, config=config)


def build_request(
    graph: KnowledgeGraph,
    profile: MasteryProfile,
    candidates: list[str],
    taken: set[str],
    schedule_note: str,
    config: AppConfig,
) -> LLMRequest:
    """拼任务建议提示：学情事实 + 可布置范围 + 指导者填的学校进度。

    ``知识点ID | 名称 | 掌握情况 | 状态`` 是稳定的结构化行，测试里的假 provider
    靠它断言提示内容。学校进度是指导者的自由输入，压成一行再放进提示，免得
    里面的换行冒充出别的提示行。
    """
    lines = [
        MARKER,
        f"掌握度算法: {config.mastery_algorithm.value}",
        f"达标阈值: {config.mastery_threshold}",
        _algorithm_params_line(config),
        f"系统规划的下一个知识点: {candidates[0] if candidates else '（都已掌握）'}",
        "各知识点学情:",
    ]
    assignable = set(candidates)
    for point in graph.knowledge_points:
        lines.append(
            f"- {point.id} | {point.name} | {_mastery_text(profile, point.id)} | "
            f"{_status(point.id, profile, config, assignable, taken)}"
        )
    note = " ".join(schedule_note.split())[:SCHEDULE_NOTE_MAX_CHARS]
    lines.append(f"学校进度（指导者填写，可能为空）: {note or '（未填写）'}")
    low, high = _target_count_range(config)
    system = f"{SYSTEM_PROMPT}题量建议取 {low} 到 {high} 题。{OUTPUT_FORMAT_PROMPT}"
    return LLMRequest(system=system, user="\n".join(lines), agent="task_advice")


def _target_count_range(config: AppConfig) -> tuple[int, int]:
    """题量建议范围随集中配置的窗口基数派生：默认 N=3 时为 6 到 12 题。"""
    low = 2 * config.mastery_window_size
    high = min(4 * config.mastery_window_size, MAX_TASK_TARGET_COUNT)
    return low, max(low, high)


def _algorithm_params_line(config: AppConfig) -> str:
    """把当前掌握度算法的关键参数写进提示：默认 ELO 时不再提滑动窗口。"""
    if config.mastery_algorithm is MasteryAlgorithm.SLIDING_WINDOW:
        return f"滑动窗口题数: {config.mastery_window_size}"
    return (
        f"ELO 参数: K={config.elo_k_factor:g}, 尺度={config.elo_rating_scale:g}, "
        f"半衰期={config.elo_half_life_days:g}天, "
        f"难度评分=低{config.elo_difficulty_low:g}/"
        f"中{config.elo_difficulty_medium:g}/高{config.elo_difficulty_high:g}"
    )


def _mastery_text(profile: MasteryProfile, point_id: str) -> str:
    answers = profile.answers_for(point_id)
    shown = profile.displayed_mastery(point_id)
    if shown is None:
        return "尚未练过"
    correct = sum(1 for record in answers if record.correct)
    return f"掌握度 {shown:.2f}（已练 {len(answers)} 题，对 {correct} 题）"


def _status(
    point_id: str,
    profile: MasteryProfile,
    config: AppConfig,
    assignable: set[str],
    taken: set[str],
) -> str:
    if point_id in taken:
        return "已有进行中的任务"
    if point_id in assignable:
        return "可以布置（复习）" if _mastered(profile, config, point_id) else "可以布置"
    return "已掌握" if _mastered(profile, config, point_id) else "先修未达标"


def _mastered(profile: MasteryProfile, config: AppConfig, point_id: str) -> bool:
    return profile.mastery.get(point_id, 0.0) >= config.mastery_threshold


def _frontier(
    graph: KnowledgeGraph, profile: MasteryProfile, config: AppConfig, taken: frozenset[str]
) -> list[str]:
    """可以布置的知识点：先修要么已达标、要么正被进行中的任务攻克，自身还没掌握。

    与 ``graph.select_knowledge_point`` 同一条规则，只多认一种「先修已有着落」——
    正在被任务攻克的知识点算先修已覆盖。不这么算的话，孩子刚开始做「10 以内
    加法」的任务，指导者就再也建议不出任何下一个点：先修栏里永远差这一格。
    顺序即图谱顺序，第一个就是系统规划会选的那个点。
    """
    prerequisites: dict[str, set[str]] = {point.id: set() for point in graph.knowledge_points}
    for edge in graph.edges:
        prerequisites[edge.target].add(edge.source)
    mastered = {
        point_id for point_id, value in profile.mastery.items() if value >= config.mastery_threshold
    }
    satisfied = mastered | taken
    return [
        point.id
        for point in graph.knowledge_points
        if point.id not in mastered and prerequisites[point.id] <= satisfied
    ]


def _least_recently_practised_first(graph: KnowledgeGraph, profile: MasteryProfile) -> list[str]:
    """复习顺序：最久没练的在前；没练过的排最前，同级按图谱顺序。"""

    def last_answered(point_id: str) -> str:
        answers = profile.answers_for(point_id)
        return answers[-1].answered_at if answers else ""

    ordered = sorted(
        enumerate(graph.knowledge_points), key=lambda item: (last_answered(item[1].id), item[0])
    )
    return [point.id for _, point in ordered]


def _fallback_draft(point: KnowledgePointNode, *, reviewing: bool, config: AppConfig) -> TaskDraft:
    """确定性草案：模型不可用时的兜底。

    有「下一个点」就按路径规划给；都在复习就给最久没练的。题量取集中配置
    窗口基数的两倍（默认 6 题）：够练出稳定估计，还留出答错的余量。
    提示里的题量建议范围也从同一配置派生，不在提示词里写死数字。
    """
    count = 2 * config.mastery_window_size
    if reviewing:
        reason = (
            f"AI 建议暂时不可用。知识点都已经掌握，先复习最久没练的「{point.name}」，"
            f"做 {count} 题巩固一下。"
        )
    else:
        reason = (
            f"AI 建议暂时不可用，先按路径规划给出：下一个该练的是「{point.name}」，"
            f"先做 {count} 题看看掌握情况。"
        )
    return TaskDraft(
        knowledge_point=KnowledgePoint(id=point.id, name=point.name),
        target_count=count,
        reason=reason,
        degraded=True,
    )


def _parse_draft(raw: str, points: dict[str, KnowledgePointNode], allowed: set[str]) -> TaskDraft:
    """把模型输出解析并校验成草案；任何一项不合格都抛 ``LLMOutputError``。

    题量越界不判死，夹到范围内：点选对了就有用，题量指导者本来还能改。
    """
    data = _load_json_object(raw)
    point_id = data.get("knowledge_point_id")
    count = data.get("target_count")
    reason = data.get("reason")

    if not isinstance(point_id, str) or point_id not in allowed:
        raise LLMOutputError(f"任务草案的知识点不在可布置范围内: {raw!r}")
    if not isinstance(count, int) or isinstance(count, bool):
        raise LLMOutputError(f"任务草案的题量必须是整数: {raw!r}")
    if not isinstance(reason, str) or not reason.strip():
        raise LLMOutputError(f"任务草案缺少依据: {raw!r}")
    return TaskDraft(
        knowledge_point=KnowledgePoint(id=point_id, name=points[point_id].name),
        target_count=min(max(count, 1), MAX_TASK_TARGET_COUNT),
        reason=reason.strip()[:REASON_MAX_CHARS],
        degraded=False,
    )


def _load_json_object(raw: str) -> dict[str, object]:
    """读取一个 JSON 对象；允许模型用 ```json 围栏包住结果，其余严格拒绝。"""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.removeprefix("json")
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMOutputError(f"任务草案不是合法 JSON: {raw!r}") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise LLMOutputError(f"任务草案不是合法 JSON: {raw!r}") from None
    if not isinstance(data, dict):
        raise LLMOutputError(f"任务草案必须是 JSON 对象: {raw!r}")
    return data
