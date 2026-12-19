"""ELO + 遗忘曲线的确定性算法（纯函数缝隙）。

用已知数值的算例钉住方向与边界：答对升、答错降、难题答对涨得少；
遗忘曲线按半衰期指数衰减；无作答没有估计。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from test_graph import valid_graph_data

from app.config import AppConfig, MasteryAlgorithm
from app.elo import (
    estimate,
    expected_score,
    is_due_for_review,
    mastery_from_rating,
    retention_after,
    updated_rating,
)
from app.graph import parse_graph, select_knowledge_point
from app.mastery import analyse
from app.models import AnswerRecord, Difficulty, KnowledgePoint


def config(**overrides: object) -> AppConfig:
    """一份合法的 ELO 配置：默认值下 3 题连对可从 0.5 跨过 0.8 达标线。"""
    values: dict[str, object] = {
        "mastery_algorithm": "elo",
        "mastery_window_size": 3,
        "mastery_threshold": 0.8,
        "neutral_prior_mastery": 0.5,
        "correct_streak_to_raise_difficulty": 2,
        "wrong_streak_to_lower_difficulty": 1,
        "elo_k_factor": 64,
        "elo_rating_scale": 100,
        "elo_initial_rating": 1000,
        "elo_reference_rating": 1000,
        "elo_difficulty_low": 900,
        "elo_difficulty_medium": 1000,
        "elo_difficulty_high": 1100,
        "elo_half_life_days": 7,
    }
    values.update(overrides)
    return AppConfig.model_validate(values)


def record(
    correct: bool,
    difficulty: Difficulty = Difficulty.MEDIUM,
    answered_at: str = "2026-12-01T00:00:00+00:00",
    point_id: str = "add-within-10",
) -> AnswerRecord:
    return AnswerRecord(
        learner_id="learner-a",
        question_id=f"gen:{point_id}:medium:0",
        question_stem="3 + 4 = ?",
        knowledge_point=KnowledgePoint(id=point_id, name=point_id),
        difficulty=difficulty,
        answer="7" if correct else "8",
        correct=correct,
        answered_at=answered_at,
    )


def test_expected_score_is_one_half_at_equal_ratings() -> None:
    """能力评分等于题目评分时，答对期望是 0.5。"""
    assert expected_score(1000, 1000, rating_scale=100) == pytest.approx(0.5)


def test_correct_answer_raises_rating_by_k_times_surprise() -> None:
    """答对升分：起步 1000 对中档题，答对后加 K*(1-0.5)=32，到 1032。"""
    assert updated_rating(1000, True, 1000, k_factor=64, rating_scale=100) == pytest.approx(1032.0)


def test_wrong_answer_lowers_rating_by_k_times_expected() -> None:
    """答错降分：同样起步答错扣 K*0.5=32，到 968。"""
    assert updated_rating(1000, False, 1000, k_factor=64, rating_scale=100) == pytest.approx(968.0)


def test_correct_answer_to_a_harder_question_raises_more() -> None:
    """难题答对的信息量更大：同样答对，高档题带来的涨分高于低档题。"""
    easy_gain = updated_rating(1000, True, 900, k_factor=64, rating_scale=100) - 1000
    hard_gain = updated_rating(1000, True, 1100, k_factor=64, rating_scale=100) - 1000

    assert hard_gain > easy_gain > 0


def test_mastery_from_rating_maps_reference_to_one_half() -> None:
    """参考评分对应掌握度 0.5；高出 100 分（一个尺度）对应 10/11。"""
    assert mastery_from_rating(1000, reference_rating=1000, rating_scale=100) == pytest.approx(0.5)
    assert mastery_from_rating(1100, reference_rating=1000, rating_scale=100) == pytest.approx(
        10 / 11
    )


def test_forgetting_curve_halves_every_half_life() -> None:
    """遗忘曲线：经过一个半衰期保持率减半，两个半衰期剩四分之一。"""
    assert retention_after(0, half_life_days=7) == pytest.approx(1.0)
    assert retention_after(7, half_life_days=7) == pytest.approx(0.5)
    assert retention_after(14, half_life_days=7) == pytest.approx(0.25)


def test_negative_elapsed_time_does_not_inflate_retention() -> None:
    """时钟回拨或未来时间戳不能让保持率超过 1。"""
    assert retention_after(-3, half_life_days=7) == pytest.approx(1.0)


def test_estimate_without_answers_has_no_rating_or_mastery() -> None:
    """没练过就没有能力评分、保持率与掌握度估计。"""
    result = estimate([], config(), now=datetime(2026, 12, 1, tzinfo=UTC))

    assert result.rating is None
    assert result.retention is None
    assert result.mastery is None


def test_estimate_three_correct_crosses_the_default_threshold() -> None:
    """三题连对（中、中、高）后掌握度越过默认 0.8 达标线；两题时还没到。"""
    now = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    cfg = config()

    two = estimate(
        [record(True), record(True, answered_at="2026-12-01T00:00:01+00:00")],
        cfg,
        now=now,
    )
    three = estimate(
        [
            record(True),
            record(True, answered_at="2026-12-01T00:00:01+00:00"),
            record(True, Difficulty.HIGH, answered_at="2026-12-01T00:00:02+00:00"),
        ],
        cfg,
        now=now,
    )

    assert two.mastery is not None and two.mastery < cfg.mastery_threshold
    assert three.mastery is not None and three.mastery >= cfg.mastery_threshold
    assert three.rating is not None and three.rating > (two.rating or 0)


def test_estimate_decays_with_time_since_last_practice() -> None:
    """同样三题连对，隔一个半衰期再诊断时掌握度腰斩。"""
    cfg = config()
    answers = [
        record(True),
        record(True, answered_at="2026-12-01T00:00:01+00:00"),
        record(True, Difficulty.HIGH, answered_at="2026-12-01T00:00:02+00:00"),
    ]

    fresh = estimate(answers, cfg, now=datetime(2026, 12, 1, 0, 0, 2, tzinfo=UTC))
    stale = estimate(answers, cfg, now=datetime(2026, 12, 8, 0, 0, 2, tzinfo=UTC))

    assert fresh.mastery is not None and stale.mastery is not None
    assert stale.retention == pytest.approx(0.5)
    assert stale.mastery == pytest.approx(fresh.mastery * 0.5)


def test_analyse_switches_algorithm_from_the_same_interface() -> None:
    """同一个 analyse 接口按集中配置切换算法：ELO 与滑动窗口输出同一份掌握度字段。"""
    now = datetime(2026, 12, 1, 0, 0, 3, tzinfo=UTC)
    answers = [
        record(True, point_id="a"),
        record(True, answered_at="2026-12-01T00:00:01+00:00", point_id="a"),
        record(False, answered_at="2026-12-01T00:00:02+00:00", point_id="a"),
    ]

    elo_profile = analyse(answers, ["a", "b"], config(), now=now)
    sliding_profile = analyse(
        answers,
        ["a", "b"],
        config(mastery_algorithm="sliding_window", mastery_window_size=3),
        now=now,
    )

    assert elo_profile.algorithm is MasteryAlgorithm.ELO
    assert elo_profile.enough_evidence["a"] is True
    assert elo_profile.ratings["a"] is not None
    assert elo_profile.retention["a"] == pytest.approx(1.0, abs=1e-4)
    assert elo_profile.mastery["a"] < 0.8
    assert elo_profile.mastery["b"] == 0.5  # 没练过的点仍用中性先验供选点
    assert elo_profile.displayed_mastery("b") is None

    assert sliding_profile.algorithm is MasteryAlgorithm.SLIDING_WINDOW
    assert sliding_profile.enough_evidence["a"] is True
    assert sliding_profile.ratings["a"] is None
    assert sliding_profile.retention["a"] is None
    assert sliding_profile.mastery["a"] == pytest.approx(2 / 3)


def test_single_answer_is_enough_for_elo_but_not_for_sliding_window() -> None:
    """证据口径随算法走：ELO 答一题即有估计；滑动窗口仍要练满窗口。"""
    now = datetime(2026, 12, 1, 0, 0, 1, tzinfo=UTC)
    answers = [record(True, point_id="a")]

    elo_profile = analyse(answers, ["a"], config(), now=now)
    sliding_profile = analyse(
        answers,
        ["a"],
        config(mastery_algorithm="sliding_window", mastery_window_size=3),
        now=now,
    )

    assert elo_profile.enough_evidence["a"] is True
    assert sliding_profile.enough_evidence["a"] is False
    assert sliding_profile.mastery["a"] == 0.5


def test_forgetting_decay_returns_a_mastered_point_to_review() -> None:
    """三题连对掌握入口知识点后前进；隔一个半衰期后掌握度跌破阈值，规划重新选它复习。"""
    cfg = config()
    graph = parse_graph(valid_graph_data())
    start = datetime(2026, 12, 1, 0, 0, 3, tzinfo=UTC)
    answers = [
        record(True, point_id="a"),
        record(True, answered_at="2026-12-01T00:00:01+00:00", point_id="a"),
        record(True, Difficulty.HIGH, "2026-12-01T00:00:02+00:00", "a"),
        record(True, point_id="b"),
        record(True, answered_at="2026-12-01T00:00:01+00:00", point_id="b"),
        record(True, Difficulty.HIGH, "2026-12-01T00:00:02+00:00", "b"),
    ]

    fresh = analyse(answers, ["a", "b", "c"], cfg, now=start)
    assert fresh.mastery["a"] >= cfg.mastery_threshold
    selected_fresh = select_knowledge_point(graph, fresh.mastery, cfg.mastery_threshold)
    assert selected_fresh is not None and selected_fresh.id == "c"

    later = datetime(2026, 12, 8, 0, 0, 2, tzinfo=UTC)
    stale = analyse(answers, ["a", "b", "c"], cfg, now=later)
    assert stale.retention["a"] == pytest.approx(0.5)
    assert stale.mastery["a"] < cfg.mastery_threshold
    assert stale.review_due == frozenset({"a", "b"})
    selected_stale = select_knowledge_point(
        graph,
        stale.mastery,
        cfg.mastery_threshold,
        review_due=stale.review_due,
        retention=stale.retention,
    )
    assert selected_stale is not None and selected_stale.id == "a"


def test_review_is_due_only_after_mastery_decays_below_threshold() -> None:
    """到期复习：曾经达标、但遗忘衰减后掌握度跌破阈值；未到期、从未达标与没练过都不算。"""
    cfg = config()
    mastered = [
        record(True),
        record(True, answered_at="2026-12-01T00:00:01+00:00"),
        record(True, Difficulty.HIGH, "2026-12-01T00:00:02+00:00"),
    ]
    fresh = estimate(mastered, cfg, now=datetime(2026, 12, 1, 0, 0, 2, tzinfo=UTC))
    stale = estimate(mastered, cfg, now=datetime(2026, 12, 8, 0, 0, 2, tzinfo=UTC))
    one_correct = estimate([record(True)], cfg, now=datetime(2026, 12, 8, tzinfo=UTC))

    assert is_due_for_review(fresh, cfg) is False
    assert is_due_for_review(stale, cfg) is True
    assert is_due_for_review(one_correct, cfg) is False
    assert is_due_for_review(estimate([], cfg, now=datetime(2026, 12, 1, tzinfo=UTC)), cfg) is False


def test_analyse_marks_due_review_points_from_historical_times() -> None:
    """带历史时间的记录：刚掌握未到期不算复习点，隔一个半衰期后标为到期复习。"""
    cfg = config()
    answers = [
        record(True, point_id="a"),
        record(True, answered_at="2026-12-01T00:00:01+00:00", point_id="a"),
        record(True, Difficulty.HIGH, "2026-12-01T00:00:02+00:00", "a"),
    ]

    fresh = analyse(answers, ["a", "b"], cfg, now=datetime(2026, 12, 1, 0, 0, 2, tzinfo=UTC))
    stale = analyse(answers, ["a", "b"], cfg, now=datetime(2026, 12, 8, 0, 0, 2, tzinfo=UTC))

    assert fresh.review_due == frozenset()
    assert stale.review_due == frozenset({"a"})


def test_sliding_window_has_no_forgetting_review_points() -> None:
    """滑动窗口没有遗忘衰减，不产生到期复习点（对比基线行为不变）。"""
    answers = [record(True), record(True), record(True)]
    profile = analyse(
        answers,
        ["a"],
        config(mastery_algorithm="sliding_window", mastery_window_size=3),
        now=datetime(2026, 12, 8, tzinfo=UTC),
    )

    assert profile.review_due == frozenset()
