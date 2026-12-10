"""学情分析（MVP）：依据答题记录估计各知识点的掌握度。

掌握度 = 该知识点最近 N 题的正确率（算法见 sliding_window，N 来自集中配置）。
这里只做估计，不单独落库：答题记录是唯一的事实来源，每次诊断都从记录重算。
估计结果供路径规划选点、进度视图展示与「已掌握几个」计数——三处用同一份数，
不会出现「进度条 100% 却说一个都没掌握」。正赛升级为 ELO + 遗忘曲线时，替换
本模块的算法即可。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.config import AppConfig
from app.models import AnswerRecord
from app.sliding_window import sliding_window_mastery


@dataclass(frozen=True)
class RecentAttempt:
    """滑动窗口里的一次作答：题目 ID、对错与时间，给掌握度面板逐条展示（#13）。"""

    question_id: str
    correct: bool
    ts: str


@dataclass(frozen=True)
class MasteryProfile:
    """学情分析的输出：诊断阶段得出的各知识点掌握度。"""

    answers: dict[str, list[AnswerRecord]]
    """各知识点的答题记录，按作答先后；没练过的知识点不在其中。"""

    mastery: dict[str, float]
    """每个知识点 → 掌握度估计（0–1）：练满滑动窗口用正确率，否则用中性先验。"""

    enough_evidence: dict[str, bool]
    """每个知识点是否已练满窗口（该点已答题数 ≥ N）：区分「真估计」与「先验」。"""

    def answers_for(self, point_id: str) -> list[AnswerRecord]:
        """某知识点的答题记录，按作答先后；没练过就是空列表。"""
        return self.answers.get(point_id, [])

    def displayed_mastery(self, point_id: str) -> float | None:
        """进度视图用：没练过的知识点没有估计，返回 None；其余与选点用的估计一致。"""
        return self.mastery[point_id] if self.answers_for(point_id) else None

    def recent_attempts(self, point_id: str, window_size: int) -> list[RecentAttempt]:
        """滑动窗口里的最近作答，旧→新：与掌握度估计同一批事实，逐条展示用（#13）。"""
        return [
            RecentAttempt(
                question_id=record.question_id,
                correct=record.correct,
                ts=record.answered_at,
            )
            for record in self.answers_for(point_id)[-window_size:]
        ]


def analyse(
    records: Sequence[AnswerRecord], knowledge_point_ids: Iterable[str], config: AppConfig
) -> MasteryProfile:
    """诊断：把学习者的答题记录折算成各知识点的掌握度。

    滑动窗口要练满 N 题，正确率才作数：没练满的知识点按中性先验估计——配置
    保证先验低于达标阈值，不至于答对一题就被判为已掌握。
    """
    answers: dict[str, list[AnswerRecord]] = {}
    for record in records:
        answers.setdefault(record.knowledge_point.id, []).append(record)

    mastery: dict[str, float] = {}
    enough_evidence: dict[str, bool] = {}
    for point_id in knowledge_point_ids:
        point_answers = answers.get(point_id, [])
        enough = len(point_answers) >= config.mastery_window_size
        enough_evidence[point_id] = enough
        window = sliding_window_mastery(
            [record.correct for record in point_answers], config.mastery_window_size
        )
        mastery[point_id] = (
            window if enough and window is not None else config.neutral_prior_mastery
        )
    return MasteryProfile(answers=answers, mastery=mastery, enough_evidence=enough_evidence)
