"""学情分析：依据答题记录估计各知识点的掌握度。

掌握度算法由集中配置选择，对上层保持同一个 ``analyse`` 接口：
- ``elo``（默认）：ELO 能力估计 × 遗忘曲线保持率（见 ``app.elo``）；
- ``sliding_window``：最近 N 题正确率（对比基线，见 ``app.sliding_window``）。

这里只做估计，不单独落库：答题记录是唯一的事实来源，每次诊断都从记录重算。
估计结果供路径规划选点、进度视图展示与「已掌握几个」计数——三处用同一份数，
不会出现「进度条 100% 却说一个都没掌握」。学习循环与难度档推演对算法无感知。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import AppConfig, MasteryAlgorithm
from app.elo import estimate, is_due_for_review
from app.models import AnswerRecord
from app.sliding_window import sliding_window_mastery


@dataclass(frozen=True)
class RecentAttempt:
    """一次作答：题目 ID、对错与时间，给掌握度面板逐条展示（#13）。"""

    question_id: str
    correct: bool
    ts: str


@dataclass(frozen=True)
class MasteryProfile:
    """学情分析的输出：诊断阶段得出的各知识点掌握度与算法口径。"""

    answers: dict[str, list[AnswerRecord]]
    """各知识点的答题记录，按作答先后；没练过的知识点不在其中。"""

    mastery: dict[str, float]
    """每个知识点 → 掌握度估计（0–1）；没练过的知识点用中性先验。"""

    enough_evidence: dict[str, bool]
    """每个知识点是否已有足够证据：滑动窗口要求练满 N 题，ELO 至少答过一题。"""

    algorithm: MasteryAlgorithm
    """本次诊断使用的算法。"""

    ratings: dict[str, float | None]
    """ELO 能力评分；滑动窗口算法或没练过时为 None。"""

    retention: dict[str, float | None]
    """遗忘曲线记忆保持率（0–1）；滑动窗口算法或没练过时为 None。"""

    review_due: frozenset[str]
    """到期复习的知识点：曾经达标，但遗忘衰减后掌握度跌破达标阈值。"""

    def answers_for(self, point_id: str) -> list[AnswerRecord]:
        """某知识点的答题记录，按作答先后；没练过就是空列表。"""
        return self.answers.get(point_id, [])

    def displayed_mastery(self, point_id: str) -> float | None:
        """进度视图用：没练过的知识点没有估计，返回 None；其余与选点用的估计一致。"""
        return self.mastery[point_id] if self.answers_for(point_id) else None

    def recent_attempts(self, point_id: str, window_size: int | None) -> list[RecentAttempt]:
        """最近作答，旧→新；滑动窗口取最近 N 题，ELO 取全部历史（None）。"""
        answers = self.answers_for(point_id)
        if window_size is not None:
            answers = answers[-window_size:]
        return [
            RecentAttempt(
                question_id=record.question_id,
                correct=record.correct,
                ts=record.answered_at,
            )
            for record in answers
        ]


def analyse(
    records: Sequence[AnswerRecord],
    knowledge_point_ids: Iterable[str],
    config: AppConfig,
    now: datetime | None = None,
) -> MasteryProfile:
    """诊断：把学习者的答题记录折算成各知识点的掌握度。

    没练过的知识点按中性先验估计——配置保证先验低于达标阈值，不至于一步没练
    就被判为已掌握。``now`` 供遗忘曲线计算距上次作答的时间，缺省取当前 UTC。
    """
    answers: dict[str, list[AnswerRecord]] = {}
    for record in records:
        answers.setdefault(record.knowledge_point.id, []).append(record)

    moment = now if now is not None else datetime.now(UTC)
    mastery: dict[str, float] = {}
    enough_evidence: dict[str, bool] = {}
    ratings: dict[str, float | None] = {}
    retention: dict[str, float | None] = {}
    review_due: set[str] = set()

    for point_id in knowledge_point_ids:
        point_answers = answers.get(point_id, [])
        if config.mastery_algorithm is MasteryAlgorithm.ELO:
            result = estimate(point_answers, config, now=moment)
            enough_evidence[point_id] = result.mastery is not None
            mastery[point_id] = (
                result.mastery if result.mastery is not None else config.neutral_prior_mastery
            )
            ratings[point_id] = result.rating
            retention[point_id] = result.retention
            if is_due_for_review(result, config):
                review_due.add(point_id)
            continue

        enough = len(point_answers) >= config.mastery_window_size
        enough_evidence[point_id] = enough
        window = sliding_window_mastery(
            [record.correct for record in point_answers], config.mastery_window_size
        )
        mastery[point_id] = (
            window if enough and window is not None else config.neutral_prior_mastery
        )
        ratings[point_id] = None
        retention[point_id] = None

    return MasteryProfile(
        answers=answers,
        mastery=mastery,
        enough_evidence=enough_evidence,
        algorithm=config.mastery_algorithm,
        ratings=ratings,
        retention=retention,
        review_due=frozenset(review_due),
    )
