"""内容骨架经 HTTP 加载与消费：知识图谱可查、例题讲解在练习前可见。"""

import pytest
from fastapi.testclient import TestClient

from app.content import load_knowledge_graph
from app.models import Difficulty
from app.question_fallback import validate_example_template
from app.question_validation import QuestionInvalid, validate_question

LEARNER_HEADERS = {"X-Learner-Id": "learner-a"}


def test_knowledge_graph_is_loadable_over_http(client: TestClient) -> None:
    """人工整理的图谱可加载：20–30 个知识点、先修边、配套例题。"""
    response = client.get("/api/knowledge-graph")

    assert response.status_code == 200
    graph = response.json()
    points = graph["knowledge_points"]
    assert 20 <= len(points) <= 30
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


def test_high_tier_accepts_three_terms_where_lower_tiers_reject() -> None:
    """档位不是摆设：同一道三项题在低/中档算「档位不符」，在高档才放行。

    这条用例证明校验门真的按被请求的档位取 band，而不是拿一份通用规则糊过去。
    """
    point = next(
        known for known in load_knowledge_graph().knowledge_points if known.id == "add-within-10"
    )
    stem, answer = "1 + 2 + 3 = ?", 6

    for difficulty in (Difficulty.LOW, Difficulty.MEDIUM):
        with pytest.raises(QuestionInvalid, match="档位不符"):
            validate_question(stem, answer, point.difficulty_bands[difficulty])

    validate_question(stem, answer, point.difficulty_bands[Difficulty.HIGH])


def test_expanded_graph_covers_100_within_add_subtract_and_times_tables() -> None:
    """默认图谱覆盖 100 以内加减法与表内乘除法两个范围。"""
    graph = load_knowledge_graph()
    names = [point.name for point in graph.knowledge_points]

    assert any("100以内" in name and "加减" in name for name in names)
    assert any("乘法" in name for name in names)
    assert any("除法" in name for name in names)


def test_every_point_example_is_parseable_by_fallback() -> None:
    """每个知识点的例题都能被降级出题路径解析，新增内容不能只靠 LLM 出题。"""
    for point in load_knowledge_graph().knowledge_points:
        validate_example_template(point.example.stem)


def test_every_baseline_point_passes_the_same_gate_as_imported_packages() -> None:
    """基线 28 个知识点与导入题包走同一校验门：例题可降级、三档齐全、每题过门。"""
    graph = load_knowledge_graph()

    for point in graph.knowledge_points:
        validate_example_template(point.example.stem)
        for difficulty in Difficulty:
            assert difficulty in point.difficulty_bands
            assert any(question.difficulty is difficulty for question in point.questions)
        for question in point.questions:
            validate_question(
                question.stem,
                question.answer,
                point.difficulty_bands[question.difficulty],
            )
