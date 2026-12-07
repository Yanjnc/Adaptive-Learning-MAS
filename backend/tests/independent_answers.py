"""测试自带的独立算术：只从题面推答案与数值，不复用后端校验门或降级实现。

降级题的答案必须由测试自己算出来再提交，否则「答对」只是后端自证。这里
用与生产代码无关的一小段解析/求值，同时暴露题面里的操作数与结果，供纯函数
测试核对难度档。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FULL_WIDTH = str.maketrans(
    {"＋": "+", "－": "-", "−": "-", "＝": "=", "？": "?", "，": ",", "　": " "}
)
_NUMBER = re.compile(r"\d+")
_EXPR_TOKEN = re.compile(r"\d+|[+\-]")


@dataclass(frozen=True)
class Arithmetic:
    """题面里的操作数、每一步结果与最终答案。"""

    operands: tuple[int, ...]
    results: tuple[int, ...]
    answer: int


def solve_stem(stem: str) -> int:
    """独立算出题面的答案。"""
    return inspect_stem(stem).answer


def inspect_stem(stem: str) -> Arithmetic:
    """解析题面，返回操作数、结果与答案；结构不认识时直接失败。"""
    parts = [part.strip() for part in _normalise(stem).split(",")]
    if len(parts) == 1:
        return _inspect_single(parts[0])
    if len(parts) == 2:
        return _inspect_relation(parts[0], parts[1])
    raise AssertionError(f"题面结构无法识别: {stem!r}")


def _inspect_single(part: str) -> Arithmetic:
    left, right = _split_equation(part)
    if right == "?":
        operands, results = _evaluate(left)
        return Arithmetic(operands=operands, results=results, answer=results[-1])

    total = int(right)
    known = _only_number(left)
    answer = total - known
    return Arithmetic(operands=(known, answer), results=(total,), answer=answer)


def _inspect_relation(given: str, target: str) -> Arithmetic:
    given_left, given_right = _split_equation(given)
    target_left, target_right = _split_equation(target)
    assert target_right == "?"

    given_operands, given_results = _evaluate(given_left)
    assert given_results[-1] == int(given_right)
    target_operands, target_results = _evaluate(target_left)
    return Arithmetic(
        operands=(*given_operands, *target_operands),
        results=(*given_results, *target_results),
        answer=target_results[-1],
    )


def _evaluate(expression: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
    tokens = _tokens(expression)
    value = int(tokens[0])
    operands = [value]
    results: list[int] = []
    index = 1
    while index < len(tokens):
        operator = tokens[index]
        operand = int(tokens[index + 1])
        operands.append(operand)
        value = value + operand if operator == "+" else value - operand
        results.append(value)
        index += 2
    return tuple(operands), tuple(results)


def _tokens(expression: str) -> list[str]:
    compact = "".join(expression.split())
    tokens = _EXPR_TOKEN.findall(compact)
    assert "".join(tokens) == compact, f"表达式无法解析: {expression!r}"
    return tokens


def _only_number(expression: str) -> int:
    numbers = _NUMBER.findall(expression)
    assert len(numbers) == 1, f"表达式里应只有一个已知数: {expression!r}"
    return int(numbers[0])


def _split_equation(part: str) -> tuple[str, str]:
    left, right = part.split("=")
    return left.strip(), right.strip()


def _normalise(stem: str) -> str:
    return stem.translate(_FULL_WIDTH)
