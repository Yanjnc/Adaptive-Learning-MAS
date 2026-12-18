"""模拟学生：配置生效、离线 provider 可注入且不依赖真实 API。"""

from __future__ import annotations

import json

import pytest

from app.content import load_knowledge_graph
from app.models import Difficulty, KnowledgePoint, Question
from app.providers import LLMRequest
from app.providers.fake import ScriptedProvider
from app.providers.offline import OfflineProvider
from app.question_generation import QuestionGenerator
from app.simulated_student import ErrorPattern, SimulatedStudent, SimulatedStudentConfig


def _question(stem: str = "4 + 3 = ?", answer: int = 7) -> Question:
    return Question(
        id="gen:add-within-10:medium:0",
        knowledge_point=KnowledgePoint(id="add-within-10", name="10以内加法"),
        stem=stem,
        answer=answer,
        difficulty=Difficulty.MEDIUM,
    )


def test_simulated_student_prompts_llm_with_config_and_question() -> None:
    """模拟学生经 LLM provider 作答，提示里带水平、错误模式、种子与题目。"""
    provider = ScriptedProvider(["7"])
    student = SimulatedStudent(
        provider,
        SimulatedStudentConfig(level=0.6, error_pattern=ErrorPattern.PERIODIC, seed=7),
    )

    answer = student.answer(_question(), attempt_index=3)

    assert answer == "7"
    request = provider.calls[0]
    assert request.agent == "simulated_student"
    assert "水平: 0.60" in request.user
    assert "错误模式: periodic" in request.user
    assert "作答序号: 3" in request.user
    assert "随机种子: 7" in request.user
    assert "知识点: add-within-10" in request.user
    assert "难度: medium" in request.user
    assert "题目: 4 + 3 = ?" in request.user


def test_simulated_student_parses_integer_from_llm_text() -> None:
    """真实 LLM 可能回「答案是 7」：从回复中取出整数作答。"""
    provider = ScriptedProvider(["答案是 7"])
    student = SimulatedStudent(
        provider,
        SimulatedStudentConfig(level=1.0, error_pattern=ErrorPattern.NONE, seed=1),
    )

    assert student.answer(_question(), attempt_index=0) == "7"


def _answers(
    level: float, pattern: ErrorPattern, attempts: list[int], *, seed: int = 42
) -> list[str]:
    provider = OfflineProvider()
    student = SimulatedStudent(
        provider,
        SimulatedStudentConfig(level=level, error_pattern=pattern, seed=seed),
    )
    question = _question()
    return [student.answer(question, attempt_index) for attempt_index in attempts]


def test_error_pattern_none_and_always_wrong_are_opposite_baselines() -> None:
    attempts = list(range(6))
    assert _answers(0.2, ErrorPattern.NONE, attempts) == ["7"] * 6
    assert _answers(1.0, ErrorPattern.ALWAYS_WRONG, attempts) == ["8"] * 6


def test_periodic_error_pattern_follows_level_interval() -> None:
    """周期粗心：水平 0.5 每 2 题错一题，确定性可复算。"""
    assert _answers(0.5, ErrorPattern.PERIODIC, [0, 1, 2, 3]) == ["7", "8", "7", "8"]
    assert _answers(1.0, ErrorPattern.PERIODIC, [0, 1, 2, 3]) == ["7", "7", "7", "7"]


def test_random_error_pattern_uses_seed_and_level() -> None:
    """随机失误由种子决定且可复现；水平 0 全错、水平 1 全对。"""
    attempts = list(range(20))
    first = _answers(0.5, ErrorPattern.RANDOM, attempts, seed=42)
    second = _answers(0.5, ErrorPattern.RANDOM, attempts, seed=42)

    assert first == second
    assert set(first) == {"7", "8"}
    assert _answers(0.0, ErrorPattern.RANDOM, attempts, seed=42) == ["8"] * 20
    assert _answers(1.0, ErrorPattern.RANDOM, attempts, seed=42) == ["7"] * 20


def test_offline_provider_question_generation_passes_validation_gate() -> None:
    """离线 provider 出题返回过校验门的题，且不同出题位会换题。"""
    provider = OfflineProvider()
    point = next(p for p in load_knowledge_graph().knowledge_points if p.id == "add-within-10")
    generator = QuestionGenerator(provider, max_attempts=1)

    draft_a = generator.generate(point, Difficulty.MEDIUM)
    draft_b = generator.generate(point, Difficulty.MEDIUM)

    assert draft_a.stem != point.example.stem
    assert draft_a.stem != draft_b.stem
    raw = provider.complete(
        LLMRequest(
            system="出题",
            user="知识点: add-within-10\n难度: medium",
            agent="question_gen",
        )
    )
    payload = json.loads(raw)
    assert set(payload) == {"stem", "answer", "solution"}


@pytest.mark.parametrize("pattern", [ErrorPattern.NONE, ErrorPattern.ALWAYS_WRONG])
def test_offline_provider_is_available_without_network(pattern: ErrorPattern) -> None:
    """离线运行不依赖真实 DeepSeek API。"""
    assert _answers(0.8, pattern, [0]) in (["7"], ["8"])
