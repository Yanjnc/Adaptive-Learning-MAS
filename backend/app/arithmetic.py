"""共享的小学四则算术核心：全角归一化、二元运算、未知数反推与优先级求值。

校验门（``question_validation``）与降级出题（``question_fallback``）解析的是
同一套整数算式；这里只放两边语义完全一致的纯算术，不掺题面解析、难度档或
错误文案。运算不成立（除零、除不尽、出现负数）统一抛 ``InvalidArithmetic``：
校验门把它翻成带上下文的 ``QuestionInvalid``，降级路径则视作候选不可用而跳过。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

FULL_WIDTH = str.maketrans(
    {
        "＋": "+",
        "－": "-",
        "−": "-",
        "＝": "=",
        "？": "?",
        "，": ",",
        "　": " ",
        "*": "×",
        "/": "÷",
        "／": "÷",
    }
)
TOKEN = re.compile(r"\d+|[+\-×÷?]")


class InvalidArithmetic(ValueError):
    """一次整数四则运算不成立：除零、除不尽或出现负数。"""


@dataclass(frozen=True)
class OperationStep:
    """按运算优先级算出的一个中间步骤。"""

    left: int
    operator: str
    right: int
    result: int


def apply_operator(operator: str, left: int, right: int) -> int:
    """执行一次二元四则运算；不成立抛 ``InvalidArithmetic``。"""
    if operator == "+":
        value = left + right
    elif operator == "-":
        value = left - right
    elif operator == "×":
        value = left * right
    else:
        if right == 0:
            raise InvalidArithmetic("除数不能为 0")
        if left % right != 0:
            raise InvalidArithmetic("除法不能整除")
        value = left // right
    if value < 0:
        raise InvalidArithmetic("中间结果为负")
    return value


def solve_unknown_operand(operator: str, known: int, unknown_on_left: bool, total: int) -> int:
    """由已知一边与结果反推未知数；除零、除不尽或负数抛 ``InvalidArithmetic``。"""
    if operator == "+":
        value = total - known
    elif operator == "-":
        value = total + known if unknown_on_left else known - total
    elif operator == "×":
        if known == 0 or total % known != 0:
            raise InvalidArithmetic("乘法反推不能整除")
        value = total // known
    else:
        if known == 0:
            raise InvalidArithmetic("除数不能为 0")
        if unknown_on_left:
            value = total * known
        else:
            if total == 0 or known % total != 0:
                raise InvalidArithmetic("除法反推不能整除")
            value = known // total
    if value < 0:
        raise InvalidArithmetic("未知数为负")
    return value


def evaluate_precedence(
    operands: Sequence[int],
    operators: Sequence[str],
    apply: Callable[[str, int, int], int | None],
) -> tuple[int | None, list[OperationStep]]:
    """按「先乘除后加减、同级左结合」求值并记录每一步。

    ``apply`` 返回 ``None`` 表示这一步不成立（降级路径用它跳过非法候选）；
    校验门传入会抛 ``QuestionInvalid`` 的版本以保留具体错误。任何一步返回
    ``None`` 时整体返回 ``(None, [])``。
    """
    terms: list[int] = []
    additive_ops: list[str] = []
    steps: list[OperationStep] = []
    current = operands[0]
    for operator, operand in zip(operators, operands[1:], strict=True):
        if operator in {"×", "÷"}:
            result = apply(operator, current, operand)
            if result is None:
                return None, []
            steps.append(OperationStep(current, operator, operand, result))
            current = result
        else:
            terms.append(current)
            additive_ops.append(operator)
            current = operand
    terms.append(current)

    value = terms[0]
    for operator, operand in zip(additive_ops, terms[1:], strict=True):
        result = apply(operator, value, operand)
        if result is None:
            return None, []
        steps.append(OperationStep(value, operator, operand, result))
        value = result
    return value, steps
