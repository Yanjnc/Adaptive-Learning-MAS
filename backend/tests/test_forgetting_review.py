"""遗忘曲线复习安排的 HTTP 级验收：搁置后复习动线、任务优先与先修依赖。

时间通过 create_app(clock=...) 注入确定性时钟：答题记录带上真实的历史时间，
搁置后回到系统即可验证到期复习点被路径规划选中；不依赖系统墙钟。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from conftest import Learner
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient

from app.main import create_app


class MutableClock:
    """可手动推进的测试时钟：从固定时刻起步，模拟学习者搁置一段时间。"""

    def __init__(self, start: datetime) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current += timedelta(**kwargs)


@pytest.fixture
def review_session(
    db_path: object, provider: ReferenceVariantProvider
) -> Iterator[tuple[Learner, TestClient, MutableClock]]:
    """带确定性时钟的 HTTP 会话：数据库与 provider 沿用主测试缝隙。"""
    clock = MutableClock(datetime(2026, 12, 1, 0, 0, tzinfo=UTC))
    with TestClient(create_app(provider=provider, clock=clock)) as client:
        yield Learner(client, provider), client, clock


def test_idle_learner_is_sent_back_to_due_review_point(
    review_session: tuple[Learner, TestClient, MutableClock],
) -> None:
    """掌握入口点后搁置：未到期继续沿先修顺序推进，到期后回到复习点，复习达标再前进。"""
    learner, _client, clock = review_session
    headers = {"X-Learner-Id": "review-learner"}
    for _ in range(3):
        learner.answer_correctly(headers)
    assert learner.question(headers)["knowledge_point"]["id"] == "subtract-within-10"

    # 刚掌握：未到期，不误选为复习点。
    progress = learner.progress(headers)
    due = [entry["knowledge_point"]["id"] for entry in progress["mastery"] if entry["review_due"]]
    assert due == []

    # 搁置一天：保持率仍高、掌握度仍达标，继续推进新知识点。
    clock.advance(days=1)
    assert learner.question(headers)["knowledge_point"]["id"] == "subtract-within-10"

    # 再搁置七天（累计八天，超过一个半衰期）：入口点到期，规划回到它复习。
    clock.advance(days=7)
    progress = learner.progress(headers)
    assert progress["knowledge_point"]["id"] == "add-within-10"
    due = [entry["knowledge_point"]["id"] for entry in progress["mastery"] if entry["review_due"]]
    assert due == ["add-within-10"]
    assert learner.question(headers)["knowledge_point"]["id"] == "add-within-10"

    # 在复习点上答对一题，掌握度回到达标线；随后继续原先的新知识点。
    learner.answer_correctly(headers)
    assert learner.question(headers)["knowledge_point"]["id"] == "subtract-within-10"


def test_review_follows_prerequisites_after_long_break(
    review_session: tuple[Learner, TestClient, MutableClock],
) -> None:
    """先修链 a→b 同时到期：先复习 a，a 恢复达标后才轮到 b。"""
    learner, _client, clock = review_session
    headers = {"X-Learner-Id": "prereq-learner"}
    for _ in range(3):
        learner.answer_correctly(headers)  # add-within-10 达标
    for _ in range(3):
        learner.answer_correctly(headers)  # subtract-within-10 达标
    assert learner.question(headers)["knowledge_point"]["id"] == "make-ten"

    clock.advance(days=8)
    assert learner.question(headers)["knowledge_point"]["id"] == "add-within-10"

    learner.answer_correctly(headers)
    assert learner.question(headers)["knowledge_point"]["id"] == "subtract-within-10"


def test_open_task_still_wins_over_due_review(
    review_session: tuple[Learner, TestClient, MutableClock],
) -> None:
    """任务优先于复习安排：有未完成任务仍先做任务，任务做完才回到到期复习点。"""
    learner, client, clock = review_session
    headers = {"X-Learner-Id": "task-learner"}
    for _ in range(3):
        learner.answer_correctly(headers)
    clock.advance(days=8)
    assert learner.question(headers)["knowledge_point"]["id"] == "add-within-10"

    registration = client.post(
        "/api/learners/register",
        headers=headers,
        json={"username": "复习学习者", "password": "password123"},
    )
    assert registration.status_code == 200, registration.text
    assert (
        client.post(
            "/guide/register",
            json={"username": "复习老师", "password": "teacherpass123"},
        ).status_code
        == 200
    )
    bound = client.post("/guide/learners", json={"invite_code": registration.json()["invite_code"]})
    assert bound.status_code == 201, bound.text
    assigned = client.post(
        "/guide/tasks",
        json={
            "learner_id": registration.json()["learner_id"],
            "knowledge_point_id": "make-ten",
            "target_count": 1,
        },
    )
    assert assigned.status_code == 201, assigned.text

    # 有未完成任务：仍先做任务，不被到期复习抢走。
    assert learner.question(headers)["knowledge_point"]["id"] == "make-ten"
    learner.answer_correctly(headers)
    # 任务做完后交还系统规划，排到到期复习点。
    assert learner.question(headers)["knowledge_point"]["id"] == "add-within-10"
