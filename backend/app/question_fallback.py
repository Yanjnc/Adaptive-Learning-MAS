"""出题降级：provider 报错或 LLM 坏输出耗尽重试时，基于例题做程序化变形。

纯函数、无 I/O：不调 provider、不落库。产物同样要过校验门——这里自己解析
例题、自己算答案，**不复用**校验门的私有实现，校验门才是独立的第二道检查。
变形是确定性的：先把合格候选收进池、按数值排序，再按难度档与出题位取一道，
同样输入永远得到同一道题；同一档内换出题位就能换题。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal

from app.graph import KnowledgePointNode
from app.models import Difficulty
from app.question_generation import QuestionDraft, QuestionGenerationError
from app.question_validation import QuestionInvalid, validate_question, validate_solution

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
_TOKEN = re.compile(r"\d+|[+\-×÷?]")
_DELTAS = (1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8, 9, -9, 10, -10)
# 校验门允许 0，但 0 操作数会让练习题退化成「2 + 0」「2 - 2」；生成侧要求
# 每个操作数至少为 1。这是收紧候选，不是放宽校验门。
_MIN_OPERAND = 1

_RefKind = Literal["result", "x", "y", "literal"]

_TIER_RANK = {Difficulty.LOW: 0, Difficulty.MEDIUM: 1, Difficulty.HIGH: 2}


@dataclass(frozen=True)
class _Candidate:
    """一个通过校验门的降级候选。

    ``feature`` 是进位/退位特征（``None`` 表示题型判不出、不做约束）；
    ``signature`` 是每个已知操作数是否 ≥ 10 的元组，用来保持数量级；
    ``magnitude`` 用于同档内按数值大小排序。
    """

    stem: str
    answer: int
    solution: str
    feature: str | None
    signature: tuple[bool, ...]
    magnitude: int


@dataclass(frozen=True)
class _Chain:
    """A 型：左结合求值式，如 ``7 + 6 - 5 = ?``。"""

    operands: tuple[int, ...]
    operators: tuple[str, ...]


@dataclass(frozen=True)
class _Unknown:
    """B 型：求未知数，如 ``6 + ? = 10``、``? ÷ 7 = 4``。"""

    known: int
    unknown_on_left: bool
    total: int
    operator: str


@dataclass(frozen=True)
class _Ref:
    """C 型后式里的一个操作数：引用前式结果、两个加数之一，或一个字面量。"""

    kind: _RefKind
    value: int = 0


@dataclass(frozen=True)
class _Relation:
    """C 型：两等式关系，如 ``4 + 5 = 9，9 - 4 = ?``。"""

    x: int
    y: int
    operator: str
    target_operator: str
    target_left: _Ref
    target_right: _Ref


_Template = _Chain | _Unknown | _Relation


def fallback_draft(point: KnowledgePointNode, difficulty: Difficulty, slot: int) -> QuestionDraft:
    """把例题变形成一道不同的、落在目标难度档且过校验门的题。

    ``slot`` 是档内出题位：同一档连答时用它换题，避免降级期间反复出同一道。
    先收集全部合格候选（异于例题且过校验门），再按「特征 + 数量级 + 答案≥1」
    逐级放宽地筛池——内容窄时宁可放宽筛选，也不让学习者没题可答。之后按操作数
    之和升序排：band 只表达数值范围，同一 band 内低档取更小的数、高档取更大的
    数，这是降级路径上唯一诚实的档位梯度。最后用 ``tier_offset + slot`` 在池内
    取题；池空说明内容配置异常，抛 ``QuestionGenerationError`` 让 503 兜底。
    """
    band = point.difficulty_bands[difficulty]
    template = _parse_example(point.example.stem)
    example = _normalise(point.example.stem)
    example_feature = _feature(template)
    example_signature = _signature(template)

    candidates: list[_Candidate] = []
    for candidate in _candidates(template):
        if _normalise(candidate.stem) == example:
            continue
        try:
            validate_question(candidate.stem, candidate.answer, band)
            validate_solution(candidate.stem, candidate.answer, candidate.solution)
        except QuestionInvalid:
            continue
        candidates.append(candidate)

    pool = _select_pool(candidates, example_feature, example_signature)
    if not pool:
        raise QuestionGenerationError(
            f"知识点 {point.id} 的例题 {point.example.stem!r} "
            f"在 {difficulty.value} 档变形不出合法题"
        )

    pool.sort(key=lambda candidate: candidate.magnitude)

    # 三档把池子均分成三段：低档从头部取，高档从靠后取；slot 在同一段内换题。
    tier_offset = _TIER_RANK[difficulty] * (len(pool) // 3)
    chosen = pool[(tier_offset + slot) % len(pool)]
    return QuestionDraft(stem=chosen.stem, answer=chosen.answer, solution=chosen.solution)


def _select_pool(
    candidates: list[_Candidate],
    example_feature: str | None,
    example_signature: tuple[bool, ...],
) -> list[_Candidate]:
    """按优先级逐级放宽取第一个非空层级，保证始终有题可答。

    1. 特征一致 + 数量级一致 + 答案 ≥ 1（最严）
    2. 特征一致 + 数量级一致
    3. 特征一致
    4. 只要过校验门且不等于例题（兜底）
    """
    ladder: tuple[Callable[[_Candidate], bool], ...] = (
        lambda candidate: (
            _feature_matches(candidate, example_feature)
            and candidate.signature == example_signature
            and candidate.answer >= 1
        ),
        lambda candidate: (
            _feature_matches(candidate, example_feature)
            and candidate.signature == example_signature
        ),
        lambda candidate: _feature_matches(candidate, example_feature),
        lambda candidate: True,
    )
    for predicate in ladder:
        pool = [candidate for candidate in candidates if predicate(candidate)]
        if pool:
            return pool
    return []


def _feature_matches(candidate: _Candidate, example_feature: str | None) -> bool:
    """特征一致：进位/退位/不进不退都要匹配；判不出的题型不参与本项过滤。"""
    if example_feature is None or candidate.feature is None:
        return True
    return candidate.feature == example_feature


def _candidates(template: _Template) -> Iterator[_Candidate]:
    if isinstance(template, _Chain):
        yield from _chain_candidates(template)
    elif isinstance(template, _Unknown):
        yield from _unknown_candidates(template)
    else:
        yield from _relation_candidates(template)


def _chain_candidates(template: _Chain) -> Iterator[_Candidate]:
    count = len(template.operands)
    for delta in _DELTAS:
        for index in range(count):
            operands = list(template.operands)
            operands[index] += delta
            if operands[index] < _MIN_OPERAND:
                continue
            candidate_operands = tuple(operands)
            answer = _evaluate_chain(candidate_operands, template.operators)
            if answer is None:
                continue
            stem = _format_chain(candidate_operands, template.operators)
            yield _Candidate(
                stem=stem,
                answer=answer,
                solution=_format_chain_solution(candidate_operands, template.operators),
                feature=_chain_feature(candidate_operands, template.operators),
                signature=tuple(operand >= 10 for operand in candidate_operands),
                magnitude=sum(candidate_operands),
            )


def _unknown_candidates(template: _Unknown) -> Iterator[_Candidate]:
    for delta in _DELTAS:
        for target in ("known", "total"):
            known = template.known + (delta if target == "known" else 0)
            total = template.total + (delta if target == "total" else 0)
            if known < _MIN_OPERAND:
                continue
            answer = _solve_unknown(template.operator, known, template.unknown_on_left, total)
            if answer is None or answer < _MIN_OPERAND:
                continue
            stem = _format_unknown(known, template.unknown_on_left, total, template.operator)
            yield _Candidate(
                stem=stem,
                answer=answer,
                solution=_format_unknown_solution(
                    template.operator, known, template.unknown_on_left, total, answer
                ),
                feature=_binary_feature(template.operator, known, answer),
                signature=(known >= 10, total >= 10),
                magnitude=known + answer,
            )


def _relation_candidates(template: _Relation) -> Iterator[_Candidate]:
    for delta in _DELTAS:
        for target in ("x", "y"):
            x = template.x + (delta if target == "x" else 0)
            y = template.y + (delta if target == "y" else 0)
            if x < _MIN_OPERAND or y < _MIN_OPERAND:
                continue
            result = _apply(template.operator, x, y)
            if result is None:
                continue
            left = _resolve(template.target_left, result, x, y)
            right = _resolve(template.target_right, result, x, y)
            if left < _MIN_OPERAND or right < _MIN_OPERAND:
                continue
            answer = _apply(template.target_operator, left, right)
            if answer is None:
                continue
            stem = (
                f"{x} {template.operator} {y} = {result}"
                f"，{left} {template.target_operator} {right} = ?"
            )
            yield _Candidate(
                stem=stem,
                answer=answer,
                solution=(
                    f"{x} {template.operator} {y} = {result}"
                    f"，{left} {template.target_operator} {right} = {answer}"
                ),
                feature=_binary_feature(template.operator, x, y),
                signature=(x >= 10, y >= 10),
                magnitude=x + y,
            )


def _feature(template: _Template) -> str | None:
    if isinstance(template, _Chain):
        return _chain_feature(template.operands, template.operators)
    if isinstance(template, _Unknown):
        answer = _solve_unknown(
            template.operator, template.known, template.unknown_on_left, template.total
        )
        return (
            None if answer is None else _binary_feature(template.operator, template.known, answer)
        )
    return _binary_feature(template.operator, template.x, template.y)


def _signature(template: _Template) -> tuple[bool, ...]:
    """例题每个已知操作数是否 ≥ 10；候选必须得到同一个元组以保持数量级。"""
    if isinstance(template, _Chain):
        return tuple(operand >= 10 for operand in template.operands)
    if isinstance(template, _Unknown):
        return (template.known >= 10, template.total >= 10)
    return (template.x >= 10, template.y >= 10)


def _chain_feature(operands: tuple[int, ...], operators: tuple[str, ...]) -> str | None:
    """两项加减判进位/退位；三项链式判不出特征，返回 None 表示不做约束。"""
    if len(operands) != 2:
        return None
    return _binary_feature(operators[0], operands[0], operands[1])


def _binary_feature(operator: str, left: int, right: int) -> str | None:
    """两项加减法的语义特征：加法看个位是否满十，减法看个位是否不够减。"""
    if operator == "+":
        return "carry" if left % 10 + right % 10 >= 10 else "none"
    if operator == "-":
        return "borrow" if left % 10 < right % 10 else "none"
    return None


def _evaluate_chain(operands: tuple[int, ...], operators: tuple[str, ...]) -> int | None:
    value, _ = _evaluate_with_steps(operands, operators)
    return value


def _evaluate_with_steps(
    operands: tuple[int, ...], operators: tuple[str, ...]
) -> tuple[int | None, list[str]]:
    """按四则优先级求值并生成分步等式；返回 (值, 步骤列表)。"""
    terms: list[int] = []
    additive_ops: list[str] = []
    steps: list[str] = []
    current = operands[0]
    for operator, operand in zip(operators, operands[1:], strict=True):
        if operator in {"×", "÷"}:
            result = _apply(operator, current, operand)
            if result is None:
                return None, []
            steps.append(f"{current} {operator} {operand} = {result}")
            current = result
        else:
            terms.append(current)
            additive_ops.append(operator)
            current = operand
    terms.append(current)

    value = terms[0]
    for operator, operand in zip(additive_ops, terms[1:], strict=True):
        result = _apply(operator, value, operand)
        if result is None:
            return None, []
        steps.append(f"{value} {operator} {operand} = {result}")
        value = result
    return value, steps


def _apply(operator: str, left: int, right: int) -> int | None:
    if operator == "+":
        value = left + right
    elif operator == "-":
        value = left - right
    elif operator == "×":
        value = left * right
    else:
        if right == 0 or left % right != 0:
            return None
        value = left // right
    return None if value < 0 else value


def _resolve(reference: _Ref, result: int, x: int, y: int) -> int:
    if reference.kind == "result":
        return result
    if reference.kind == "x":
        return x
    if reference.kind == "y":
        return y
    return reference.value


def _format_chain(operands: tuple[int, ...], operators: tuple[str, ...]) -> str:
    parts = [str(operands[0])]
    for operator, operand in zip(operators, operands[1:], strict=True):
        parts.append(f"{operator} {operand}")
    return " ".join(parts) + " = ?"


def _format_chain_solution(operands: tuple[int, ...], operators: tuple[str, ...]) -> str:
    """把链式表达式一步步写成等式，按四则优先级先乘除后加减。"""
    _, steps = _evaluate_with_steps(operands, operators)
    return "，".join(steps)


def _format_unknown(known: int, unknown_on_left: bool, total: int, operator: str) -> str:
    if unknown_on_left:
        return f"? {operator} {known} = {total}"
    return f"{known} {operator} ? = {total}"


def _solve_unknown(operator: str, known: int, unknown_on_left: bool, total: int) -> int | None:
    """反推未知数；除零、不能整除或结果非正都返回 None。"""
    if operator == "+":
        value = total - known
    elif operator == "-":
        value = total + known if unknown_on_left else known - total
    elif operator == "×":
        if known == 0 or total % known != 0:
            return None
        value = total // known
    else:
        if known == 0:
            return None
        if unknown_on_left:
            value = total * known
        else:
            if total == 0 or known % total != 0:
                return None
            value = known // total
    return value if value >= 0 else None


def _format_unknown_solution(
    operator: str, known: int, unknown_on_left: bool, total: int, answer: int
) -> str:
    """把反推过程写成一条成立的等式。"""
    if operator == "+":
        return f"{total} - {known} = {answer}"
    if operator == "-":
        return (
            f"{known} - {total} = {answer}"
            if not unknown_on_left
            else f"{total} + {known} = {answer}"
        )
    if operator == "×":
        return f"{total} ÷ {known} = {answer}"
    if unknown_on_left:
        return f"{total} × {known} = {answer}"
    return f"{known} ÷ {total} = {answer}"


def _parse_example(stem: str) -> _Template:
    parts = [part.strip() for part in _normalise(stem).split(",")]
    if len(parts) == 1:
        return _parse_single(parts[0])
    if len(parts) == 2:
        return _parse_relation(parts[0], parts[1])
    raise QuestionGenerationError(f"无法识别的例题结构: {stem!r}")


def _parse_single(part: str) -> _Chain | _Unknown:
    left, right = _split_equation(part)
    if right == "?":
        return _parse_chain(left)
    if right.isdigit():
        return _parse_unknown(left, int(right))
    raise QuestionGenerationError(f"无法识别的例题结构: {part!r}")


def _parse_chain(text: str) -> _Chain:
    tokens = _tokenize(text)
    if len(tokens) < 3 or len(tokens) % 2 == 0:
        raise QuestionGenerationError(f"无法识别的表达式: {text!r}")

    operands: list[int] = []
    operators: list[str] = []
    for index, token in enumerate(tokens):
        if index % 2 == 0:
            if not token.isdigit():
                raise QuestionGenerationError(f"无法识别的表达式: {text!r}")
            operands.append(int(token))
        else:
            if token not in {"+", "-", "×", "÷"}:
                raise QuestionGenerationError(f"无法识别的表达式: {text!r}")
            operators.append(token)
    return _Chain(operands=tuple(operands), operators=tuple(operators))


def _parse_unknown(text: str, total: int) -> _Unknown:
    tokens = _tokenize(text)
    if len(tokens) != 3 or tokens[1] not in {"+", "-", "×", "÷"}:
        raise QuestionGenerationError(f"无法识别的未知数题: {text!r}")

    left, operator, right = tokens
    if left == "?" and right.isdigit():
        return _Unknown(known=int(right), unknown_on_left=True, total=total, operator=operator)
    if left.isdigit() and right == "?":
        return _Unknown(known=int(left), unknown_on_left=False, total=total, operator=operator)
    raise QuestionGenerationError(f"无法识别的未知数题: {text!r}")


def _parse_relation(given: str, target: str) -> _Relation:
    given_left, given_right = _split_equation(given)
    if not given_right.isdigit():
        raise QuestionGenerationError(f"无法识别的例题结构: {given!r}")

    template = _parse_chain(given_left)
    if len(template.operands) != 2:
        raise QuestionGenerationError(f"无法识别的例题结构: {given!r}")

    x, y = template.operands
    result = _apply(template.operators[0], x, y)
    if result is None or result != int(given_right):
        raise QuestionGenerationError(f"前式不成立: {given!r}")

    target_left, target_right = _split_equation(target)
    if target_right != "?":
        raise QuestionGenerationError(f"无法识别的例题结构: {target!r}")
    target_template = _parse_chain(target_left)
    if len(target_template.operands) != 2:
        raise QuestionGenerationError(f"无法识别的例题结构: {target!r}")

    left, right = (_as_ref(value, result, x, y) for value in target_template.operands)
    return _Relation(
        x=x,
        y=y,
        operator=template.operators[0],
        target_operator=target_template.operators[0],
        target_left=left,
        target_right=right,
    )


def _as_ref(value: int, result: int, x: int, y: int) -> _Ref:
    if value == result:
        return _Ref(kind="result")
    if value == x:
        return _Ref(kind="x")
    if value == y:
        return _Ref(kind="y")
    return _Ref(kind="literal", value=value)


def _split_equation(part: str) -> tuple[str, str]:
    if part.count("=") != 1:
        raise QuestionGenerationError(f"无法识别的等式: {part!r}")
    left, right = part.split("=")
    return left.strip(), right.strip()


def _tokenize(text: str) -> list[str]:
    compact = "".join(text.split())
    tokens = _TOKEN.findall(compact)
    if "".join(tokens) != compact:
        raise QuestionGenerationError(f"无法识别的表达式: {text!r}")
    return tokens


def _normalise(stem: str) -> str:
    return stem.translate(_FULL_WIDTH)


def validate_example_template(stem: str) -> None:
    """校验例题题面可被降级路径解析；不合法抛 ``QuestionInvalid``。"""
    try:
        _parse_example(stem)
    except QuestionGenerationError as exc:
        raise QuestionInvalid(str(exc)) from exc
