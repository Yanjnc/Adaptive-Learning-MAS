"""出题校验门：解析题面、重算答案、核对数值范围与难度档（纯函数，无 I/O）。

LLM 生成的题面不可信，必须先过这道门才进入练习流：声明的答案要与题面重算
结果一致，每个操作数与中间/最终结果都要落在该难度档的数值范围内，运算项数
也要与该档允许的一致。任何一项不满足都抛 ``QuestionInvalid``，由出题循环重试。

支持三种题型（覆盖现有知识点）：
A 求值 ``3 + 4 = ?``、``7 + 6 - 5 = ?``（先乘除后加减、同级左结合）；
B 求未知数 ``6 + ? = 10``、``? + 8 = 13``、``6 × ? = 42``；
C 四则关系 ``4 + 5 = 9，9 - 4 = ?``。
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
_EXPR_TOKEN = re.compile(r"\d+|[?+\-×÷]")
# 解题步骤里的等式候选：数字/运算符/问号组成的连写，允许链式等号
# （``? = 10 - 6 = 4``）。逗号、换行是步骤之间的分隔，不并进同一条候选，
# 否则两条相邻等式会被拼成一个解析不了的式子。
_SOLUTION_EQUATION = re.compile(r"[0-9?][0-9?+\-×÷\t ]*(?:=[0-9?+\-×÷\t ]*)+")
_SOLUTION_NUMBERS = re.compile(r"\d+")
# 显式结论（「答案是 7」「得数是 9」「最后等于 4」）：与算式一样要跟判分答案对得上。
_SOLUTION_CONCLUSION = re.compile(r"(?:答案|结果|得数|等于)(?:是|为)?\s*[:：]?\s*(\d+)")


def validate_question(stem: str, answer: object, band: DifficultyBand) -> None:
    """校验一道生成的题；不合法即抛 ``QuestionInvalid``，合法则静默返回。"""
    if not isinstance(answer, int) or isinstance(answer, bool):
        raise QuestionInvalid(f"答案必须是整数: {answer!r}")

    expected = _recompute(stem, band)
    if answer != expected:
        raise QuestionInvalid(f"答案与算式不符: 声明 {answer}，应为 {expected}")


def validate_solution(stem: str, answer: int, solution: str) -> None:
    """校验解题步骤与答案自洽：每步成立、链式等号两侧相等、终值等于答案。

    步骤是 LLM 输出的一部分，和题面一样不可信：它可能把答案算对却写错中间步骤，
    也可能抄一套别的题的解法。这里重算步骤里出现的每个等式，任何一条算不通、
    形状不支持、或最后停在别的数上，都判 ``QuestionInvalid``，交由出题循环重试。

    口径（与出题提示「每一步写成等式、最后一步给出答案」配套）：

    - 链式等号（``? = 10 - 6 = 4``）按相邻两侧两两相等核对，不再因为多个 ``=``
      整条跳过；
    - 含 ``?`` 的一侧只允许可反推的形状：``?`` 独占一侧，或「已知 + ?」「? + 已知」
      另一侧是整数；形状不支持就直接拒绝（fail closed），不再静默放过；
      推出的值必须等于 ``answer``，与判分矛盾的推导一律判不成立；
    - 不含 ``?`` 的一侧必须算术成立（左结合求值，中间值不许为负）；
    - 步骤的**终值**——最后一条等式算出的数，或最后推出来的 ``?``——必须等于
      ``answer``；答案只在中间结果里出现过不算通过（``7 + 1 = 8，6 - 5 = 1``
      停在 1，不是说 8）；
    - 显式结论（「答案 / 结果 / 得数 / 等于 7」）的值同样必须等于 ``answer``；
    - 只是复述题面不算推导：归一化后步骤里唯一的等式与题面的待求等式相同时拒绝；
    - 接地判据比「题目里每个数都要出现」更弱但有依据：第一条等式的操作数里至少
      有一个是题面给出的已知数。凑十式（``7 + 5 = ?`` 写成 ``7 + 3 = 10，10 + 2 = 12``）
      因此可行，抄一套数值完全不沾边的解法则难以蒙混。

    比题面校验更宽的地方是有意为之：步骤里的中间结果不套难度档的数值范围——
    教学讲解常会先凑十、再拆开，中间值越过 band 不代表解法错；这里只守算术与
    结论，档位约束仍由 ``validate_question`` 扣在题面上。
    """
    if not isinstance(answer, int) or isinstance(answer, bool):
        raise QuestionInvalid(f"答案必须是整数: {answer!r}")

    text = solution.translate(_FULL_WIDTH).strip()
    if not text:
        raise QuestionInvalid("解题步骤为空")

    # 从中文讲解里捞出算式；每一条捞出来的候选都必须解析得了——解析不了说明
    # 步骤写坏了，宁可拒绝让出题重试，也不静默跳过一条可能自相矛盾的式子。
    equations: list[tuple[str, tuple[_Expression, ...]]] = [
        (raw, _parse_chain(raw))
        for match in _SOLUTION_EQUATION.finditer(text)
        if (raw := match.group(0).strip())
    ]
    if not equations:
        raise QuestionInvalid("解题步骤没有可核对的算式")

    # 复述题面不算推导：步骤里只有一条等式、且与题面的待求等式一模一样时拒绝。
    target = _stem_target(stem)
    if len(equations) == 1 and target is not None and _compact(equations[0][0]) == target:
        raise QuestionInvalid("解题步骤只是复述题面: 没有推导过程")

    values = [_chain_value(sides, answer) for _, sides in equations]
    if not _grounded_in_stem(stem, equations[0][1]):
        raise QuestionInvalid("解题步骤与题目不一致: 第一步没有用到题目里的数")

    terminal = values[-1]
    if terminal != answer:
        raise QuestionInvalid(f"解题步骤的结论与答案矛盾: 步骤算到最后是 {terminal}，应为 {answer}")

    for conclusion in _SOLUTION_CONCLUSION.finditer(text):
        if int(conclusion.group(1)) != answer:
            raise QuestionInvalid(
                f"解题步骤的结论与答案矛盾: 声明 {conclusion.group(1)}，应为 {answer}"
            )


def solve_stem(stem: str) -> int:
    """按题面重算待求答案（不套难度档范围）；解析失败抛 ``QuestionInvalid``。

    供模拟学生等只需要「这道题正确答案」的离线评估路径使用；难度档约束仍由
    ``validate_question`` 在出题校验门里执行。
    """
    return _recompute(stem, None)


def _recompute(stem: str, band: DifficultyBand | None) -> int:
    """按题面重算待求答案；解析失败、算式不成立、越界、档位不符都抛异常。"""
    equations = [_parse_equation(part) for part in _split_parts(stem)]

    if len(equations) == 1:
        equation = equations[0]
        if equation.target:
            if _has_unknown(equation.expression):
                raise QuestionInvalid("题面无法解析: 待求表达式不能含未知数")
            return evaluate(equation.expression, band)
        if not _has_unknown(equation.expression):
            raise QuestionInvalid("题面无法解析: 缺少待求的 ?")
        assert equation.stated is not None
        return solve_unknown(equation.expression, equation.stated, band)

    if len(equations) != 2:
        raise QuestionInvalid("题面无法解析: 只支持一个或两个等式")

    given, target = equations
    if given.target or _has_unknown(given.expression):
        raise QuestionInvalid("题面无法解析: 前式必须是已知等式")
    assert given.stated is not None
    given_value = evaluate(given.expression, band)
    if given_value != given.stated:
        raise QuestionInvalid(f"算式不成立: {given_value} 不等于 {given.stated}")

    if not target.target:
        raise QuestionInvalid("题面无法解析: 后式必须以 ? 结尾")
    if _has_unknown(target.expression):
        raise QuestionInvalid("题面无法解析: 后式不能含未知数")
    return evaluate(target.expression, band)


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
            if token not in {"+", "-", "×", "÷"}:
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


def evaluate(expression: _Expression, band: DifficultyBand | None = None) -> int:
    """按四则运算优先级求值；给了 band 就顺带核对项数、操作数与结果范围。

    ``×`` / ``÷`` 先算，``+`` / ``-`` 后算，同级从左到右；中间结果不允许为负，
    除法必须整除且除数不为零。讲解步骤求值时**不**传 band：先凑十再拆开时中间值
    会越过档位上限，不代表解法错（见 ``validate_solution``）；档位约束仍由
    ``validate_question`` 扣在题面上，所以这里把 band 做成可选参数。
    """
    if band is not None:
        _check_terms(expression, band)
        _check_operands(expression, band)

    first = expression.operands[0]
    assert first is not None
    terms: list[int] = []
    additive_ops: list[str] = []
    current = first
    for operator, operand in zip(expression.operators, expression.operands[1:], strict=True):
        assert operand is not None
        if operator in {"×", "÷"}:
            current = _apply(operator, current, operand, band)
        else:
            terms.append(current)
            additive_ops.append(operator)
            current = operand
    terms.append(current)

    value = terms[0]
    for operator, operand in zip(additive_ops, terms[1:], strict=True):
        value = _apply(operator, value, operand, band)
    return value


def _apply(operator: str, left: int, right: int, band: DifficultyBand | None) -> int:
    """执行一次二元运算；负数、除零、除不尽与超上限都判不成立。"""
    if operator == "+":
        value = left + right
    elif operator == "-":
        value = left - right
    elif operator == "×":
        value = left * right
    else:
        if right == 0:
            raise QuestionInvalid("算式不成立: 除数不能为 0")
        if left % right != 0:
            raise QuestionInvalid("算式不成立: 除法不能整除")
        value = left // right
    if value < 0:
        raise QuestionInvalid("算式不成立: 中间结果为负")
    if band is not None and value > band.max_result:
        raise QuestionInvalid(f"数值越界: 结果 {value} 超过难度档上限 {band.max_result}")
    return value


def solve_unknown(expression: _Expression, stated: int, band: DifficultyBand | None = None) -> int:
    """从「已知数 op 未知数 = 右边整数」反推未知数；形状不支持即拒绝。

    band 给了就按题面口径核对项数、操作数与结果/未知数的上限；讲解侧不传 band，
    只守形状与算术。两条路径共用这一份反推，避免题面校验与讲解校验各写一遍。
    """
    if band is not None:
        _check_terms(expression, band)
        _check_operands(expression, band)

    unknown_count = sum(1 for operand in expression.operands if operand is None)
    if len(expression.operands) != 2 or len(expression.operators) != 1 or unknown_count != 1:
        raise QuestionInvalid("不支持的未知数位置")

    operator = expression.operators[0]
    unknown_on_left = expression.operands[0] is None
    known = next(operand for operand in expression.operands if operand is not None)
    assert known is not None
    answer = _inverse(operator, known, unknown_on_left, stated)
    if answer < 0:
        raise QuestionInvalid("算式不成立: 未知数为负")
    if band is not None:
        if stated > band.max_result:
            raise QuestionInvalid(f"数值越界: 结果 {stated} 超过难度档上限 {band.max_result}")
        if answer > band.max_operand:
            raise QuestionInvalid(f"数值越界: 未知数 {answer} 超过难度档上限 {band.max_operand}")
    return answer


def _inverse(operator: str, known: int, unknown_on_left: bool, stated: int) -> int:
    """已知一边与结果，反推未知数；除法必须整除。"""
    if operator == "+":
        return stated - known
    if operator == "-":
        return stated + known if unknown_on_left else known - stated
    if operator == "×":
        if known == 0 or stated % known != 0:
            raise QuestionInvalid("算式不成立: 乘法反推不能整除")
        return stated // known
    if known == 0:
        raise QuestionInvalid("算式不成立: 除数不能为 0")
    if unknown_on_left:
        return stated * known
    if stated == 0 or known % stated != 0:
        raise QuestionInvalid("算式不成立: 除法反推不能整除")
    return known // stated


def _parse_chain(text: str) -> tuple[_Expression, ...]:
    """把一条链式等式按 ``=`` 拆成若干侧，每侧交给同一套表达式解析。"""
    sides = text.split("=")
    if len(sides) < 2:
        raise QuestionInvalid(f"解题步骤里的等式无法解析: {text!r}")
    return tuple(_parse_expression(side) for side in sides)


def _compact(text: str) -> str:
    """去掉所有空白，供「步骤是否只是复述题面」的归一化比较。"""
    return "".join(text.split())


def _stem_target(stem: str) -> str | None:
    """题面里待求等式的紧凑写法；题面里没有 ``?`` 时返回 None（不构成复述判定）。"""
    normalized = stem.translate(_FULL_WIDTH)
    for part in normalized.split(","):
        if "?" in part:
            return _compact(part)
    return None


def _grounded_in_stem(stem: str, sides: tuple[_Expression, ...]) -> bool:
    """第一条等式的操作数里至少有一个是题面给出的已知数。"""
    stem_numbers = {int(number) for number in _SOLUTION_NUMBERS.findall(stem)}
    operands = {operand for side in sides for operand in side.operands if operand is not None}
    return bool(operands & stem_numbers)


def _chain_value(sides: tuple[_Expression, ...], answer: int) -> int:
    """核对一条链式等式「a = b = c」：相邻两侧两两相等，返回这条链公布的值。

    - 不含 ``?`` 的一侧必须算术成立（左结合求值，中间值不许为负）；
    - 至多一侧含 ``?``，且必须是可反推形状：``?`` 独占一侧，或「已知 + ?」
      「? + 已知」而其余各侧算得出整数；形状不支持直接拒绝（fail closed），
      不再像旧实现那样悄悄跳过一整条等式；
    - 推出的 ``?`` 必须等于 ``answer``——「? + 6 = 11 推出 5」与判分矛盾，
      正是工单禁止的「与判分矛盾的过程」；
    - 返回值是这条链公布的那个数：含 ``?`` 时是推出来的未知数，否则是各侧算出
      的同一个值。步骤的终值取最后一条链的这个数（见 ``validate_solution``）。
    """
    known: list[int] = []
    unknown_side: _Expression | None = None
    for side in sides:
        if _has_unknown(side):
            if unknown_side is not None:
                raise QuestionInvalid("解题步骤的等式里出现了多个未知数")
            unknown_side = side
        else:
            known.append(evaluate(side))

    if not known:
        raise QuestionInvalid("解题步骤的等式里没有已知数")
    value = known[0]
    if any(other != value for other in known):
        raise QuestionInvalid("解题步骤的链式等号不成立: 两侧算出的值不一致")
    if unknown_side is None:
        return value

    # ``?`` 独占一侧时未知数就是其余各侧的值；否则只接受两项加法里的一个未知数。
    if len(unknown_side.operands) == 1 and not unknown_side.operators:
        derived = value
    else:
        derived = solve_unknown(unknown_side, value)
    if derived != answer:
        raise QuestionInvalid(f"解题步骤的结论与答案矛盾: 推导得 {derived}，应为 {answer}")
    return derived
