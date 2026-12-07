"""内容骨架经 HTTP 加载与消费：知识图谱可查、例题讲解在练习前可见。"""

from fastapi.testclient import TestClient

from app.content import load_knowledge_graph
from app.models import Difficulty
from app.question_validation import validate_question

LEARNER_HEADERS = {"X-Learner-Id": "learner-a"}


def test_knowledge_graph_is_loadable_over_http(client: TestClient) -> None:
    """人工整理的“20以内加减法”图谱可加载：8–12 个知识点、先修边、配套例题。"""
    response = client.get("/api/knowledge-graph")

    assert response.status_code == 200
    graph = response.json()
    points = graph["knowledge_points"]
    assert 8 <= len(points) <= 12
    assert all(point["example"]["explanation"] for point in points)
    assert all(point["example"]["stem"] for point in points)

    ids = {point["id"] for point in points}
    assert len(ids) == len(points)
    assert graph["edges"]
    assert all(edge["source"] in ids and edge["target"] in ids for edge in graph["edges"])
    assert all(edge["source"] != edge["target"] for edge in graph["edges"])


def test_example_explanation_is_visible_before_practice(client: TestClient) -> None:
    """当前知识点的例题讲解在练习前就能取到，学习者先看懂再练。"""
    response = client.get("/api/example", headers=LEARNER_HEADERS)

    assert response.status_code == 200
    example = response.json()
    assert example["knowledge_point"] == {"id": "add-within-10", "name": "10以内加法"}
    assert example["stem"]
    assert example["explanation"]


def test_knowledge_graph_endpoint_does_not_require_learner_id(client: TestClient) -> None:
    """图谱是公共内容，不依赖匿名学习者 ID。"""
    assert client.get("/api/knowledge-graph").status_code == 200


def test_reference_questions_fit_their_difficulty_band() -> None:
    """每个知识点的三道参考题都必须通过自己那一档的校验门。

    这是数值档的护栏：band 不许乱填，否则参考题自己都过不了校验门，
    出题 prompt 给出的「该档参考题」就成了反例。
    """
    graph = load_knowledge_graph()
    checked = 0

    for point in graph.knowledge_points:
        for difficulty in Difficulty:
            question = point.question_at(difficulty, 0)
            validate_question(question.stem, question.answer, point.difficulty_bands[difficulty])
            checked += 1

    assert checked == len(graph.knowledge_points) * len(Difficulty)
