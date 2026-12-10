"""出题校验门：解析题面、重算答案、核对数值范围与难度档（纯函数，无 I/O）。

LLM 生成的题面不可信，必须先过这道门才进入练习流：声明的答案要与题面重算
结果一致，每个操作数与中间/最终结果都要落在该难度档的数值范围内，运算项数
也要与该档允许的一致。任何一项不满足都抛 ``QuestionInvalid``，由出题循环重试。

支持三种题型（覆盖现有知识点）：
A 求值 ``3 + 4 = ?``、``7 + 6 - 5 = ?``（左结合）；
B 求未知加数 ``6 + ? = 10``、``? + 8 = 13``；
C 加减法关系 ``4 + 5 = 9，9 - 4 = ?``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, Field, field_validator


class QuestionInvalid(ValueError):
    """题目不合法：解析失败、算式不成立、数值越界或档位不符。"""


class DifficultyBand(BaseModel):
    """一个难度档允许的题面形状：运算项数、操作数上限与结果上限。

    由内容配置按知识点、按档位给出；校验门只按被请求的那一档取 band，
    因此「档位相符」就是「题面落在这份 band 里」。

    同一知识点的三档可以取相同数值：像「20以内进位加法」的每一档都必须进位，
    数值范围本来就被知识点语义钉死，硬拆成区间只会误杀合法题。档位差异那时
    由出题 prompt 的语义引导承担，band 只负责算术与范围这道硬门槛。
    """

    terms: list[int] = Field(min_length=1, description="该档允许的运算项数（如 [2] 或 [3]）")
    max_operand: int = Field(ge=1, description="每个操作数的上限")
    max_result: int = Field(ge=0, description="每个中间结果与最终结果的上限")

    @field_validator("terms")
    @classmethod
    def _terms_are_binary_or_more(cls, terms: list[int]) -> list[int]:
        """一次运算至少两项；配成 1 项或更少说明内容配置写错了。"""
        if any(term < 2 for term in terms):
            raise ValueError("运算项数至少为 2")
        return terms


@dataclass(frozen=True)
class _Expression:
    """算术表达式：操作数（None 表示未知数）与相邻操作数之间的运算符。"""

    operands: tuple[int | None, ...]
    operators: tuple[str, ...]


@dataclass(frozen=True)
class _Equation:
    """等式：左边是表达式，右边是待求的 ``?`` 或一个已知整数。"""

    expression: _Expression
    target: bool
    stated: int | None


_FULL_WIDTH = str.maketrans(
    {"＋": "+", "－": "-", "−": "-", "＝": "=", "？": "?", "，": ",", "　": " "}
)
_EXPR_TOKEN = re.compile(r"\d+|[?+\-]")
# 解题步骤里的等式候选：左右两边都是数字/运算符/问号组成的连写。用它从一段
# 中文讲解里捞出所有算式，再交给与题面校验同一套 ``_parse_equation`` 解析。
_SOLUTION_EQUATION = re.compile(r"[0-9?][0-9?+\-\s]*=\s*[0-9?][0-9?+\- ]*")
_SOLUTION_NUMBERS = re.compile(r"\d+")
# 显式结论（「答案是 7」「结果为 12」）：与算式一样要跟判分答案对得上。
_SOLUTION_CONCLUSION = re.compile(r"(?:答案|结果)(?:是|为)?\s*[:：]?\s*(\d+)")


def validate_question(stem: str, answer: object, band: DifficultyBand) -> None:
    """校验一道生成的题；不合法即抛 ``QuestionInvalid``，合法则静默返回。"""
    if not isinstance(answer, int) or isinstance(answer, bool):
        raise QuestionInvalid(f"答案必须是整数: {answer!r}")

    expected = _recompute(stem, band)
    if answer != expected:
        raise QuestionInvalid(f"答案与算式不符: 声明 {answer}，应为 {expected}")


def validate_solution(stem: str, answer: int, solution: str) -> None:
    """校验解题步骤与答案自洽：每步算式成立、结论等于答案、且确实讲的是这道题。

    步骤是 LLM 输出的一部分，和题面一样不可信：它可能把答案算对却写错中间步骤，
    也可能抄一套别的题的解法。这里重算步骤里出现的每个等式，任何一条算不通、
    或显式结论与 ``answer`` 矛盾，都判 ``QuestionInvalid``，交由出题循环重试。

    比题面校验更宽的地方是有意为之：步骤里的中间结果不套难度档的数值范围——
    教学讲解常会先凑十、再拆开，中间值越过 band 不代表解法错；这里只守算术与
    结论，档位约束仍由 ``validate_question`` 扣在题面上。
    """
    if not isinstance(answer, int) or isinstance(answer, bool):
        raise QuestionInvalid(f"答案必须是整数: {answer!r}")

    text = solution.translate(_FULL_WIDTH).strip()
    if not text:
        raise QuestionInvalid("解题步骤为空")

    # 步骤必须真的在讲这道题：题目里的每个已知数都要在步骤里出现，否则一套
    # 答案碰巧相等的别的题的解法也能蒙混过关。
    stem_numbers = {int(number) for number in _SOLUTION_NUMBERS.findall(stem)}
    solution_numbers = {int(number) for number in _SOLUTION_NUMBERS.findall(text)}
    missing = stem_numbers - solution_numbers
    if missing:
        raise QuestionInvalid(f"解题步骤与题目不一致: 缺少题目中的数 {sorted(missing)}")

    results: list[int] = []
    for match in _SOLUTION_EQUATION.finditer(text):
        try:
            equation = _parse_equation(match.group(0).strip())
        except QuestionInvalid:
            # 正则从整段中文里捞出来的候选不一定都是合法等式；捞错就跳过，
            # 真正该拒绝的是「解析成功但算不通」的那些。
            continue
        if equation.target:
            continue
        assert equation.stated is not None
        if _has_unknown(equation.expression):
            derived = _derive_unknown(equation.expression, equation.stated)
            if derived is not None:
                results.append(derived)
            continue
        computed = _evaluate_arithmetic(equation.expression)
        if computed != equation.stated:
            raise QuestionInvalid(f"解题步骤里的算式不成立: {computed} 不等于 {equation.stated}")
        results.append(equation.stated)

    for conclusion in _SOLUTION_CONCLUSION.finditer(text):
        if int(conclusion.group(1)) != answer:
            raise QuestionInvalid(
                f"解题步骤的结论与答案矛盾: 声明 {conclusion.group(1)}，应为 {answer}"
            )

    if not results:
        raise QuestionInvalid("解题步骤没有可核对的算式")
    if answer not in results:
        raise QuestionInvalid(f"解题步骤的结论与答案矛盾: 步骤未算出 {answer}")


def _recompute(stem: str, band: DifficultyBand) -> int:
    """按题面重算待求答案；解析失败、算式不成立、越界、档位不符都抛异常。"""
    equations = [_parse_equation(part) for part in _split_parts(stem)]

    if len(equations) == 1:
        equation = equations[0]
        if equation.target:
            if _has_unknown(equation.expression):
                raise QuestionInvalid("题面无法解析: 待求表达式不能含未知数")
            return _evaluate(equation.expression, band)
        if not _has_unknown(equation.expression):
            raise QuestionInvalid("题面无法解析: 缺少待求的 ?")
        assert equation.stated is not None
        return _solve(equation.expression, equation.stated, band)

    if len(equations) != 2:
        raise QuestionInvalid("题面无法解析: 只支持一个或两个等式")

    given, target = equations
    if given.target or _has_unknown(given.expression):
        raise QuestionInvalid("题面无法解析: 前式必须是已知等式")
    assert given.stated is not None
    given_value = _evaluate(given.expression, band)
    if given_value != given.stated:
        raise QuestionInvalid(f"算式不成立: {given_value} 不等于 {given.stated}")

    if not target.target:
        raise QuestionInvalid("题面无法解析: 后式必须以 ? 结尾")
    if _has_unknown(target.expression):
        raise QuestionInvalid("题面无法解析: 后式不能含未知数")
    return _evaluate(target.expression, band)


def _split_parts(stem: str) -> list[str]:
    """按逗号拆成等式；全角标点先归一化，避免模型混用半角/全角。"""
    normalized = stem.translate(_FULL_WIDTH).strip()
    parts = [part.strip() for part in normalized.split(",")]
    if any(not part for part in parts):
        raise QuestionInvalid(f"题面无法解析: {stem!r}")
    return parts


def _parse_equation(text: str) -> _Equation:
    """把一个等式拆成左右两边；右边只接受 ``?`` 或整数。"""
    if text.count("=") != 1:
        raise QuestionInvalid(f"题面无法解析: {text!r}")
    left, right = text.split("=")
    expression = _parse_expression(left)
    right = right.strip()
    if right == "?":
        return _Equation(expression=expression, target=True, stated=None)
    if right.isdigit():
        return _Equation(expression=expression, target=False, stated=int(right))
    raise QuestionInvalid(f"题面无法解析: {text!r}")


def _parse_expression(text: str) -> _Expression:
    """解析「操作数 (运算符 操作数)*」；拒绝字母、负数、连续运算符等。"""
    compact = "".join(text.split())
    tokens = _EXPR_TOKEN.findall(compact)
    if not tokens or "".join(tokens) != compact or len(tokens) % 2 == 0:
        raise QuestionInvalid(f"题面无法解析: {text!r}")

    operands: list[int | None] = []
    operators: list[str] = []
    for index, token in enumerate(tokens):
        if index % 2 == 0:
            if token == "?":
                operands.append(None)
            elif token.isdigit():
                operands.append(int(token))
            else:
                raise QuestionInvalid(f"题面无法解析: {text!r}")
        else:
            if token not in {"+", "-"}:
                raise QuestionInvalid(f"题面无法解析: {text!r}")
            operators.append(token)
    return _Expression(operands=tuple(operands), operators=tuple(operators))


def _has_unknown(expression: _Expression) -> bool:
    return any(operand is None for operand in expression.operands)


def _check_terms(expression: _Expression, band: DifficultyBand) -> None:
    """运算项数必须落在该档允许的集合里，否则就是档位不符。"""
    count = len(expression.operands)
    if count not in band.terms:
        raise QuestionInvalid(f"档位不符: 运算项数 {count} 不在允许的 {band.terms}")


def _check_operands(expression: _Expression, band: DifficultyBand) -> None:
    """每个已知操作数都不能超过该档的操作数上限。"""
    for operand in expression.operands:
        if operand is not None and operand > band.max_operand:
            raise QuestionInvalid(f"数值越界: 操作数 {operand} 超过难度档上限 {band.max_operand}")


def _evaluate(expression: _Expression, band: DifficultyBand) -> int:
    """左结合求值，并检查项数、操作数与每个中间/最终结果的范围。"""
    _check_terms(expression, band)
    _check_operands(expression, band)

    first = expression.operands[0]
    assert first is not None
    value = first
    for operator, operand in zip(expression.operators, expression.operands[1:], strict=True):
        assert operand is not None
        value = value + operand if operator == "+" else value - operand
        if value < 0:
            raise QuestionInvalid("算式不成立: 中间结果为负")
        if value > band.max_result:
            raise QuestionInvalid(f"数值越界: 结果 {value} 超过难度档上限 {band.max_result}")
    return value


def _evaluate_arithmetic(expression: _Expression) -> int:
    """只按算术重算左结合表达式，不套难度档：讲解步骤的中间值允许越过 band。"""
    first = expression.operands[0]
    assert first is not None
    value = first
    for operator, operand in zip(expression.operators, expression.operands[1:], strict=True):
        assert operand is not None
        value = value + operand if operator == "+" else value - operand
        if value < 0:
            raise QuestionInvalid("解题步骤里的算式不成立: 中间结果为负")
    return value


def _derive_unknown(expression: _Expression, stated: int) -> int | None:
    """从「已知数 + 未知数 = 右边整数」反推未知数；不是这种形状返回 None。"""
    if len(expression.operands) != 2 or expression.operators != ("+",):
        return None
    if sum(1 for operand in expression.operands if operand is None) != 1:
        return None
    known = next(operand for operand in expression.operands if operand is not None)
    assert known is not None
    value = stated - known
    if value < 0:
        raise QuestionInvalid("解题步骤里的算式不成立: 未知数为负")
    return value


def _solve(expression: _Expression, stated: int, band: DifficultyBand) -> int:
    """解两项加法里的未知加数：已知数 + 未知数 = 右边整数。"""
    _check_terms(expression, band)
    _check_operands(expression, band)

    unknown_count = sum(1 for operand in expression.operands if operand is None)
    if len(expression.operands) != 2 or expression.operators != ("+",) or unknown_count != 1:
        raise QuestionInvalid("题面无法解析: 不支持的未知数位置")

    known = next(operand for operand in expression.operands if operand is not None)
    assert known is not None
    answer = stated - known
    if answer < 0:
        raise QuestionInvalid("算式不成立: 未知加数为负")
    if stated > band.max_result:
        raise QuestionInvalid(f"数值越界: 结果 {stated} 超过难度档上限 {band.max_result}")
    if answer > band.max_operand:
        raise QuestionInvalid(f"数值越界: 未知加数 {answer} 超过难度档上限 {band.max_operand}")
    return answer
