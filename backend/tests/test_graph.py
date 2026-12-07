"""知识图谱校验与选点的确定性算法（spec Testing Decisions 的辅助缝隙）。

这些用例无 I/O，直接在纯函数上构造坏数据；HTTP 层的加载与推进另见 test_content.py。
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from app.graph import ContentError, knowledge_point_order, parse_graph, select_knowledge_point


def valid_graph_data() -> dict[str, Any]:
    """一份最小但合法的图谱：a → b → c。"""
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
                "questions": [{"id": "a-1", "stem": "1 + 1 = ?", "answer": 2}],
            },
            {
                "id": "b",
                "name": "知识点 B",
                "example": {"id": "b-ex", "stem": "2 + 1 = ?", "explanation": "从 2 往后数一个。"},
                "questions": [{"id": "b-1", "stem": "2 + 1 = ?", "answer": 3}],
            },
            {
                "id": "c",
                "name": "知识点 C",
                "example": {"id": "c-ex", "stem": "3 + 1 = ?", "explanation": "从 3 往后数一个。"},
                "questions": [{"id": "c-1", "stem": "3 + 1 = ?", "answer": 4}],
            },
        ],
        "edges": [
            {"source": "a", "target": "b"},
            {"source": "b", "target": "c"},
        ],
    }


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


def test_knowledge_point_order_puts_prerequisites_first() -> None:
    """固定顺序遵循先修依赖：入口知识点在前，依赖它的在后。"""
    graph = parse_graph(valid_graph_data())

    assert knowledge_point_order(graph) == ["a", "b", "c"]


def test_select_first_uncompleted_knowledge_point() -> None:
    """按固定顺序选第一个尚未练完的知识点；全部练完返回 None。"""
    graph = parse_graph(valid_graph_data())

    selected = select_knowledge_point(graph, frozenset())
    assert selected is not None and selected.id == "a"

    selected = select_knowledge_point(graph, frozenset({"a", "b"}))
    assert selected is not None and selected.id == "c"

    assert select_knowledge_point(graph, frozenset({"a", "b", "c"})) is None
