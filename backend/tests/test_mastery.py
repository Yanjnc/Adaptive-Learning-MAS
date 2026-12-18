"""掌握度的外部行为：作答后按滑动窗口正确率更新，进度端点可见（主缝隙）。

学情分析在 MVP 里由 mastery 模块实现：每次作答后更新该知识点的掌握度，
学习循环流程保持 02 的固定顺序不变。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import Learner
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient

from app.config import load_config
from app.main import create_app

LEARNER_A_HEADERS = {"X-Learner-Id": "learner-a"}
LEARNER_B_HEADERS = {"X-Learner-Id": "learner-b"}


@pytest.fixture
def sliding_learner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: ReferenceVariantProvider
) -> Iterator[Learner]:
    """显式切到滑动窗口对比基线的学习者：验证旧算法仍可配置启用。"""
    config = tmp_path / "sliding-config.json"
    config.write_text(
        json.dumps(
            {
                "mastery_algorithm": "sliding_window",
                "mastery_window_size": 3,
                "mastery_threshold": 0.8,
                "neutral_prior_mastery": 0.5,
                "correct_streak_to_raise_difficulty": 2,
                "wrong_streak_to_lower_difficulty": 1,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ADAPTIVE_MATH_CONFIG", str(config))
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(tmp_path / "sliding.sqlite3"))
    load_config.cache_clear()
    try:
        with TestClient(create_app(provider=provider)) as client:
            yield Learner(client, provider)
    finally:
        load_config.cache_clear()


def mastery_by_point(client: TestClient, headers: dict[str, str]) -> dict[str, float | None]:
    """把进度端点里的掌握度列表整理成 {知识点 ID: 掌握度}，便于断言。"""
    payload = client.get("/api/progress", headers=headers).json()
    return {entry["knowledge_point"]["id"]: entry["mastery"] for entry in payload["mastery"]}


def test_progress_shows_mastery_after_answer(learner: Learner) -> None:
    """默认 ELO：答对一题后给出高于先验的估计（未到达标线），没练过的知识点没有估计。"""
    learner.answer_correctly(LEARNER_A_HEADERS)

    mastery = learner.mastery(LEARNER_A_HEADERS)

    entries = learner.progress(LEARNER_A_HEADERS)["mastery"]
    point_ids = [entry["knowledge_point"]["id"] for entry in entries]
    assert list(mastery) == point_ids  # 展示顺序与知识图谱一致
    assert mastery["add-within-10"] == pytest.approx(0.6763, abs=1e-3)
    assert mastery["subtract-within-10"] is None
    assert len(mastery) == len(point_ids)


def test_mastery_shows_real_accuracy_once_the_window_is_full(sliding_learner: Learner) -> None:
    """滑动窗口基线：练满窗口（N=3）后，掌握度就是这三题的正确率，不再是先验。"""
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)
    sliding_learner.answer_wrongly(LEARNER_A_HEADERS)

    assert sliding_learner.mastery(LEARNER_A_HEADERS)["add-within-10"] == pytest.approx(2 / 3)


def test_mastery_reflects_wrong_answers(sliding_learner: Learner) -> None:
    """滑动窗口基线：窗口含错题时一错两对，掌握度是三分之二，而不是全对。"""
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)
    sliding_learner.answer_wrongly(LEARNER_A_HEADERS)
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)

    mastery = sliding_learner.mastery(LEARNER_A_HEADERS)

    assert mastery["add-within-10"] == pytest.approx(2 / 3)


def test_mastery_is_isolated_per_learner(learner: Learner) -> None:
    """两个匿名学习者各练各的，掌握度按 ID 隔离。"""
    for _ in range(3):
        learner.answer_correctly(LEARNER_A_HEADERS)
        learner.answer_wrongly(LEARNER_B_HEADERS)

    a_mastery = learner.mastery(LEARNER_A_HEADERS)
    b_mastery = learner.mastery(LEARNER_B_HEADERS)

    a_value = a_mastery["add-within-10"]
    b_value = b_mastery["add-within-10"]
    assert a_value is not None and a_value >= 0.8
    assert b_value is not None and b_value < 0.8


def test_window_size_comes_from_config_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: ReferenceVariantProvider
) -> None:
    """改配置不改代码：窗口 N 配成 1 时只看最近一题，答对一题就满分、答错一题就零分。"""
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "mastery_algorithm": "sliding_window",
                "mastery_window_size": 1,
                "mastery_threshold": 0.8,
                "neutral_prior_mastery": 0.5,
                "correct_streak_to_raise_difficulty": 2,
                "wrong_streak_to_lower_difficulty": 1,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ADAPTIVE_MATH_CONFIG", str(config))
    load_config.cache_clear()
    try:
        db = tmp_path / "learning.sqlite3"
        monkeypatch.setenv("ADAPTIVE_MATH_DB", str(db))
        with TestClient(create_app(provider=provider)) as client:
            tuned = Learner(client, provider)
            # 答错一题：窗口只装这一题，立即 0 分（窗口 N=3 时练不满，还不会有估计）。
            tuned.answer_wrongly(LEARNER_A_HEADERS)
            assert mastery_by_point(client, LEARNER_A_HEADERS)["add-within-10"] == 0.0

            # 再答对一题：旧错题被挤出窗口，回到满分。
            tuned.answer_correctly(LEARNER_A_HEADERS)
            mastery = mastery_by_point(client, LEARNER_A_HEADERS)
    finally:
        load_config.cache_clear()

    assert mastery["add-within-10"] == 1.0


def test_mastery_only_counts_the_recent_window(sliding_learner: Learner) -> None:
    """滑动窗口基线：练完全图后继续作答，掌握度只看最近 N 题，不是全部历史。"""
    for _ in sliding_learner.progress(LEARNER_A_HEADERS)["mastery"]:
        for _ in range(3):
            sliding_learner.answer_correctly(LEARNER_A_HEADERS)

    # 练完后停在最后一个知识点；继续作答对、错、对，最近 3 题是对错对。
    last_point = sliding_learner.progress(LEARNER_A_HEADERS)["knowledge_point"]["id"]
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)
    sliding_learner.answer_wrongly(LEARNER_A_HEADERS)
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)

    assert sliding_learner.mastery(LEARNER_A_HEADERS)[last_point] == pytest.approx(2 / 3)


def test_mastery_is_persisted_and_seen_after_reopen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: ReferenceVariantProvider
) -> None:
    """掌握度落 SQLite：关掉再打开，凭同一个匿名 ID 仍能看到。"""
    db = tmp_path / "learning.sqlite3"
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(db))

    with TestClient(create_app(provider=provider)) as first_session:
        first_session_learner = Learner(first_session, provider)
        for _ in range(3):
            first_session_learner.answer_correctly(LEARNER_A_HEADERS)

    with TestClient(create_app(provider=provider)) as reopened:
        returned = Learner(reopened, provider)
        persisted = returned.mastery(LEARNER_A_HEADERS)["add-within-10"]
        assert persisted is not None and persisted >= 0.8


def test_progress_exposes_the_estimation_terms(sliding_learner: Learner) -> None:
    """滑动窗口口径随行下发（#13 D1）：先验、阈值、窗口、逐条作答，前端不再写死。

    没练过时 mastery 为 null，sample_sufficient=False；练满窗口后掌握度换成
    窗口正确率，recent_attempts 逐条给出（题目 ID、对错、时间，旧→新）。
    """
    entry = sliding_learner.progress(LEARNER_A_HEADERS)["mastery"][0]
    assert entry["mastery"] is None  # 没练过没有估计：不冒充先验
    assert entry["prior"] == 0.5
    assert entry["threshold"] == 0.8
    assert entry["window_size"] == 3
    assert entry["sample_sufficient"] is False
    assert entry["recent_attempts"] == []

    sliding_learner.answer_correctly(LEARNER_A_HEADERS)

    entry = sliding_learner.progress(LEARNER_A_HEADERS)["mastery"][0]
    assert entry["mastery"] == entry["prior"] == 0.5  # 窗口没练满：按中性先验估计
    assert entry["sample_sufficient"] is False
    assert [attempt["correct"] for attempt in entry["recent_attempts"]] == [True]  # 旧→新

    sliding_learner.answer_correctly(LEARNER_A_HEADERS)
    sliding_learner.answer_wrongly(LEARNER_A_HEADERS)

    entry = sliding_learner.progress(LEARNER_A_HEADERS)["mastery"][0]
    assert entry["mastery"] == pytest.approx(2 / 3)  # 练满窗口，不再是先验
    assert entry["sample_sufficient"] is True
    attempts = entry["recent_attempts"]
    assert [attempt["question_id"] for attempt in attempts] == [
        "gen:add-within-10:medium:0",
        "gen:add-within-10:medium:1",
        # 连对两题升档：第三题出现在 high 档的出题位 0。
        "gen:add-within-10:high:0",
    ]
    assert [attempt["correct"] for attempt in attempts] == [True, True, False]  # 旧→新
    assert all(attempt["ts"] for attempt in attempts)


def test_recent_attempts_slide_with_the_window(sliding_learner: Learner) -> None:
    """recent_attempts 与滑动窗口同步：第四题进来，最早一题被挤出。"""
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)
    sliding_learner.answer_wrongly(LEARNER_A_HEADERS)
    sliding_learner.answer_correctly(LEARNER_A_HEADERS)

    attempts = sliding_learner.progress(LEARNER_A_HEADERS)["mastery"][0]["recent_attempts"]

    assert [attempt["correct"] for attempt in attempts] == [True, False, True]


def test_progress_exposes_elo_algorithm_semantics(learner: Learner) -> None:
    """默认 ELO 口径随行下发：算法名、ELO 参数、能力评分与保持率，窗口字段为空。"""
    progress = learner.progress(LEARNER_A_HEADERS)
    model = progress["mastery_model"]
    assert model["algorithm"] == "elo"
    assert model["window_size"] is None
    assert model["threshold"] == 0.8
    assert model["prior"] == 0.5
    assert model["elo"] == {
        "k_factor": 64,
        "rating_scale": 100,
        "initial_rating": 1000,
        "reference_rating": 1000,
        "half_life_days": 7,
        "difficulty_ratings": {"low": 900, "medium": 1000, "high": 1100},
    }

    entry = progress["mastery"][0]
    assert entry["window_size"] is None
    assert entry["sample_sufficient"] is False
    assert entry["rating"] is None
    assert entry["retention"] is None

    learner.answer_correctly(LEARNER_A_HEADERS)
    entry = learner.progress(LEARNER_A_HEADERS)["mastery"][0]
    assert entry["sample_sufficient"] is True
    assert entry["mastery"] == pytest.approx(0.6763, abs=1e-3)
    assert entry["rating"] == pytest.approx(1032.0)
    assert entry["retention"] == pytest.approx(1.0, abs=1e-3)
    assert [attempt["correct"] for attempt in entry["recent_attempts"]] == [True]


def test_elo_recent_attempts_keep_full_history(learner: Learner) -> None:
    """ELO 不按旧窗口截断作答历史：同一知识点答四题，四条都在 recent_attempts 里。"""
    learner.answer_correctly(LEARNER_A_HEADERS)
    for _ in range(3):
        learner.answer_wrongly(LEARNER_A_HEADERS)

    attempts = learner.progress(LEARNER_A_HEADERS)["mastery"][0]["recent_attempts"]

    assert [attempt["correct"] for attempt in attempts] == [True, False, False, False]


def test_progress_model_reports_sliding_window_when_selected(sliding_learner: Learner) -> None:
    """切到滑动窗口基线时，进度响应如实报告算法名、窗口大小且不下发 ELO 参数。"""
    model = sliding_learner.progress(LEARNER_A_HEADERS)["mastery_model"]

    assert model["algorithm"] == "sliding_window"
    assert model["window_size"] == 3
    assert model["elo"] is None
