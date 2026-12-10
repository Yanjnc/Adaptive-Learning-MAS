"""出题智能体的 HTTP 行为：变式题进入练习流、坏输出重试、重试耗尽降级为例题变形。

LLM 调用全部由脚本化假 provider 驱动；在 provider 缝隙边界断言调用次数与
提示内容，在 HTTP 缝隙断言学习者看到的题、反馈与落库快照。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from independent_answers import solve_stem

from app.config import load_config
from app.generated import get_generated
from app.main import create_app
from app.models import Difficulty
from app.providers import LLMTimeoutError
from app.providers.fake import ScriptedProvider

HEADERS = {"X-Learner-Id": "learner-a"}
VALID = json.dumps({"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 7"}, ensure_ascii=False)
WRONG_ANSWER = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 8, "solution": "2 + 5 = 8"}, ensure_ascii=False
)


@pytest.fixture(autouse=True)
def _default_config() -> Iterator[None]:
    """每张测试都从默认配置起跑，避免别的测试留下的配置缓存串味。"""
    load_config.cache_clear()
    yield
    load_config.cache_clear()


def test_generated_question_is_presented_and_snapshotted(db_path: Path) -> None:
    """练习流拿到的是生成的变式题；作答后题目快照照旧落库，提交时命中缓存不再生成。"""
    provider = ScriptedProvider([VALID])

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()
        assert question == {
            "id": "gen:add-within-10:medium:0",
            "knowledge_point": {"id": "add-within-10", "name": "10以内加法"},
            "stem": "2 + 5 = ?",
            "difficulty": "medium",
            "degraded": False,
        }
        assert len(provider.calls) == 1

        feedback = client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": "7"}
        )
        assert feedback.json() == {"correct": True, "solution": "2 + 5 = 7"}
        assert len(provider.calls) == 1  # 提交判分时重算 current_question，命中缓存

        records = client.get("/api/answers", headers=HEADERS).json()

    assert len(records) == 1
    assert records[0]["question_id"] == "gen:add-within-10:medium:0"
    assert records[0]["question_stem"] == "2 + 5 = ?"
    assert records[0]["answer"] == "7"
    assert records[0]["correct"] is True


def test_prompt_carries_point_example_and_reference_question(db_path: Path) -> None:
    """在 provider 缝隙边界断言提示：知识点、档位、例题与该档参考题都在。"""
    provider = ScriptedProvider([VALID])

    with TestClient(create_app(provider=provider)) as client:
        client.get("/api/question", headers=HEADERS)

    request = provider.calls[0]
    # 断言提示口径的关键约束，而不是复述被测常量——常量对常量测不出回归。
    assert "人教版" in request.system
    assert "变式题" in request.system
    assert "JSON" in request.system
    assert "知识点: add-within-10" in request.user
    assert "知识点名称: 10以内加法" in request.user
    assert "难度: medium" in request.user
    assert "例题: 2 + 3 = ?" in request.user
    assert "例题讲解: 先记住 2" in request.user
    assert "该档参考题: 3 + 4 = ?" in request.user


@pytest.mark.parametrize(
    "bad_output",
    [
        WRONG_ANSWER,  # 算式错：2 + 5 不是 8
        json.dumps({"stem": "12 + 5 = ?", "answer": 17, "solution": "12 + 5 = 17"}),  # 数值越界
        json.dumps(
            {"stem": "1 + 2 + 3 = ?", "answer": 6, "solution": "1 + 2 = 3，3 + 3 = 6"}
        ),  # 档位不符（中档只收两项）
        json.dumps({"stem": "2 + 5 = ?", "answer": "7", "solution": "2 + 5 = 7"}),  # 答案不是整数
        "不是 JSON",  # 非 JSON
    ],
)
def test_invalid_output_is_rejected_and_retried(db_path: Path, bad_output: str) -> None:
    """坏输出被校验门拒绝，下一次尝试拿到合法题后才进入练习流。"""
    provider = ScriptedProvider([bad_output, VALID])

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["stem"] == "2 + 5 = ?"
    assert len(provider.calls) == 2


def test_provider_error_counts_as_a_failed_attempt(db_path: Path) -> None:
    """provider 抛结构化错误也算一次失败，重试后仍可成功出题。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时"), VALID])

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["stem"] == "2 + 5 = ?"
    assert len(provider.calls) == 2


def test_exhausted_retries_degrade_to_an_example_variant(db_path: Path) -> None:
    """连续失败到尝试上限：降级为例题变形，学习者仍能拿到并答对一道合法题。"""
    provider = ScriptedProvider([WRONG_ANSWER, WRONG_ANSWER, WRONG_ANSWER])

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)
        assert response.status_code == 200
        question = response.json()
        assert question["stem"] != "2 + 3 = ?"
        feedback = client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": question["id"], "answer": str(solve_stem(question["stem"]))},
        )

    assert feedback.json()["correct"] is True
    # 降级题同样带步骤：答对即公布，不因 provider 不可用就空着。
    assert feedback.json()["solution"]
    assert len(provider.calls) == 3
    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    assert stored is not None
    assert stored.source == "fallback"


def test_attempt_budget_comes_from_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db_path: Path
) -> None:
    """尝试次数集中配置：配成 1 时坏输出只调用一次 provider 就降级。"""
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "mastery_window_size": 3,
                "mastery_threshold": 0.8,
                "neutral_prior_mastery": 0.5,
                "correct_streak_to_raise_difficulty": 2,
                "wrong_streak_to_lower_difficulty": 1,
                "question_generation_attempts": 1,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ADAPTIVE_MATH_CONFIG", str(config))
    load_config.cache_clear()

    provider = ScriptedProvider([WRONG_ANSWER])
    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["stem"] != "2 + 3 = ?"
    assert len(provider.calls) == 1
    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    assert stored is not None
    assert stored.source == "fallback"


def test_generated_question_is_cached_per_slot_not_per_learner(db_path: Path) -> None:
    """缓存的是内容而非学习者状态：同一出题位两个学习者拿到同一道题，只生成一次。"""
    provider = ScriptedProvider([VALID])

    with TestClient(create_app(provider=provider)) as client:
        first = client.get("/api/question", headers={"X-Learner-Id": "learner-a"}).json()
        second = client.get("/api/question", headers={"X-Learner-Id": "learner-b"}).json()

    assert first == second
    assert len(provider.calls) == 1


def test_markdown_code_fence_is_tolerated(db_path: Path) -> None:
    """模型偶尔用 ```json 围栏包住结果，解析层容忍这一种包装。"""
    provider = ScriptedProvider([f"```json\n{VALID}\n```"])

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["stem"] == "2 + 5 = ?"


def test_missing_api_key_degrades_to_an_example_variant(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没配 key 时不构造会发请求的 provider：取题降级为例题变形，应用照常启动。"""
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    with TestClient(create_app()) as client:
        response = client.get("/api/question", headers=HEADERS)
        graph = client.get("/api/knowledge-graph")

    assert response.status_code == 200
    assert response.json()["stem"] != "2 + 3 = ?"
    assert graph.status_code == 200
    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    assert stored is not None
    assert stored.source == "fallback"
