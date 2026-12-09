"""滑动窗口掌握度：MVP 的掌握度算法（Implementation Decision 6）。

掌握度 = 最近 N 题的正确率；窗口不足 N 题时按已有作答计算，
没有任何作答就没有估计。正赛升级为 ELO + 遗忘曲线，算法可替换。
"""

from __future__ import annotations

from collections.abc import Sequence


def sliding_window_mastery(results: Sequence[bool], window_size: int) -> float | None:
    """按滑动窗口正确率给出掌握度（0.0–1.0）；无作答时返回 None。"""
    if window_size < 1:
        raise ValueError(f"窗口 N 至少为 1，收到 {window_size}")
    window = list(results[-window_size:])
    if not window:
        return None
    return sum(window) / len(window)
