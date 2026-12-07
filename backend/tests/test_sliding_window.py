"""滑动窗口掌握度计算的确定性算法（spec Testing Decisions 的辅助缝隙）。

无 I/O，直接在纯函数上构造边界用例：空窗口、含错题、刚满窗、窗口滑动。
"""

from __future__ import annotations

import pytest

from app.sliding_window import sliding_window_mastery


def test_empty_window_yields_no_mastery() -> None:
    """空窗口：还没有任何作答，就没有掌握度估计。"""
    assert sliding_window_mastery([], window_size=3) is None


def test_window_with_wrong_answers_gives_partial_mastery() -> None:
    """含错题：两题对一题，掌握度是一半，而不是全对。"""
    assert sliding_window_mastery([True, False], window_size=3) == pytest.approx(0.5)


def test_exactly_full_window_counts_every_answer() -> None:
    """刚满窗：窗口恰好装下 N 题时，三题对两题得 2/3。"""
    assert sliding_window_mastery([True, True, False], window_size=3) == pytest.approx(2 / 3)


def test_window_slides_and_drops_oldest_answers() -> None:
    """窗口滑动：超过 N 题后只看最近 N 题，最早的一次答错掉出窗口。"""
    assert sliding_window_mastery([False, True, True, True], window_size=3) == pytest.approx(1.0)


@pytest.mark.parametrize("window_size", [0, -1])
def test_window_size_below_one_is_rejected(window_size: int) -> None:
    """窗口 N 至少为 1：配置了非法值时立即失败，而不是悄悄算错。"""
    with pytest.raises(ValueError):
        sliding_window_mastery([True, False], window_size=window_size)
