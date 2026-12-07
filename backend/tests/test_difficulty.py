"""难度档升降的确定性算法（spec Testing Decisions 的辅助缝隙）。

升降档的常规路径（连对升档、答错降档、阈值改配置即改行为）由 HTTP 层的
test_progression.py 覆盖；这里只补 HTTP 层构造代价过高的边界用例：封顶封底、
「连续」的语义、整段历史的推演。
"""

from __future__ import annotations

import pytest

from app.config import AppConfig
from app.difficulty import difficulty_after
from app.models import Difficulty


def config(**overrides: int) -> AppConfig:
    """一份合法配置：连对 2 题升档、答错 1 题降档（默认值，个别用例按需覆盖）。"""
    values: dict[str, int | float] = {
        "mastery_window_size": 3,
        "mastery_threshold": 0.8,
        "neutral_prior_mastery": 0.5,
        "correct_streak_to_raise_difficulty": 2,
        "wrong_streak_to_lower_difficulty": 1,
    }
    values.update(overrides)
    return AppConfig.model_validate(values)


def test_new_knowledge_point_starts_at_medium() -> None:
    """还没练过的知识点从中档起步：不预设学习者水平，先给中间的挑战。"""
    assert difficulty_after([], config()) is Difficulty.MEDIUM


def test_difficulty_is_capped_at_the_hardest_tier() -> None:
    """已是最难不再升：连对很多题也停在高档。"""
    assert difficulty_after([True] * 10, config()) is Difficulty.HIGH


def test_difficulty_is_floored_at_the_easiest_tier() -> None:
    """已是最易不再降：连错很多题也停在低档。"""
    assert difficulty_after([False] * 10, config()) is Difficulty.LOW


def test_streak_must_be_consecutive_to_raise() -> None:
    """升档要求「连续」答对：中间夹一道错题，答对的总数够了也不升档。"""
    # 降档阈值放宽到 5，免得那道错题把档位拉下去，单独看「连续」这一条。
    relaxed = config(wrong_streak_to_lower_difficulty=5)

    assert difficulty_after([True, False, True], relaxed) is Difficulty.MEDIUM


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ([True, True, False], Difficulty.MEDIUM),
        ([False, False, True, True], Difficulty.MEDIUM),
        ([False, True, True], Difficulty.MEDIUM),
    ],
)
def test_raising_and_lowering_compose_over_the_whole_history(
    results: list[bool], expected: Difficulty
) -> None:
    """档位按整段历史逐步推演：升过档再答错会落回来，降过档再连对也会升上去。"""
    assert difficulty_after(results, config()) is expected


def test_raising_twice_from_the_easiest_tier_reaches_the_hardest() -> None:
    """升档可以连着升：低档连对两组后到高档。"""
    assert difficulty_after([False, True, True, True, True], config()) is Difficulty.HIGH
