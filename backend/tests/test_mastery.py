"""掌握度的外部行为：作答后按滑动窗口正确率更新，进度端点可见（主缝隙）。

学情分析在 MVP 里由 mastery 模块实现：每次作答后更新该知识点的掌握度，
学习循环流程保持 02 的固定顺序不变。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import Learner
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient

from app.config import load_config
from app.main import create_app

LEARNER_A_HEADERS = {"X-Learner-Id": "learner-a"}
LEARNER_B_HEADERS = {"X-Learner-Id": "learner-b"}


def mastery_by_point(client: TestClient, headers: dict[str, str]) -> dict[str, float | None]:
    """把进度端点里的掌握度列表整理成 {知识点 ID: 掌握度}，便于断言。"""
    payload = client.get("/api/progress", headers=headers).json()
    return {entry["knowledge_point"]["id"]: entry["mastery"] for entry in payload["mastery"]}


def test_progress_shows_mastery_after_answer(learner: Learner) -> None:
    """答对一题还不足以估计水平：掌握度仍是中性先验，没练过的知识点没有估计。"""
    learner.answer_correctly(LEARNER_A_HEADERS)

    mastery = learner.mastery(LEARNER_A_HEADERS)

    entries = learner.progress(LEARNER_A_HEADERS)["mastery"]
    point_ids = [entry["knowledge_point"]["id"] for entry in entries]
    assert list(mastery) == point_ids  # 展示顺序与知识图谱一致
    assert mastery["add-within-10"] == 0.5  # 窗口没练满，按中性先验估计
    assert mastery["subtract-within-10"] is None
    assert len(mastery) == len(point_ids)


def test_mastery_shows_real_accuracy_once_the_window_is_full(learner: Learner) -> None:
    """练满滑动窗口（N=3）后，掌握度就是这三题的正确率，不再是先验。"""
    learner.answer_correctly(LEARNER_A_HEADERS)
    learner.answer_correctly(LEARNER_A_HEADERS)
    learner.answer_wrongly(LEARNER_A_HEADERS)

    assert learner.mastery(LEARNER_A_HEADERS)["add-within-10"] == pytest.approx(2 / 3)


def test_mastery_reflects_wrong_answers(learner: Learner) -> None:
    """窗口含错题：练满三题后一错两对，掌握度是三分之二，而不是全对。"""
    learner.answer_correctly(LEARNER_A_HEADERS)
    learner.answer_wrongly(LEARNER_A_HEADERS)
    learner.answer_correctly(LEARNER_A_HEADERS)

    mastery = learner.mastery(LEARNER_A_HEADERS)

    assert mastery["add-within-10"] == pytest.approx(2 / 3)


def test_mastery_is_isolated_per_learner(learner: Learner) -> None:
    """两个匿名学习者各练各的，掌握度按 ID 隔离。"""
    for _ in range(3):
        learner.answer_correctly(LEARNER_A_HEADERS)
        learner.answer_wrongly(LEARNER_B_HEADERS)

    a_mastery = learner.mastery(LEARNER_A_HEADERS)
    b_mastery = learner.mastery(LEARNER_B_HEADERS)

    assert a_mastery["add-within-10"] == 1.0
    assert b_mastery["add-within-10"] == 0.0


def test_window_size_comes_from_config_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: ReferenceVariantProvider
) -> None:
    """改配置不改代码：窗口 N 配成 1 时只看最近一题，答对一题就满分、答错一题就零分。"""
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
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


def test_mastery_only_counts_the_recent_window(learner: Learner) -> None:
    """窗口滑动（默认配置）：练完全图后继续作答，掌握度只看最近 N 题，不是全部历史。"""
    for _ in learner.progress(LEARNER_A_HEADERS)["mastery"]:
        for _ in range(3):
            learner.answer_correctly(LEARNER_A_HEADERS)

    # 练完后停在最后一个知识点；继续作答对、错、对，最近 3 题是对错对。
    learner.answer_correctly(LEARNER_A_HEADERS)
    learner.answer_wrongly(LEARNER_A_HEADERS)
    learner.answer_correctly(LEARNER_A_HEADERS)

    assert learner.mastery(LEARNER_A_HEADERS)["mixed-within-20"] == pytest.approx(2 / 3)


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
        assert returned.mastery(LEARNER_A_HEADERS)["add-within-10"] == 1.0
