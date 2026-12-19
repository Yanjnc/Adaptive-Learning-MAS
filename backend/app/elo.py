"""ELO 能力估计 + 遗忘曲线：掌握度 v2 的确定性算法。

- 能力评分（rating）按 ELO 更新：答对升、答错降；难题答对的信息量更大。
- 掌握度 = 能力评分换算到 0–1（参考评分处为 0.5）× 记忆保持率。
- 记忆保持率按艾宾浩斯遗忘曲线随时间指数衰减，半衰期来自集中配置；
  久未练习的知识点掌握度随之下降，路径规划会重新选到它复习。

全部是纯函数：给定答题记录、配置与当前时刻，结果可复现；不读写数据库。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import AppConfig
from app.models import AnswerRecord, Difficulty


@dataclass(frozen=True)
class EloEstimate:
    """单个知识点在某个时刻的 ELO 估计；没练过时三项都是 None。"""

    rating: float | None
    retention: float | None
    mastery: float | None


def difficulty_rating(config: AppConfig, difficulty: Difficulty) -> float:
    """把难度档换成 ELO 题目评分（低/中/高递增，来自集中配置）。"""
    if difficulty is Difficulty.LOW:
        return config.elo_difficulty_low
    if difficulty is Difficulty.MEDIUM:
        return config.elo_difficulty_medium
    return config.elo_difficulty_high


def expected_score(rating: float, difficulty_rating: float, rating_scale: float) -> float:
    """ELO 期望得分：能力评分相对题目评分的逻辑函数值，范围 (0, 1)。"""
    if rating_scale <= 0:
        raise ValueError(f"ELO 尺度必须为正，收到 {rating_scale}")
    exponent = (difficulty_rating - rating) / rating_scale
    return 1.0 / (1.0 + math.pow(10.0, exponent))


def updated_rating(
    rating: float,
    correct: bool,
    difficulty_rating: float,
    *,
    k_factor: float,
    rating_scale: float,
) -> float:
    """按一次作答更新能力评分：R' = R + K × (结果 − 期望得分)。"""
    if k_factor <= 0:
        raise ValueError(f"ELO 步长 K 必须为正，收到 {k_factor}")
    expected = expected_score(rating, difficulty_rating, rating_scale)
    outcome = 1.0 if correct else 0.0
    return rating + k_factor * (outcome - expected)


def mastery_from_rating(rating: float, *, reference_rating: float, rating_scale: float) -> float:
    """把能力评分换算成 0–1 掌握度：参考评分处为 0.5，评分越高掌握度越高。"""
    if rating_scale <= 0:
        raise ValueError(f"ELO 尺度必须为正，收到 {rating_scale}")
    exponent = (reference_rating - rating) / rating_scale
    return 1.0 / (1.0 + math.pow(10.0, exponent))


def retention_after(elapsed_days: float, half_life_days: float) -> float:
    """遗忘曲线保持率：每过一个半衰期减半；未来时间戳或负间隔按 1 处理。"""
    if half_life_days <= 0:
        raise ValueError(f"遗忘半衰期必须为正，收到 {half_life_days}")
    elapsed = max(0.0, elapsed_days)
    return math.exp(-math.log(2.0) * elapsed / half_life_days)


def is_due_for_review(result: EloEstimate, config: AppConfig) -> bool:
    """是否到期复习：上次练习时已达标，但遗忘衰减后当前掌握度跌破达标阈值。

    没练过、或能力估计换算的掌握度本就未达标的知识点不是复习点——那属于
    正常的新知识点/未达标重练；当前掌握度仍达标说明还没遗忘到需要复习。
    """
    if result.rating is None or result.mastery is None:
        return False
    ability_mastery = mastery_from_rating(
        result.rating,
        reference_rating=config.elo_reference_rating,
        rating_scale=config.elo_rating_scale,
    )
    return ability_mastery >= config.mastery_threshold and result.mastery < config.mastery_threshold


def estimate(answers: Sequence[AnswerRecord], config: AppConfig, *, now: datetime) -> EloEstimate:
    """从某知识点的答题记录（按作答先后）估计当前能力与掌握度。

    能力评分从 ``elo_initial_rating`` 起步，逐题按 ELO 更新；掌握度再乘上
    距最近一次作答的遗忘保持率。没有作答就没有估计。
    """
    if not answers:
        return EloEstimate(rating=None, retention=None, mastery=None)

    rating = config.elo_initial_rating
    for record in answers:
        rating = updated_rating(
            rating,
            record.correct,
            difficulty_rating(config, record.difficulty),
            k_factor=config.elo_k_factor,
            rating_scale=config.elo_rating_scale,
        )

    last_answered = _parse_timestamp(answers[-1].answered_at)
    elapsed_days = (now - last_answered).total_seconds() / 86_400.0
    retention = retention_after(elapsed_days, config.elo_half_life_days)
    mastery = (
        mastery_from_rating(
            rating,
            reference_rating=config.elo_reference_rating,
            rating_scale=config.elo_rating_scale,
        )
        * retention
    )
    return EloEstimate(rating=rating, retention=retention, mastery=mastery)


def _parse_timestamp(value: str) -> datetime:
    """解析答题时间戳；不带时区的按 UTC 处理，与记录落库口径一致。"""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
