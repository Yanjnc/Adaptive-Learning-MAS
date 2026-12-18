"""校验门的纯函数行为：三种题型重算、数值范围与难度档相符（辅助缝隙）。

这些用例无 I/O，直接构造题面与难度档；坏输出（算式错、越界、档位不符、
非整数答案、无法解析）都必须在进入练习流之前被拒。
"""

from __future__ import annotations

import pytest

from app.models import Difficulty
from app.question_validation import (
    DifficultyBand,
    QuestionInvalid,
    validate_question,
    validate_solution,
)


def band(
    *, terms: tuple[int, ...] = (2,), max_operand: int = 10, max_result: int = 10
) -> DifficultyBand:
    """一份常用的难度档：默认两项、操作数与结果都不超过 10。"""
    return DifficultyBand(terms=list(terms), max_operand=max_operand, max_result=max_result)


# 题型 A：求值。


def test_evaluates_two_term_addition() -> None:
    """两项加法：重算结果与声明答案一致即通过。"""
    validate_question("3 + 4 = ?", 7, band())


def test_evaluates_three_term_left_to_right() -> None:
    """三项混合运算按从左到右计算：7 + 6 - 5 = 8。"""
    validate_question("7 + 6 - 5 = ?", 8, band(terms=(3,), max_result=20))


def test_evaluates_subtraction() -> None:
    """减法同样重算：9 - 4 = 5。"""
    validate_question("9 - 4 = ?", 5, band())


def test_evaluates_multiplication_and_division() -> None:
    """乘除法题面按重算结果比对答案：3 × 4 = 12、12 ÷ 3 = 4。"""
    validate_question("3 × 4 = ?", 12, band(max_operand=12, max_result=20))
    validate_question("12 ÷ 3 = ?", 4, band(max_operand=12, max_result=20))


def test_evaluates_multiplication_before_addition() -> None:
    """先乘除后加减：2 + 3 × 4 = 14，而不是 (2 + 3) × 4 = 20。"""
    validate_question("2 + 3 × 4 = ?", 14, band(terms=(3,), max_operand=10, max_result=20))


def test_evaluates_same_precedence_left_to_right() -> None:
    """同级运算从左到右：12 ÷ 3 × 2 = 8、24 ÷ 4 ÷ 2 = 3。"""
    validate_question("12 ÷ 3 × 2 = ?", 8, band(terms=(3,), max_operand=12, max_result=20))
    validate_question("24 ÷ 4 ÷ 2 = ?", 3, band(terms=(3,), max_operand=24, max_result=20))


def test_accepts_half_width_times_and_slash() -> None:
    """半角 * 与 / 归一化成 × 与 ÷，模型偶尔会混用。"""
    validate_question("6 * 7 = ?", 42, band(max_operand=42, max_result=42))
    validate_question("12 / 3 = ?", 4, band(max_operand=12, max_result=20))


# 题型 B：求未知加数。


@pytest.mark.parametrize(
    ("stem", "answer"),
    [
        ("6 + ? = 10", 4),
        ("? + 8 = 13", 5),
        ("6 × ? = 42", 7),
        ("? × 7 = 42", 6),
        ("? ÷ 7 = 4", 28),
        ("24 ÷ ? = 6", 4),
    ],
)
def test_solves_unknown_addend(stem: str, answer: int) -> None:
    """未知数：已知数与答案代回等式必须成立（含乘除反推）。"""
    validate_question(stem, answer, band(max_operand=42, max_result=42))


# 题型 C：加减法关系。


@pytest.mark.parametrize(
    ("stem", "answer"),
    [
        ("4 + 5 = 9，9 - 4 = ?", 5),
        ("14 - 6 = 8，8 + 6 = ?", 14),
        ("3 × 4 = 12，12 ÷ 3 = ?", 4),
    ],
)
def test_checks_relation_equations(stem: str, answer: int) -> None:
    """关系题：前式必须成立，后式按重算结果比对答案。"""
    validate_question(stem, answer, band(max_operand=20, max_result=20))


def test_accepts_full_width_punctuation() -> None:
    """全角符号（＋、－、＝、？、，）与半角等价，模型偶尔会混用。"""
    validate_question("4 ＋ 5 ＝ 9，9 － 4 ＝ ？", 5, band())


# 坏输出：算式错误。


def test_rejects_wrong_declared_answer() -> None:
    """声明的答案与重算结果不一致时拒绝。"""
    with pytest.raises(QuestionInvalid, match="不符"):
        validate_question("3 + 4 = ?", 8, band())


def test_rejects_broken_given_equation() -> None:
    """关系题的前式不成立时拒绝，不能把自相矛盾的题交给学习者。"""
    with pytest.raises(QuestionInvalid, match="不成立"):
        validate_question("4 + 5 = 10，10 - 4 = ?", 6, band())


def test_rejects_negative_intermediate_result() -> None:
    """减法中途出现负数不是小学低年级题面，按算式不成立拒绝。"""
    with pytest.raises(QuestionInvalid, match="不成立"):
        validate_question("3 - 5 = ?", -2, band())


def test_rejects_non_divisible_division() -> None:
    """除法不能整除时拒绝，不把小数答案混进整数题面。"""
    with pytest.raises(QuestionInvalid, match="整除"):
        validate_question("7 ÷ 2 = ?", 3, band(max_operand=10, max_result=10))


def test_rejects_division_by_zero() -> None:
    """除数为 0 时拒绝。"""
    with pytest.raises(QuestionInvalid, match="除数"):
        validate_question("6 ÷ 0 = ?", 0, band(max_operand=10, max_result=10))


def test_rejects_negative_result_in_mixed_expression() -> None:
    """先乘除后加减后出现负数：2 - 3 × 2 = -4，拒绝。"""
    with pytest.raises(QuestionInvalid, match="不成立"):
        validate_question("2 - 3 × 2 = ?", -4, band(terms=(3,), max_operand=10, max_result=20))


def test_rejects_unknown_multiplication_that_is_not_divisible() -> None:
    """乘法反推不能整除时拒绝：6 × ? = 40 没有整数解。"""
    with pytest.raises(QuestionInvalid, match="整除"):
        validate_question("6 × ? = 40", 7, band(max_operand=42, max_result=42))


# 坏输出：数值越界。


def test_rejects_operand_above_band_limit() -> None:
    """操作数超过该档上限时拒绝（数值越界）。"""
    with pytest.raises(QuestionInvalid, match="越界"):
        validate_question("12 + 3 = ?", 15, band())


def test_rejects_result_above_band_limit() -> None:
    """结果超过该档上限时拒绝（数值越界）。"""
    with pytest.raises(QuestionInvalid, match="越界"):
        validate_question("9 + 4 = ?", 13, band())


def test_rejects_multiplication_result_above_band_limit() -> None:
    """乘法结果同样受该档上限约束：5 × 5 超过 20。"""
    with pytest.raises(QuestionInvalid, match="越界"):
        validate_question("5 × 5 = ?", 25, band(max_operand=10, max_result=20))


def test_rejects_unknown_addend_above_operand_limit() -> None:
    """未知加数本身也是操作数，超过该档操作数上限同样越界。"""
    with pytest.raises(QuestionInvalid, match="越界"):
        validate_question("? + 2 = 10", 8, band(max_operand=5))


# 坏输出：档位不符。


def test_rejects_expression_with_wrong_term_count() -> None:
    """两项档收到三项算式时拒绝（档位不符）。"""
    with pytest.raises(QuestionInvalid, match="档位不符"):
        validate_question("1 + 2 + 3 = ?", 6, band(terms=(2,)))


def test_rejects_two_term_expression_when_band_requires_three() -> None:
    """三项档收到两项算式时同样档位不符。"""
    with pytest.raises(QuestionInvalid, match="档位不符"):
        validate_question("1 + 2 = ?", 3, band(terms=(3,)))


# 坏输出：格式与类型。


@pytest.mark.parametrize(
    "stem",
    [
        "三加四等于几",
        "3 + 4 = 7",  # 没有待求的 ?
        "3 + 4",  # 缺少等号
        "? + 4 = ?",  # 两个未知数
        "? + 2 + 3 = 10",  # 未知数不在两项加法里
        "4 + ? = 10，10 - 4 = ?",  # 前式含未知数
    ],
)
def test_rejects_unparsable_or_unsupported_stem(stem: str) -> None:
    """无法解析或不支持的题面一律拒绝，由调用方重试。"""
    with pytest.raises(QuestionInvalid):
        validate_question(stem, 7, band(terms=(2, 3), max_result=20))


@pytest.mark.parametrize("answer", ["7", 7.0, True, None])
def test_rejects_non_integer_answer(answer: object) -> None:
    """答案必须是整数；字符串、浮点、布尔都不算。"""
    with pytest.raises(QuestionInvalid, match="整数"):
        validate_question("3 + 4 = ?", answer, band())


# 难度档本身的合法性。


@pytest.mark.parametrize(
    "payload",
    [
        {"terms": [], "max_operand": 10, "max_result": 10},
        {"terms": [1], "max_operand": 10, "max_result": 10},
        {"terms": [2], "max_operand": 0, "max_result": 10},
        {"terms": [2], "max_operand": 10, "max_result": -1},
    ],
)
def test_difficulty_band_rejects_impossible_values(payload: dict[str, object]) -> None:
    """难度档字段不合法时构造即失败，坏 band 不会流入校验门。"""
    with pytest.raises(ValueError):
        DifficultyBand.model_validate(payload)


def test_band_is_keyed_by_difficulty_in_content() -> None:
    """难度档按三档各配一份：这里只确认枚举键能表示，内容护栏见 test_content。"""
    assert [difficulty.value for difficulty in Difficulty] == ["low", "medium", "high"]


# 解题步骤校验门（#12 评审）。期望值一律在测试里写死，不调用被测函数当 oracle：
# 坏步骤必须拒绝，正当解法必须放行——放行不了会抬高降级率，拒绝不了等于门形同虚设。


def test_solution_rejects_restating_the_stem() -> None:
    """只把题面抄一遍（`?` 还在）没有推导，必须拒绝。"""
    with pytest.raises(QuestionInvalid, match="复述"):
        validate_solution("6 + ? = 10", 4, "6 + ? = 10")


def test_solution_rejects_derivation_that_contradicts_the_answer() -> None:
    """`? + 6 = 11` 推出 5，与 answer=4 矛盾——工单禁止与判分矛盾的过程。"""
    with pytest.raises(QuestionInvalid, match="矛盾"):
        validate_solution("6 + ? = 10", 4, "? + 6 = 11")


def test_solution_rejects_unsupported_unknown_shape() -> None:
    """未知数不在支持形状（三项加法）里的等式必须拒绝，不能静默跳过。"""
    with pytest.raises(QuestionInvalid, match="未知数"):
        validate_solution("6 + ? = 10", 4, "? + 3 + 4 = 99")


def test_solution_rejects_answer_that_only_appears_as_an_intermediate() -> None:
    """答案 8 只在中间出现、最后停在 1，不算算出答案。"""
    with pytest.raises(QuestionInvalid, match="矛盾"):
        validate_solution("7 + 1 = ?", 8, "7 + 1 = 8，6 - 5 = 1")


def test_solution_rejects_conclusion_wording_beyond_answer_and_result() -> None:
    """「得数是 9」与 answer=4 矛盾：结论句式要认得出得数/等于。"""
    with pytest.raises(QuestionInvalid, match="矛盾"):
        validate_solution("6 + ? = 10", 4, "10 - 6 = 4，得数是 9")


def test_solution_accepts_chain_of_equals() -> None:
    """链式等号 `? = 10 - 6 = 4`：三侧两两相等、终值为 4。"""
    validate_solution("6 + ? = 10", 4, "? = 10 - 6 = 4")


def test_solution_accepts_bridging_through_ten() -> None:
    """凑十式 `7 + 3 = 10，10 + 2 = 12`：首式从题面的 7 出发，终值为 12。"""
    validate_solution("7 + 5 = ?", 12, "7 + 3 = 10，10 + 2 = 12")


def test_solution_accepts_conclusion_that_matches_the_answer() -> None:
    """结论句式与判分一致时放行，不误杀。"""
    validate_solution("6 + ? = 10", 4, "10 - 6 = 4，得数是 4")


def test_solution_accepts_multiplication_steps() -> None:
    """乘除法步骤同样按重算核对：3 × 4 = 12。"""
    validate_solution("3 × 4 = ?", 12, "3 × 4 = 12")


def test_solution_rejects_empty_text() -> None:
    """空白步骤没有可核对的内容，拒绝。"""
    with pytest.raises(QuestionInvalid, match="为空"):
        validate_solution("6 + ? = 10", 4, "   ")


def test_solution_rejects_unparsable_equation() -> None:
    """捞出来的「等式」解析不了时拒绝，不静默跳过。"""
    with pytest.raises(QuestionInvalid):
        validate_solution("6 + ? = 10", 4, "? = 10 - = 4")
