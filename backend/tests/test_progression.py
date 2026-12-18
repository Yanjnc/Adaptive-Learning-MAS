"""协调者学习循环的外部行为：自适应选点、断点续练、难度档升降（主缝隙）。

02 的固定顺序由「诊断→规划」取代：滑动窗口练满 N 题、正确率不低于达标阈值才算
掌握，未达标重练、掌握后沿先修边前进。默认配置窗口 N=3、阈值 0.8——连续答对
3 题才前进；答错正确率就不够，一直重练。

练习阶段按难度档出题：中档起步、连对 2 题升档、答错 1 题降档（阈值集中配置）。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from conftest import Learner
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient

from app.config import load_config
from app.main import create_app

LEARNER_HEADERS = {"X-Learner-Id": "learner-a"}
OTHER_HEADERS = {"X-Learner-Id": "learner-b"}

# 全部答对时规划沿先修边走出的路径（掌握一个才放行下一个）。
ADAPTIVE_PATH = [
    "add-within-10",
    "subtract-within-10",
    "make-ten",
    "add-within-20-no-carry",
    "subtract-within-20-no-borrow",
    "add-within-20-carry",
    "subtract-within-20-borrow",
    "add-subtract-relation",
    "solve-unknown-addend",
    "mixed-within-20",
    "round-ten-add-subtract",
    "two-digit-plus-one-no-carry",
    "two-digit-minus-one-no-borrow",
    "two-digit-plus-one-carry",
    "two-digit-add-two-digit-no-carry",
    "two-digit-minus-one-borrow",
    "two-digit-sub-two-digit-no-borrow",
    "two-digit-add-two-digit-carry",
    "two-digit-sub-two-digit-borrow",
    "add-subtract-within-100",
    "solve-unknown-within-100",
    "multiplication-basic",
    "multiplication-7-9",
    "solve-unknown-factor",
    "division-basic",
    "solve-unknown-dividend",
    "solve-unknown-divisor",
    "mixed-multiply-divide",
]


def current_point(learner: Learner, headers: dict[str, str]) -> str:
    progress = learner.progress(headers)
    point: str = progress["knowledge_point"]["id"]
    return point


def test_new_learner_starts_at_the_entry_point(learner: Learner) -> None:
    """诊断：新学习者不做题组，从图谱入口知识点起步，还没有掌握任何知识点。"""
    progress = learner.progress(LEARNER_HEADERS)

    assert progress["knowledge_point"] == {"id": "add-within-10", "name": "10以内加法"}
    assert progress["mastered_points"] == 0
    assert progress["total_points"] == len(ADAPTIVE_PATH)
    assert progress["completed"] is False
    assert all(entry["mastery"] is None for entry in progress["mastery"])


def test_learner_stays_until_mastery_reaches_threshold(learner: Learner) -> None:
    """未达标重练：默认 ELO 下答对两题掌握度仍低于达标阈值；第三题跨过阈值才前进。"""
    learner.answer_correctly(LEARNER_HEADERS)
    learner.answer_correctly(LEARNER_HEADERS)

    assert current_point(learner, LEARNER_HEADERS) == "add-within-10"
    assert learner.progress(LEARNER_HEADERS)["mastered_points"] == 0

    learner.answer_correctly(LEARNER_HEADERS)

    progress = learner.progress(LEARNER_HEADERS)
    assert progress["knowledge_point"]["id"] == "subtract-within-10"
    assert progress["mastered_points"] == 1
    assert progress["completed"] is False
    mastered = learner.mastery(LEARNER_HEADERS)["add-within-10"]
    assert mastered is not None and mastered >= 0.8


def test_wrong_answers_keep_the_learner_replaying(learner: Learner) -> None:
    """答错不前进：掌握度低于达标阈值就一直重练本知识点，不再按题数固定推进。"""
    for _ in range(5):
        learner.answer_wrongly(LEARNER_HEADERS)

    progress = learner.progress(LEARNER_HEADERS)
    assert progress["knowledge_point"]["id"] == "add-within-10"
    assert progress["mastered_points"] == 0
    mastered = learner.mastery(LEARNER_HEADERS)["add-within-10"]
    assert mastered is not None and mastered < 0.8


def test_learner_follows_prerequisites_to_completion(learner: Learner) -> None:
    """掌握后沿先修边前进：每个知识点练到掌握，全图谱掌握后标记完成。"""
    for expected in ADAPTIVE_PATH:
        assert current_point(learner, LEARNER_HEADERS) == expected
        for _ in range(3):
            learner.answer_correctly(LEARNER_HEADERS)

    progress = learner.progress(LEARNER_HEADERS)
    assert progress["completed"] is True
    assert progress["mastered_points"] == progress["total_points"] == len(ADAPTIVE_PATH)


def test_completed_learner_keeps_practising_the_last_point(learner: Learner) -> None:
    """全部掌握后没有新点可规划：留在最后练的知识点上温故，继续作答也不报错。"""
    for _ in ADAPTIVE_PATH:
        for _ in range(3):
            learner.answer_correctly(LEARNER_HEADERS)

    learner.answer_correctly(LEARNER_HEADERS)  # 仍在最后一个知识点上作答

    question = learner.question(LEARNER_HEADERS)
    assert question["knowledge_point"]["id"] == ADAPTIVE_PATH[-1]
    assert learner.progress(LEARNER_HEADERS)["completed"] is True


def test_progress_is_persisted_and_resumed_by_learner_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: ReferenceVariantProvider
) -> None:
    """中断后重新打开，凭同一个匿名 ID 回到上次进度，连下一道题都一致。"""
    db_path = tmp_path / "learning.sqlite3"
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(db_path))

    with TestClient(create_app(provider=provider)) as first_session:
        reopening = Learner(first_session, provider)
        reopening.answer_correctly(LEARNER_HEADERS)
        reopening.answer_correctly(LEARNER_HEADERS)
        assert current_point(reopening, LEARNER_HEADERS) == "add-within-10"
        question_before = reopening.question(LEARNER_HEADERS)

    # 模拟关掉浏览器再打开：新的 TestClient、同一个匿名 ID、同一个 SQLite 文件。
    with TestClient(create_app(provider=provider)) as reopened:
        returned = Learner(reopened, provider)
        assert current_point(returned, LEARNER_HEADERS) == "add-within-10"
        assert returned.question(LEARNER_HEADERS) == question_before


def test_progress_is_isolated_per_learner(learner: Learner) -> None:
    """两个匿名学习者各练各的：一个已经掌握入口知识点，另一个仍从入口起步。"""
    for _ in range(3):
        learner.answer_correctly(LEARNER_HEADERS)

    assert current_point(learner, LEARNER_HEADERS) == "subtract-within-10"
    assert current_point(learner, OTHER_HEADERS) == "add-within-10"


def test_mastered_count_agrees_with_the_displayed_mastery(learner: Learner) -> None:
    """「已掌握几个」与进度条同源：答对两题时 ELO 掌握度仍低于达标线，两边都不算已掌握。"""
    learner.answer_correctly(LEARNER_HEADERS)
    learner.answer_correctly(LEARNER_HEADERS)

    progress = learner.progress(LEARNER_HEADERS)
    at_threshold = [
        entry
        for entry in progress["mastery"]
        if entry["mastery"] is not None and entry["mastery"] >= 0.8
    ]

    mastered = learner.mastery(LEARNER_HEADERS)["add-within-10"]
    assert mastered is not None and mastered < 0.8
    assert progress["mastered_points"] == len(at_threshold) == 0


# 练习阶段：难度档随表现升降。


def test_new_knowledge_point_is_practised_at_medium_difficulty(learner: Learner) -> None:
    """新知识点从中档练起：还没表现可依据，先给中间的挑战。"""
    question = learner.question(LEARNER_HEADERS)

    assert question["difficulty"] == "medium"
    assert question["id"].startswith("gen:add-within-10:medium:")


def test_consecutive_correct_answers_raise_the_difficulty(learner: Learner) -> None:
    """连对升档：阈值是 2 题，答对一题仍在中档，答对第二题就换成高档题。"""
    learner.answer_correctly(LEARNER_HEADERS)
    assert learner.difficulty(LEARNER_HEADERS) == "medium"

    learner.answer_correctly(LEARNER_HEADERS)

    question = learner.question(LEARNER_HEADERS)
    assert question["difficulty"] == "high"
    assert question["id"].startswith("gen:add-within-10:high:")


def test_a_wrong_answer_lowers_the_difficulty(learner: Learner) -> None:
    """答错降档：中档答错一题就换回低档题，让学习者先站稳再往上走。"""
    learner.answer_wrongly(LEARNER_HEADERS)

    question = learner.question(LEARNER_HEADERS)
    assert question["difficulty"] == "low"
    assert question["id"].startswith("gen:add-within-10:low:")


def test_lowered_difficulty_climbs_back_after_consecutive_correct_answers(
    learner: Learner,
) -> None:
    """档位按整段历史推演：降过档再连对两题，又回到中档。"""
    learner.answer_wrongly(LEARNER_HEADERS)
    learner.answer_correctly(LEARNER_HEADERS)
    learner.answer_correctly(LEARNER_HEADERS)

    assert learner.difficulty(LEARNER_HEADERS) == "medium"


def test_each_answer_record_keeps_the_difficulty_it_was_served_at(learner: Learner) -> None:
    """答题记录留下当时的难度档：升档前后的记录能看出档位变化，便于复盘。"""
    learner.answer_correctly(LEARNER_HEADERS)
    learner.answer_correctly(LEARNER_HEADERS)
    learner.answer_correctly(LEARNER_HEADERS)

    records = learner.records(LEARNER_HEADERS)

    assert [record["difficulty"] for record in records] == ["medium", "medium", "high"]


def test_difficulty_restarts_at_medium_after_changing_knowledge_point(learner: Learner) -> None:
    """难度档按知识点各算各的：换到新知识点后重新从中档起步。"""
    for _ in range(3):
        learner.answer_correctly(LEARNER_HEADERS)

    assert current_point(learner, LEARNER_HEADERS) == "subtract-within-10"
    assert learner.difficulty(LEARNER_HEADERS) == "medium"


def test_difficulty_thresholds_come_from_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: ReferenceVariantProvider
) -> None:
    """阈值集中配置：把升档阈值改成 1 题，答对一题就升到高档，不改代码。"""
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "mastery_window_size": 3,
                "mastery_threshold": 0.8,
                "neutral_prior_mastery": 0.5,
                "correct_streak_to_raise_difficulty": 1,
                "wrong_streak_to_lower_difficulty": 1,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ADAPTIVE_MATH_CONFIG", str(config))
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(tmp_path / "learning.sqlite3"))
    load_config.cache_clear()
    try:
        with TestClient(create_app(provider=provider)) as client:
            tuned = Learner(client, provider)
            tuned.answer_correctly(LEARNER_HEADERS)

            assert tuned.difficulty(LEARNER_HEADERS) == "high"
    finally:
        load_config.cache_clear()


def test_records_saved_before_difficulty_existed_still_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: ReferenceVariantProvider
) -> None:
    """老库没有难度列也不丢历史：补列后老记录按中档读出来，接着练不受影响。"""
    db = tmp_path / "learning.sqlite3"
    monkeypatch.setenv("ADAPTIVE_MATH_DB", str(db))
    with sqlite3.connect(db) as connection:
        connection.execute(
            """
            CREATE TABLE answer_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                learner_id TEXT NOT NULL,
                question_id TEXT NOT NULL,
                question_stem TEXT NOT NULL,
                knowledge_point_id TEXT NOT NULL,
                knowledge_point_name TEXT NOT NULL,
                answer TEXT NOT NULL,
                correct INTEGER NOT NULL,
                answered_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO answer_records (
                learner_id, question_id, question_stem,
                knowledge_point_id, knowledge_point_name,
                answer, correct, answered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "learner-a",
                "add-within-10-1",
                "3 + 4 = ?",
                "add-within-10",
                "10以内加法",
                "7",
                1,
                "2026-12-07T00:00:00+00:00",
            ),
        )

    with TestClient(create_app(provider=provider)) as client:
        old_learner = Learner(client, provider)

        records = old_learner.records(LEARNER_HEADERS)
        assert [record["difficulty"] for record in records] == ["medium"]
        assert old_learner.answer_correctly(LEARNER_HEADERS) == {
            "correct": True,
            "solution": "4 + 3 = 7",
        }
