"""测试自带的独立算术：只从题面推答案与数值，不复用后端校验门或降级实现。

降级题的答案必须由测试自己算出来再提交，否则「答对」只是后端自证。这里
用与生产代码无关的一小段解析/求值，同时暴露题面里的操作数与结果，供纯函数
测试核对难度档。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FULL_WIDTH = str.maketrans(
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
_NUMBER = re.compile(r"\d+")
_EXPR_TOKEN = re.compile(r"\d+|[+\-×÷?]")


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
    known, answer = _solve_unknown(left, total)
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
    assert all(token.isdigit() for token in tokens[::2]), f"表达式无法解析: {expression!r}"
    operands = tuple(int(token) for token in tokens[::2])
    terms: list[int] = []
    additive_ops: list[str] = []
    results: list[int] = []
    current = operands[0]
    for operator, operand in zip(tokens[1::2], operands[1:], strict=True):
        if operator in {"×", "÷"}:
            current = _apply(operator, current, operand)
            results.append(current)
        else:
            terms.append(current)
            additive_ops.append(operator)
            current = operand
    terms.append(current)
    value = terms[0]
    for operator, operand in zip(additive_ops, terms[1:], strict=True):
        value = _apply(operator, value, operand)
        results.append(value)
    return operands, tuple(results)


def _apply(operator: str, left: int, right: int) -> int:
    if operator == "+":
        return left + right
    if operator == "-":
        return left - right
    if operator == "×":
        return left * right
    assert right != 0 and left % right == 0, f"除法不合法: {left} ÷ {right}"
    return left // right


def _solve_unknown(expression: str, total: int) -> tuple[int, int]:
    tokens = _tokens(expression)
    assert len(tokens) == 3 and tokens[1] in {"+", "-", "×", "÷"}, (
        f"未知数题结构无法识别: {expression!r}"
    )
    left, operator, right = tokens
    if left == "?":
        assert right.isdigit()
        known = int(right)
        if operator == "+":
            answer = total - known
        elif operator == "-":
            answer = total + known
        elif operator == "×":
            assert known != 0 and total % known == 0
            answer = total // known
        else:
            answer = total * known
    else:
        assert right == "?" and left.isdigit()
        known = int(left)
        if operator == "+":
            answer = total - known
        elif operator == "-":
            answer = known - total
        elif operator == "×":
            assert known != 0 and total % known == 0
            answer = total // known
        else:
            assert total != 0 and known % total == 0
            answer = known // total
    return known, answer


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
