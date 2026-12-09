"""Tutor 引导护栏：泄题识别与兜底提示的纯函数行为。

这两个都是纯函数，测试直接给字符串，不经过 provider 或数据库；HTTP 层的
答疑行为在 test_tutor.py 里经 API 观察。
"""

from __future__ import annotations

import pytest

from app.tutor import fallback_hint
from app.tutor_guidance import pending_reveal_chars, reveals_answer

ANSWER = 7


@pytest.mark.parametrize(
    "reply",
    [
        "答案是 7",
        "答案就是7",
        "正确答案是：７",
        "结果就是 7",
        "所以等于 7。",
        "就是 7 呀",
        "答案 = 7",
    ],
)
def test_explicit_answer_reveal_is_flagged(reply: str) -> None:
    """明说答案的句式（含全角数字/标点）一律判为泄题。"""
    assert reveals_answer(reply, ANSWER) is True


@pytest.mark.parametrize(
    "reply",
    [
        "把 7 拆成 3 和 4，你觉得先加哪个？",
        "先算 2 + 5，再看看下一步。",
        "答案是 17 吗？",
        "答案不是 7 哦，再想想。",
        "你写的 7 是不是早了点？想一想为什么。",
        "先看看例题 2 + 3 = ?，再读一遍题目。",
        "你已经写出 7 了，可它还不是最后的得数。",
    ],
)
def test_guidance_with_numbers_is_not_flagged(reply: str) -> None:
    """数字只是引导里的操作数，不是明说答案，不能误判。"""
    assert reveals_answer(reply, ANSWER) is False


def test_fallback_hint_mentions_example_and_question_without_revealing() -> None:
    """兜底提示引用例题与题面、确定性、且不含答案。"""
    hint = fallback_hint("2 + 3 = ?", "2 + 5 = ?")

    assert "2 + 3 = ?" in hint
    assert "2 + 5 = ?" in hint
    assert "答案是" not in hint
    assert reveals_answer(hint, ANSWER) is False
    assert hint == fallback_hint("2 + 3 = ?", "2 + 5 = ?")


@pytest.mark.parametrize(
    ("reply", "held"),
    [
        # 数字可能还没说完：从「答案」起整截都要压住
        ("这道题很简单，答案", 2),
        ("这道题很简单，答案是 1", 5),
        ("结果就是", 4),
        ("所以等于 15", 5),
        ("正确答案是：７", 7),
    ],
)
def test_trailing_reveal_is_held_back(reply: str, held: int) -> None:
    """流式下末尾「正在报数」的那一截要被识别出来（长度含数字），先压住不发。"""
    assert pending_reveal_chars(reply) == held


@pytest.mark.parametrize(
    "reply",
    [
        "把 7 拆成 3 和 4，你觉得先加哪个？",
        "先算 2 + 5，再看看下一步。",
        "答案是 15。",  # 已经收完（末尾不是数字），不需要再压
        "答案不是 7 哦，再想想。",
        "",
    ],
)
def test_finished_or_plain_text_is_not_held_back(reply: str) -> None:
    """收完的句子、以及普通引导里的数字都不压——压住只会让回复卡顿。"""
    assert pending_reveal_chars(reply) == 0
