"""知识图谱内容骨架：结构校验与固定顺序选点。

图谱以知识点为节点、先修依赖为边；解析时拒绝坏引用、成环、字段缺失，
保证后续按拓扑固定顺序推进时每个知识点都有可讲的例题与可练的题。
"""

from __future__ import annotations

from collections import deque

from pydantic import BaseModel, ValidationError

from app.models import KnowledgePoint, Question


class ContentError(ValueError):
    """内容骨架不合法：加载阶段即失败，不把坏数据交给学习者。"""


class Example(BaseModel):
    """例题：练习前给学习者看的高质量讲解用题。"""

    id: str
    stem: str
    explanation: str


class PracticeQuestion(BaseModel):
    """知识点下的练习题骨架（答案只在后端流转）。"""

    id: str
    stem: str
    answer: int


class KnowledgePointNode(BaseModel):
    """图谱节点：一个知识点及其例题、练习题。"""

    id: str
    name: str
    example: Example
    questions: list[PracticeQuestion]

    def question_at(self, index: int) -> Question:
        """按序号取该知识点的练习题；序号可循环，避免内容不够时越界。"""
        practice = self.questions[index % len(self.questions)]
        return Question(
            id=practice.id,
            knowledge_point=KnowledgePoint(id=self.id, name=self.name),
            stem=practice.stem,
            answer=practice.answer,
        )


class GraphEdge(BaseModel):
    """图谱边：source 是 target 的先修知识点。"""

    source: str
    target: str


class KnowledgeGraph(BaseModel):
    """知识图谱：知识点节点 + 先修依赖边。"""

    knowledge_points: list[KnowledgePointNode]
    edges: list[GraphEdge]


def parse_graph(data: object) -> KnowledgeGraph:
    """把原始 JSON 校验成知识图谱；坏引用、成环、字段缺失一律拒绝。"""
    try:
        graph = KnowledgeGraph.model_validate(data)
    except ValidationError as exc:
        raise ContentError(f"知识图谱字段缺失或不合法: {exc}") from exc

    ids = [point.id for point in graph.knowledge_points]
    if len(set(ids)) != len(ids):
        raise ContentError("知识点 ID 重复")

    known = set(ids)
    for edge in graph.edges:
        if edge.source not in known:
            raise ContentError(f"先修边引用不存在的知识点: {edge.source}")
        if edge.target not in known:
            raise ContentError(f"先修边引用不存在的知识点: {edge.target}")

    for point in graph.knowledge_points:
        if not point.questions:
            raise ContentError(f"知识点 {point.id} 没有练习题 questions")

    # 拓扑排序既给出固定推进顺序，又顺带检测环。
    knowledge_point_order(graph)
    return graph


def knowledge_point_order(graph: KnowledgeGraph) -> list[str]:
    """按先修依赖返回确定性的固定顺序：同层按 JSON 中出现顺序排列。"""
    ids = [point.id for point in graph.knowledge_points]
    indegree: dict[str, int] = {point_id: 0 for point_id in ids}
    outgoing: dict[str, list[str]] = {point_id: [] for point_id in ids}
    for edge in graph.edges:
        indegree[edge.target] += 1
        outgoing[edge.source].append(edge.target)

    ready: deque[str] = deque(point_id for point_id in ids if indegree[point_id] == 0)
    order: list[str] = []
    while ready:
        current = ready.popleft()
        order.append(current)
        for target in outgoing[current]:
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)

    if len(order) != len(ids):
        raise ContentError("知识图谱存在先修环，无法确定固定推进顺序")
    return order


def select_knowledge_point(
    graph: KnowledgeGraph, completed: frozenset[str]
) -> KnowledgePointNode | None:
    """沿固定顺序取第一个尚未练完的知识点；全部练完返回 None。"""
    by_id: dict[str, KnowledgePointNode] = {point.id: point for point in graph.knowledge_points}
    for point_id in knowledge_point_order(graph):
        if point_id not in completed:
            return by_id[point_id]
    return None
