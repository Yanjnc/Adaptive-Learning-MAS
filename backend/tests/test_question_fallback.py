"""降级出题的纯函数行为：按例题确定性变形、保留题型、过校验门。"""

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
            draft = fallback_draft(point, difficulty)

            assert draft.stem != point.example.stem
            validate_question(draft.stem, draft.answer, band)

            arithmetic = inspect_stem(draft.stem)
            assert arithmetic.answer == draft.answer
            assert all(operand <= band.max_operand for operand in arithmetic.operands)
            assert all(result <= band.max_result for result in arithmetic.results)


def test_type_a_keeps_a_single_equality_without_unknown_operand() -> None:
    """A 型（求值）仍是单等式，未知数只在等号右边。"""
    draft = fallback_draft(_point("add-within-10"), Difficulty.MEDIUM)

    left, right = draft.stem.split("=")
    assert right.strip() == "?"
    assert "?" not in left
    assert "，" not in draft.stem


def test_type_b_keeps_the_unknown_as_an_addend() -> None:
    """B 型（求未知加数）仍是「已知数 + ? = 和」。"""
    draft = fallback_draft(_point("solve-unknown-addend"), Difficulty.MEDIUM)

    left, right = draft.stem.split("=")
    assert right.strip().isdigit()
    assert "?" in left
    assert "，" not in draft.stem


def test_type_c_keeps_two_equations_with_a_relation() -> None:
    """C 型（加减法关系）仍是两个等式，后式以 ? 结尾。"""
    draft = fallback_draft(_point("add-subtract-relation"), Difficulty.MEDIUM)

    parts = draft.stem.split("，")
    assert len(parts) == 2
    assert parts[1].strip().endswith("= ?")


def test_is_deterministic() -> None:
    """同样的输入永远产出同一道题，测试才能断言。"""
    graph = load_knowledge_graph()

    for point in graph.knowledge_points:
        for difficulty in Difficulty:
            assert fallback_draft(point, difficulty) == fallback_draft(point, difficulty)
