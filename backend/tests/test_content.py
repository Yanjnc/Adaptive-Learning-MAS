"""内容骨架经 HTTP 加载与消费：知识图谱可查、例题讲解在练习前可见。"""

from fastapi.testclient import TestClient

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
