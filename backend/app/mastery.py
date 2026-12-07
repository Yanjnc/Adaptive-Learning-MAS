"""学情分析（MVP）：依据答题记录估计各知识点的掌握度。

掌握度 = 该知识点最近 N 题的正确率（算法见 sliding_window，N 来自集中配置）。
这里只做估计，不单独落库：答题记录是唯一的事实来源，每次诊断都从记录重算。
估计结果供路径规划选点与进度视图展示。正赛升级为 ELO + 遗忘曲线时，替换本
模块的算法即可。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.config import AppConfig
from app.models import AnswerRecord
from app.sliding_window import sliding_window_mastery


@dataclass(frozen=True)
class MasteryProfile:
    """学情分析的输出：诊断阶段得出的各知识点掌握度。"""

    answers: dict[str, list[AnswerRecord]]
    """各知识点的答题记录，按作答先后；没练过的知识点不在其中。"""

    mastery: dict[str, float]
    """有作答的知识点 → 最近 N 题的正确率；供进度视图展示。"""

    estimates: dict[str, float]
    """每个知识点 → 供路径规划选点的掌握度估计。"""

    def answers_for(self, point_id: str) -> list[AnswerRecord]:
        """某知识点的答题记录，按作答先后；没练过就是空列表。"""
        return self.answers.get(point_id, [])

    def correctness(self, point_id: str) -> list[bool]:
        """某知识点的对错序列，供难度档推演。"""
        return [record.correct for record in self.answers_for(point_id)]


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
    for point_id, point_answers in answers.items():
        window = sliding_window_mastery(
            [record.correct for record in point_answers], config.mastery_window_size
        )
        if window is not None:
            mastery[point_id] = window

    estimates: dict[str, float] = {}
    for point_id in knowledge_point_ids:
        enough_evidence = len(answers.get(point_id, [])) >= config.mastery_window_size
        estimates[point_id] = mastery[point_id] if enough_evidence else config.neutral_prior_mastery
    return MasteryProfile(answers=answers, mastery=mastery, estimates=estimates)
