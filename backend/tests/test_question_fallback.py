"""降级出题的纯函数行为：按例题确定性变形、保留题型、按档位与出题位换题。"""

from __future__ import annotations

from independent_answers import inspect_stem

from app.content import load_knowledge_graph
from app.graph import KnowledgePointNode
from app.models import Difficulty
from app.question_fallback import fallback_draft
from app.question_validation import validate_question


def _point(point_id: str) -> KnowledgePointNode:
    graph = load_knowledge_graph()
    return next(point for point in graph.knowledge_points if point.id == point_id)


def test_every_point_and_band_produces_a_valid_variant() -> None:
    """全部知识点 × 三档：不是例题、过校验门、数值都落在该档 band 内。"""
    graph = load_knowledge_graph()

    for point in graph.knowledge_points:
        for difficulty in Difficulty:
            band = point.difficulty_bands[difficulty]
            draft = fallback_draft(point, difficulty, 0)

            assert draft.stem != point.example.stem
            validate_question(draft.stem, draft.answer, band)

            arithmetic = inspect_stem(draft.stem)
            assert arithmetic.answer == draft.answer
            assert all(operand <= band.max_operand for operand in arithmetic.operands)
            assert all(result <= band.max_result for result in arithmetic.results)


def test_type_a_keeps_a_single_equality_without_unknown_operand() -> None:
    """A 型（求值）仍是单等式，未知数只在等号右边。"""
    draft = fallback_draft(_point("add-within-10"), Difficulty.MEDIUM, 0)

    left, right = draft.stem.split("=")
    assert right.strip() == "?"
    assert "?" not in left
    assert "，" not in draft.stem


def test_type_b_keeps_the_unknown_as_an_addend() -> None:
    """B 型（求未知加数）仍是「已知数 + ? = 和」。"""
    draft = fallback_draft(_point("solve-unknown-addend"), Difficulty.MEDIUM, 0)

    left, right = draft.stem.split("=")
    assert right.strip().isdigit()
    assert "?" in left
    assert "，" not in draft.stem


def test_type_c_keeps_two_equations_with_a_relation() -> None:
    """C 型（加减法关系）仍是两个等式，后式以 ? 结尾。"""
    draft = fallback_draft(_point("add-subtract-relation"), Difficulty.MEDIUM, 0)

    parts = draft.stem.split("，")
    assert len(parts) == 2
    assert parts[1].strip().endswith("= ?")


def test_slots_produce_different_questions_within_a_band() -> None:
    """同一知识点同一档，slot 0/1/2 产出互不相同的题，降级期间能连续换题。"""
    point = _point("subtract-within-20-borrow")

    stems = {fallback_draft(point, Difficulty.MEDIUM, slot).stem for slot in range(3)}

    assert len(stems) == 3


def test_higher_band_picks_larger_numbers_than_lower_band() -> None:
    """band 只表达范围，降级用池内数值大小体现档位：高档不小于低档。"""
    point = _point("add-within-20-carry")

    low = fallback_draft(point, Difficulty.LOW, 0)
    high = fallback_draft(point, Difficulty.HIGH, 0)

    assert low.stem != high.stem
    assert sum(inspect_stem(high.stem).operands) >= sum(inspect_stem(low.stem).operands)


def test_is_deterministic_across_bands_and_slots() -> None:
    """同样的 (知识点, 档位, 出题位) 永远产出同一道题，测试才能断言。"""
    graph = load_knowledge_graph()

    for point in graph.knowledge_points:
        for difficulty in Difficulty:
            for slot in range(3):
                assert fallback_draft(point, difficulty, slot) == fallback_draft(
                    point, difficulty, slot
                )


def test_no_carry_point_never_emits_a_carry_question() -> None:
    """不进位加法不许出进位题：首操作数保持十几，个位相加必须不满十。"""
    point = _point("add-within-20-no-carry")

    for difficulty in Difficulty:
        draft = fallback_draft(point, difficulty, 0)
        operands = inspect_stem(draft.stem).operands
        assert operands[0] >= 10
        assert operands[0] % 10 + operands[1] % 10 < 10


def test_no_borrow_point_never_emits_a_borrow_question() -> None:
    """不退位减法不许出退位题：首操作数保持十几，个位必须够减。"""
    point = _point("subtract-within-20-no-borrow")

    for difficulty in Difficulty:
        draft = fallback_draft(point, difficulty, 0)
        operands = inspect_stem(draft.stem).operands
        assert operands[0] >= 10
        assert operands[0] % 10 >= operands[1] % 10


def test_every_variant_has_a_positive_answer() -> None:
    """全部知识点 × 三档 × slot 0..2：答案至少为 1，避免退化题。"""
    graph = load_knowledge_graph()

    for point in graph.knowledge_points:
        for difficulty in Difficulty:
            for slot in range(3):
                draft = fallback_draft(point, difficulty, slot)
                assert draft.answer >= 1
                assert inspect_stem(draft.stem).answer == draft.answer
