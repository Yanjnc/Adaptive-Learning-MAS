"""知识图谱校验与选点的确定性算法（spec Testing Decisions 的辅助缝隙）。

这些用例无 I/O，直接在纯函数上构造坏数据与边界掌握度；HTTP 层的加载与
推进另见 test_content.py 与 test_progression.py。
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from app.graph import ContentError, knowledge_point_order, parse_graph, select_knowledge_point
from app.models import Difficulty


def tiered_questions(prefix: str, answer: int) -> list[dict[str, Any]]:
    """一个知识点在低/中/高三档各一道题，档位越高答案越大，便于断言取到的是哪一档。"""
    return [
        {
            "id": f"{prefix}-low",
            "stem": f"{answer} + 1 = ?",
            "answer": answer + 1,
            "difficulty": "low",
        },
        {
            "id": f"{prefix}-medium",
            "stem": f"{answer} + 2 = ?",
            "answer": answer + 2,
            "difficulty": "medium",
        },
        {
            "id": f"{prefix}-high",
            "stem": f"{answer} + 3 = ?",
            "answer": answer + 3,
            "difficulty": "high",
        },
    ]


def tiered_bands() -> dict[str, dict[str, object]]:
    """三档都给一份宽松的数值档：两项运算、操作数与结果不超过 20。"""
    return {
        difficulty: {"terms": [2], "max_operand": 20, "max_result": 20}
        for difficulty in ("low", "medium", "high")
    }


def valid_graph_data() -> dict[str, Any]:
    """一份最小但合法的图谱：a → b → c，每个知识点低/中/高三档都有题。"""
    return {
        "knowledge_points": [
            {
                "id": "a",
                "name": "知识点 A",
                "example": {
                    "id": "a-ex",
                    "stem": "1 + 1 = ?",
                    "explanation": "先把 1 记住，再加 1。",
                },
                "questions": tiered_questions("a", answer=1),
                "difficulty_bands": tiered_bands(),
            },
            {
                "id": "b",
                "name": "知识点 B",
                "example": {"id": "b-ex", "stem": "2 + 1 = ?", "explanation": "从 2 往后数一个。"},
                "questions": tiered_questions("b", answer=2),
                "difficulty_bands": tiered_bands(),
            },
            {
                "id": "c",
                "name": "知识点 C",
                "example": {"id": "c-ex", "stem": "3 + 1 = ?", "explanation": "从 3 往后数一个。"},
                "questions": tiered_questions("c", answer=3),
                "difficulty_bands": tiered_bands(),
            },
        ],
        "edges": [
            {"source": "a", "target": "b"},
            {"source": "b", "target": "c"},
        ],
    }


def branching_graph_data() -> dict[str, Any]:
    """一份带分支的合法图谱：a → b、a → c（b、c 互不依赖）。"""
    data = valid_graph_data()
    data["edges"] = [
        {"source": "a", "target": "b"},
        {"source": "a", "target": "c"},
    ]
    return data


def test_valid_graph_parses() -> None:
    """合法图谱可解析，知识点与边都保留。"""
    graph = parse_graph(valid_graph_data())

    assert [point.id for point in graph.knowledge_points] == ["a", "b", "c"]
    assert [(edge.source, edge.target) for edge in graph.edges] == [("a", "b"), ("b", "c")]


def test_edge_to_unknown_knowledge_point_is_rejected() -> None:
    """先修边引用不存在的知识点时，图谱不可加载。"""
    data = valid_graph_data()
    data["edges"].append({"source": "a", "target": "missing"})

    with pytest.raises(ContentError, match="missing"):
        parse_graph(data)


def test_cycle_is_rejected() -> None:
    """带先修环的图谱不可加载（无入口、无法固定顺序推进）。"""
    data = valid_graph_data()
    data["edges"].append({"source": "c", "target": "a"})

    with pytest.raises(ContentError, match="环"):
        parse_graph(data)


def test_self_loop_is_rejected() -> None:
    """知识点不能是自己的先修。"""
    data = valid_graph_data()
    data["edges"].append({"source": "a", "target": "a"})

    with pytest.raises(ContentError, match="环"):
        parse_graph(data)


def test_duplicate_knowledge_point_is_rejected() -> None:
    """知识点 ID 重复会让先修边指向含糊，必须拒绝。"""
    data = valid_graph_data()
    data["knowledge_points"].append(copy.deepcopy(data["knowledge_points"][0]))

    with pytest.raises(ContentError, match="重复"):
        parse_graph(data)


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        (("knowledge_points", 0, "name"), "name"),
        (("knowledge_points", 0, "example", "explanation"), "explanation"),
        (("knowledge_points", 0, "questions"), "questions"),
        (("edges", 0, "target"), "target"),
    ],
)
def test_missing_required_field_is_rejected(path: tuple[object, ...], reason: str) -> None:
    """必要字段缺失（知识点名、例题讲解、练习题、边的端点）时拒绝加载。"""
    data: Any = valid_graph_data()
    parent: Any = data
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]

    with pytest.raises(ContentError, match=reason):
        parse_graph(data)


def test_empty_questions_are_rejected() -> None:
    """知识点没有练习题时无法推进，必须拒绝。"""
    data = valid_graph_data()
    data["knowledge_points"][0]["questions"] = []

    with pytest.raises(ContentError, match="questions"):
        parse_graph(data)


def test_empty_graph_is_rejected() -> None:
    """没有知识点的图谱无从学习，必须拒绝。"""
    with pytest.raises(ContentError, match="至少"):
        parse_graph({"knowledge_points": [], "edges": []})


def test_knowledge_point_order_puts_prerequisites_first() -> None:
    """固定顺序遵循先修依赖：入口知识点在前，依赖它的在后。"""
    graph = parse_graph(valid_graph_data())

    assert knowledge_point_order(graph) == ["a", "b", "c"]


# 掌握度 0–1，达标阈值 0.8：0.5 是「中性先验」（没练过），0.9 是「练好了」。


def test_selects_unmastered_point_whose_prerequisites_are_mastered() -> None:
    """路径规划选第一个可练的点：先修达标、自身未达标的 b（c 的先修未达标，轮不到）。"""
    graph = parse_graph(valid_graph_data())

    selected = select_knowledge_point(graph, {"a": 0.9, "b": 0.5, "c": 0.5}, threshold=0.8)

    assert selected is not None and selected.id == "b"


def test_stays_on_unmastered_entry_point() -> None:
    """未达标重练：入口知识点没练达标，规划仍然选它。"""
    graph = parse_graph(valid_graph_data())

    selected = select_knowledge_point(graph, {"a": 0.5, "b": 0.5, "c": 0.5}, threshold=0.8)

    assert selected is not None and selected.id == "a"


def test_advances_along_prerequisites_when_mastered() -> None:
    """达标前进：a、b 都达标后，规划沿先修边走到还没达标的 c。"""
    graph = parse_graph(valid_graph_data())

    selected = select_knowledge_point(graph, {"a": 1.0, "b": 1.0, "c": 0.5}, threshold=0.8)

    assert selected is not None and selected.id == "c"


def test_mastery_at_threshold_counts_as_mastered() -> None:
    """掌握度恰好等于阈值即达标：a 到 0.8 就前进，不再重练 a。"""
    graph = parse_graph(valid_graph_data())

    selected = select_knowledge_point(graph, {"a": 0.8, "b": 0.5, "c": 0.5}, threshold=0.8)

    assert selected is not None and selected.id == "b"


def test_picks_first_of_multiple_unmastered_candidates_deterministically() -> None:
    """多个未达标点并存时按内容顺序确定性选点：先 b 后 c，不跳步也不摇摆。"""
    graph = parse_graph(branching_graph_data())

    selected = select_knowledge_point(graph, {"a": 1.0, "b": 0.5, "c": 0.5}, threshold=0.8)
    assert selected is not None and selected.id == "b"

    selected = select_knowledge_point(graph, {"a": 1.0, "b": 1.0, "c": 0.5}, threshold=0.8)
    assert selected is not None and selected.id == "c"


def test_isolated_node_is_selectable_as_an_entry() -> None:
    """孤立节点没有先修，和入口知识点一样随时可选；选点顺序仍按内容顺序。"""
    data = valid_graph_data()
    data["knowledge_points"].append(
        {
            "id": "i",
            "name": "孤立知识点",
            "example": {"id": "i-ex", "stem": "0 + 0 = ?", "explanation": "一个数加 0 不变。"},
            "questions": tiered_questions("i", answer=0),
            "difficulty_bands": tiered_bands(),
        }
    )
    graph = parse_graph(data)

    # a 与孤立节点 i 都是入口候选，按内容顺序选 a。
    selected = select_knowledge_point(graph, {"a": 0.5, "b": 0.5, "c": 0.5, "i": 0.5}, 0.8)
    assert selected is not None and selected.id == "a"

    # a、b、c 都达标后，轮到孤立节点。
    selected = select_knowledge_point(graph, {"a": 1.0, "b": 1.0, "c": 1.0, "i": 0.5}, 0.8)
    assert selected is not None and selected.id == "i"


def test_returns_none_when_everything_is_mastered() -> None:
    """全部知识点达标，规划返回 None：学习循环标记完成。"""
    graph = parse_graph(valid_graph_data())

    assert select_knowledge_point(graph, {"a": 1.0, "b": 1.0, "c": 1.0}, threshold=0.8) is None


# 出题：知识点内按难度档取题。


def test_question_at_serves_the_requested_tier() -> None:
    """按难度档取题：要低档就给低档题，要高档就给高档题，不会串档。"""
    graph = parse_graph(valid_graph_data())
    point = graph.knowledge_points[0]

    assert point.question_at(Difficulty.LOW, 0).id == "a-low"
    assert point.question_at(Difficulty.MEDIUM, 0).id == "a-medium"
    assert point.question_at(Difficulty.HIGH, 0).id == "a-high"


def test_question_at_carries_its_difficulty_and_knowledge_point() -> None:
    """取到的题目自带难度档与所属知识点，协调者据此落答题记录。"""
    graph = parse_graph(valid_graph_data())
    point = graph.knowledge_points[1]

    question = point.question_at(Difficulty.HIGH, 0)

    assert question.difficulty is Difficulty.HIGH
    assert question.knowledge_point.id == "b"
    assert question.answer == 5  # 高档题：2 + 3


def test_question_at_cycles_within_the_requested_tier() -> None:
    """同一档内的题循环出：档内只有两题时，第三次回到第一题，而不是越界或串档。"""
    data = valid_graph_data()
    data["knowledge_points"][0]["questions"] = [
        {"id": "a-low-1", "stem": "1 + 1 = ?", "answer": 2, "difficulty": "low"},
        {"id": "a-low-2", "stem": "1 + 2 = ?", "answer": 3, "difficulty": "low"},
        {"id": "a-high-1", "stem": "9 + 9 = ?", "answer": 18, "difficulty": "high"},
        {"id": "a-high-2", "stem": "8 + 8 = ?", "answer": 16, "difficulty": "high"},
        {"id": "a-medium-1", "stem": "4 + 4 = ?", "answer": 8, "difficulty": "medium"},
    ]
    point = parse_graph(data).knowledge_points[0]

    assert [point.question_at(Difficulty.LOW, index).id for index in range(3)] == [
        "a-low-1",
        "a-low-2",
        "a-low-1",
    ]


def test_knowledge_point_without_every_tier_is_rejected() -> None:
    """知识点缺档时不可加载：难度档随表现升降，总得有题可给。"""
    data = valid_graph_data()
    data["knowledge_points"][0]["questions"] = [
        question
        for question in data["knowledge_points"][0]["questions"]
        if question["difficulty"] != "high"
    ]

    with pytest.raises(ContentError, match="high"):
        parse_graph(data)


def test_question_without_difficulty_is_rejected() -> None:
    """练习题必须标明难度档，否则档位无从取题。"""
    data = valid_graph_data()
    del data["knowledge_points"][0]["questions"][0]["difficulty"]

    with pytest.raises(ContentError, match="difficulty"):
        parse_graph(data)


def test_knowledge_point_without_every_difficulty_band_is_rejected() -> None:
    """三档数值档必须齐全：校验门按被请求的那一档取 band，缺档就无从校验。"""
    data = valid_graph_data()
    del data["knowledge_points"][0]["difficulty_bands"]["high"]

    with pytest.raises(ContentError, match="difficulty_bands"):
        parse_graph(data)


def test_invalid_difficulty_band_is_rejected() -> None:
    """数值档字段不合法（如操作数上限为 0）时加载即拒绝。"""
    data = valid_graph_data()
    data["knowledge_points"][0]["difficulty_bands"]["low"]["max_operand"] = 0

    with pytest.raises(ContentError, match="difficulty_bands"):
        parse_graph(data)


# 遗忘曲线复习安排：到期复习点优先，但仍遵守先修依赖与达标判定。


def test_due_review_point_is_chosen_before_new_frontier() -> None:
    """到期复习点优先于沿先修顺序推进：分支图上 b 在前，但 c 到期就先复习 c。"""
    graph = parse_graph(branching_graph_data())

    selected = select_knowledge_point(
        graph,
        {"a": 1.0, "b": 0.5, "c": 0.5},
        threshold=0.8,
        review_due={"c"},
        retention={"c": 0.4},
    )

    assert selected is not None and selected.id == "c"


def test_not_due_point_is_not_promoted_as_review() -> None:
    """未到期点不享受复习优先：按固定顺序选 b，而不是跳过 b 去选 c。"""
    graph = parse_graph(branching_graph_data())

    selected = select_knowledge_point(
        graph,
        {"a": 1.0, "b": 0.5, "c": 0.5},
        threshold=0.8,
        review_due=set(),
        retention={"b": 0.9, "c": 0.9},
    )

    assert selected is not None and selected.id == "b"


def test_due_review_picks_lowest_retention_then_graph_order_deterministically() -> None:
    """多个到期点：记忆保持率最低（遗忘最多）优先；相同保持率按固定图谱顺序，结果确定。"""
    graph = parse_graph(branching_graph_data())
    mastery = {"a": 1.0, "b": 0.5, "c": 0.5}

    selected = select_knowledge_point(
        graph,
        mastery,
        0.8,
        review_due={"b", "c"},
        retention={"b": 0.5, "c": 0.2},
    )
    assert selected is not None and selected.id == "c"
    again = select_knowledge_point(
        graph,
        mastery,
        0.8,
        review_due={"b", "c"},
        retention={"b": 0.5, "c": 0.2},
    )
    assert again is not None and again.id == "c"

    tied = select_knowledge_point(
        graph,
        mastery,
        0.8,
        review_due={"b", "c"},
        retention={"b": 0.3, "c": 0.3},
    )
    assert tied is not None and tied.id == "b"


def test_due_review_respects_prerequisites() -> None:
    """先修未达标时不能越过先修复习后续知识点；先修本身到期则先复习先修。"""
    graph = parse_graph(valid_graph_data())

    selected = select_knowledge_point(
        graph,
        {"a": 0.5, "b": 0.5, "c": 0.5},
        threshold=0.8,
        review_due={"b", "a"},
        retention={"a": 0.5, "b": 0.2},
    )

    assert selected is not None and selected.id == "a"


def test_mastered_point_is_never_selected_even_if_flagged_for_review() -> None:
    """已掌握（掌握度仍达标）的点不误选，即使被标成到期复习也跳过。"""
    graph = parse_graph(valid_graph_data())

    selected = select_knowledge_point(
        graph,
        {"a": 1.0, "b": 0.9, "c": 0.5},
        threshold=0.8,
        review_due={"b"},
        retention={"b": 0.9},
    )

    assert selected is not None and selected.id == "c"
