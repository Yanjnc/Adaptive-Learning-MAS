"""出题链路降级：provider 故障注入下端到端行为可验证。

假 provider 按脚本注入超时/坏输出，测试只经 HTTP 观察学习者看到的题与反馈；
降级题的答案由测试自带的独立算术算出，不复用后端校验门或降级实现。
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
from app.question_generation import QuestionGenerationError

HEADERS = {"X-Learner-Id": "learner-a"}
VALID = json.dumps({"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 7"}, ensure_ascii=False)
WRONG_ANSWER = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 8, "solution": "2 + 5 = 8"}, ensure_ascii=False
)
EXAMPLE = "2 + 3 = ?"


@pytest.fixture(autouse=True)
def _default_config() -> Iterator[None]:
    """每张测试都从默认配置起跑，避免别的测试留下的配置缓存串味。"""
    load_config.cache_clear()
    yield
    load_config.cache_clear()


def test_timeout_exhausts_retries_then_degrades_to_a_valid_question(db_path: Path) -> None:
    """provider 一直超时：取题回 200 且降级题能按测试独立算出的答案答对。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3)

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)
        assert response.status_code == 200
        question = response.json()
        assert question["stem"] != EXAMPLE
        answer = solve_stem(question["stem"])
        feedback = client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": question["id"], "answer": str(answer)},
        )

    assert feedback.json()["correct"] is True
    assert feedback.json()["solution"]  # 降级题也带步骤，答对即公布
    assert len(provider.calls) == 3
    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    assert stored is not None
    assert stored.source == "fallback"


@pytest.mark.parametrize("bad_output", [WRONG_ANSWER, "不是 JSON"])
def test_bad_output_exhausts_retries_then_degrades(db_path: Path, bad_output: str) -> None:
    """连续坏输出（算式错/非 JSON）耗尽重试后同样降级，学习循环不中断。"""
    provider = ScriptedProvider([bad_output] * 3)

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)
        assert response.status_code == 200
        question = response.json()
        assert question["stem"] != EXAMPLE
        feedback = client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": question["id"], "answer": str(solve_stem(question["stem"]))},
        )

    assert feedback.json()["correct"] is True
    assert feedback.json()["solution"]  # 降级题也带步骤，答对即公布
    assert len(provider.calls) == 3


def test_fallback_is_cached_for_the_same_slot(db_path: Path) -> None:
    """同一出题位重复取题返回同一道降级题：缓存生效，判分不会错位。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3)

    with TestClient(create_app(provider=provider)) as client:
        first = client.get("/api/question", headers=HEADERS).json()
        second = client.get("/api/question", headers=HEADERS).json()

    assert first == second
    assert len(provider.calls) == 3


def test_next_slot_retries_llm_after_a_fallback(db_path: Path) -> None:
    """降级只影响当前出题位：作答推进后下一位重新尝试 LLM 并拿到 LLM 题。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3 + [VALID])

    with TestClient(create_app(provider=provider)) as client:
        first = client.get("/api/question", headers=HEADERS).json()
        client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": first["id"], "answer": str(solve_stem(first["stem"]))},
        )
        second = client.get("/api/question", headers=HEADERS).json()

    assert first["id"] == "gen:add-within-10:medium:0"
    assert second["id"] == "gen:add-within-10:medium:1"
    assert second["stem"] == "2 + 5 = ?"
    assert len(provider.calls) == 4

    fallback = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    llm = get_generated("add-within-10", Difficulty.MEDIUM, 1)
    assert fallback is not None and fallback.source == "fallback"
    assert llm is not None and llm.source == "llm"


def test_consecutive_fallback_questions_are_all_different(db_path: Path) -> None:
    """降级期间连续作答三题，学习者看到的三道题面互不相同。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 9)

    with TestClient(create_app(provider=provider)) as client:
        stems: list[str] = []
        for _ in range(3):
            question = client.get("/api/question", headers=HEADERS).json()
            stems.append(question["stem"])
            client.post(
                "/api/answers",
                headers=HEADERS,
                json={"question_id": question["id"], "answer": str(solve_stem(question["stem"]))},
            )

    assert len(set(stems)) == 3
    assert len(provider.calls) == 9


def test_fallback_question_is_marked_degraded_over_http(db_path: Path) -> None:
    """降级题在对外的题目里带 ``degraded=True``，界面才能如实说明这是备用题。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()

    assert question["degraded"] is True


def test_llm_question_is_not_marked_degraded(db_path: Path) -> None:
    """LLM 正常出题标 ``degraded=False``：标错会让界面平白吓学习者一跳。"""
    provider = ScriptedProvider([VALID])

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()

    assert question["stem"] == "2 + 5 = ?"
    assert question["degraded"] is False


def test_cached_fallback_stays_degraded_and_next_slot_clears_the_flag(db_path: Path) -> None:
    """降级标记跟着缓存里的题走：同一出题位重复取仍是降级，下一位的 LLM 题不带标记。

    与 ``test_fallback_is_cached_for_the_same_slot`` 互补：那条守缓存不重生成，
    这条守「标记也一起被缓存」，否则刷新页面后备用题的说明会凭空消失。
    """
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3 + [VALID])

    with TestClient(create_app(provider=provider)) as client:
        first = client.get("/api/question", headers=HEADERS).json()
        again = client.get("/api/question", headers=HEADERS).json()
        client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": first["id"], "answer": str(solve_stem(first["stem"]))},
        )
        second = client.get("/api/question", headers=HEADERS).json()

    assert first["degraded"] is True
    assert again["degraded"] is True
    assert second["degraded"] is False


def test_degradation_failure_is_still_a_503_not_a_500(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """连降级都做不出题（内容配置异常）时回 503 与中文原因，不泄露成 500。

    降级本身是最后一道防线，但它是程序化产物、理论上仍可能失败（例题结构
    识别不了、池子为空）。这条守住「失败也失败得干净」的契约。
    """
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3)

    def _cannot_degrade(*_args: object, **_kwargs: object) -> None:
        raise QuestionGenerationError("例题在 medium 档变形不出合法题")

    monkeypatch.setattr("app.coordinator.fallback_draft", _cannot_degrade)

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/question", headers=HEADERS)

    assert response.status_code == 503
    assert "变形不出合法题" in response.json()["detail"]
