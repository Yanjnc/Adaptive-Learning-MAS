"""知识图谱内容骨架：结构校验与路径规划选点。

图谱以知识点为节点、先修依赖为边；解析时拒绝坏引用、成环、字段缺失，
保证路径规划按掌握度选点时每个知识点都有可讲的例题与可练的题。
"""

from __future__ import annotations

from collections import deque
from collections.abc import Collection, Mapping

from pydantic import BaseModel, ValidationError

from app.models import Difficulty, KnowledgePoint, Question
from app.question_validation import DifficultyBand


class ContentError(ValueError):
    """内容骨架不合法：加载阶段即失败，不把坏数据交给学习者。"""


class Example(BaseModel):
    """例题：练习前给学习者看的高质量讲解用题。"""

    id: str
    stem: str
    explanation: str


class PracticeQuestion(BaseModel):
    """知识点下的练习题骨架：带难度档，答案只在后端流转。"""

    id: str
    stem: str
    answer: int
    difficulty: Difficulty


class KnowledgePointNode(BaseModel):
    """图谱节点：一个知识点及其例题、各难度档的练习题与数值档。"""

    id: str
    name: str
    example: Example
    questions: list[PracticeQuestion]
    difficulty_bands: dict[Difficulty, DifficultyBand]

    def question_at(self, difficulty: Difficulty, index: int) -> Question:
        """按难度档取该知识点的练习题；序号在档内循环，避免内容不够时越界。

        加载校验保证每一档都有题，所以这里总能取到。
        """
        of_tier = [question for question in self.questions if question.difficulty is difficulty]
        practice = of_tier[index % len(of_tier)]
        return Question(
            id=practice.id,
            knowledge_point=KnowledgePoint(id=self.id, name=self.name),
            stem=practice.stem,
            answer=practice.answer,
            difficulty=practice.difficulty,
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
    if not ids:
        raise ContentError("知识图谱至少要有一个知识点")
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
        for difficulty in Difficulty:
            if not any(question.difficulty is difficulty for question in point.questions):
                raise ContentError(f"知识点 {point.id} 缺少 {difficulty} 难度档的练习题")
            if difficulty not in point.difficulty_bands:
                raise ContentError(
                    f"知识点 {point.id} 缺少 {difficulty} 难度档的数值档 difficulty_bands"
                )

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
    graph: KnowledgeGraph,
    mastery: Mapping[str, float],
    threshold: float,
    *,
    review_due: Collection[str] = (),
    retention: Mapping[str, float | None] | None = None,
) -> KnowledgePointNode | None:
    """路径规划：在知识图谱上选下一个要练的知识点（spec 学习循环·规划）。

    候选 = 先修全部达标（掌握度 ≥ 阈值）且自身未达标的知识点。到期复习点优先：
    曾经达标、按遗忘曲线衰减后掌握度跌破阈值（学情分析标出 ``review_due``）的
    知识点，只要先修全部达标，就先于按先修顺序推进的新知识点选中；多个到期点
    按记忆保持率从低到高（遗忘最多优先），相同保持率按固定拓扑顺序，结果确定。
    没有到期点时按拓扑序取第一个——同层多个未达标点按内容顺序确定性选点，
    孤立节点没有先修、随时可选。掌握度缺失按未达标处理；全部达标返回 None。
    """
    by_id: dict[str, KnowledgePointNode] = {point.id: point for point in graph.knowledge_points}
    order = knowledge_point_order(graph)
    position = {point_id: index for index, point_id in enumerate(order)}
    mastered = {point_id for point_id, value in mastery.items() if value >= threshold}
    prerequisites: dict[str, set[str]] = {point.id: set() for point in graph.knowledge_points}
    for edge in graph.edges:
        prerequisites[edge.target].add(edge.source)

    def selectable(point_id: str) -> bool:
        return point_id not in mastered and prerequisites[point_id] <= mastered

    due = sorted(
        (point_id for point_id in review_due if point_id in by_id and selectable(point_id)),
        key=lambda point_id: (
            _retention_or_one(retention, point_id),
            position[point_id],
        ),
    )
    if due:
        return by_id[due[0]]

    for point_id in order:
        if selectable(point_id):
            return by_id[point_id]
    return None


def _retention_or_one(retention: Mapping[str, float | None] | None, point_id: str) -> float:
    """取记忆保持率排序键；缺失按 1（未遗忘）处理，不影响确定性。"""
    if retention is None:
        return 1.0
    value = retention.get(point_id)
    return 1.0 if value is None else value
