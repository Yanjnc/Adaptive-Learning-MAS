"""学习任务（#7）的 HTTP 级验收：布置、学习者只读、任务优先于系统规划、进度回写。

任务进度不另存计数：布置之后学习者在任务知识点上作答了几道，进度就是几。
协调者吸收任务的规则是 spec 实现决策 8——未完成任务的知识点先于系统规划
排进学习循环，题量做完再回到规划。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from conftest import Learner
from fastapi.testclient import TestClient

from app.main import create_app

ANON = {"X-Learner-Id": "anon-learner"}
CREDS = {"username": "小明", "password": "mypassword123"}
GUIDE_CREDS = {"username": "陈老师", "password": "teacherpass123"}


def assign(
    client: TestClient,
    knowledge_point_id: str,
    target_count: int = 3,
    learner_id: str = "anon-learner",
    due_at: str | None = None,
) -> Any:
    """当前登录的指导者给学习者布置一条任务，并断言布置成功。"""
    response = client.post(
        "/guide/tasks",
        json={
            "learner_id": learner_id,
            "knowledge_point_id": knowledge_point_id,
            "target_count": target_count,
            "due_at": due_at,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def enrol(client: TestClient) -> str:
    """注册一位学习者与一位指导者并凭邀请码绑定；返回学习者的 learner_id。"""
    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert registration.status_code == 200, registration.text
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    bound = client.post("/guide/learners", json={"invite_code": registration.json()["invite_code"]})
    assert bound.status_code == 201, bound.text
    return cast(str, registration.json()["learner_id"])


def stable(task: dict[str, Any]) -> dict[str, Any]:
    """去掉每次都不同的字段（任务 ID、布置时间），其余原样拿来比较。"""
    return {key: value for key, value in task.items() if key not in {"id", "created_at"}}


def test_guide_assigns_a_task_and_the_learner_sees_it(client: TestClient, learner: Learner) -> None:
    """指导者布置 → 学习者在任务页看到同一条：题量 3、还没作答、进行中。"""
    enrol(client)

    created = assign(client, "make-ten", target_count=3)
    assert stable(created) == {
        "learner_id": "anon-learner",
        "knowledge_point": {"id": "make-ten", "name": "凑十法"},
        "target_count": 3,
        "answered_count": 0,
        "completed": False,
        "due_at": None,
        "guide_name": GUIDE_CREDS["username"],
        "cancelled_at": None,
    }

    listed = client.get("/api/tasks", headers=ANON)
    assert listed.status_code == 200
    assert [stable(task) for task in listed.json()] == [stable(created)]


def test_open_task_takes_priority_over_system_planning(
    client: TestClient, learner: Learner
) -> None:
    """任务优先于系统规划：新学习者本该从入口知识点练起，布置了「凑十法」就直接练它。"""
    enrol(client)
    assert learner.question(ANON)["knowledge_point"]["id"] == "add-within-10"

    assign(client, "make-ten", target_count=3)

    assert learner.question(ANON)["knowledge_point"]["id"] == "make-ten"


def point_of(learner: Learner) -> str:
    """学习者现在在练的知识点 ID。"""
    return cast(str, learner.question(ANON)["knowledge_point"]["id"])


def test_finished_task_hands_the_loop_back_to_system_planning(
    client: TestClient, learner: Learner
) -> None:
    """题量做完任务即完成：进度回写成 2/2，协调者回到系统规划，学习者从入口知识点接着练。"""
    enrol(client)
    assign(client, "make-ten", target_count=2)

    for _ in range(2):
        assert point_of(learner) == "make-ten"
        learner.answer_correctly(ANON)

    (task,) = client.get("/api/tasks", headers=ANON).json()
    assert task["answered_count"] == 2
    assert task["completed"] is True
    assert point_of(learner) == "add-within-10"
    assert learner.progress(ANON)["task"] is None


def test_progress_carries_the_task_in_progress_and_counts_as_the_learner_answers(
    client: TestClient, learner: Learner
) -> None:
    """进度端点带着正在做的那条任务：练习页页首的任务行与任务页看到的是同一个数。"""
    enrol(client)
    assign(client, "make-ten", target_count=3)

    first = learner.progress(ANON)["task"]
    assert stable(first) == {
        "learner_id": "anon-learner",
        "knowledge_point": {"id": "make-ten", "name": "凑十法"},
        "target_count": 3,
        "answered_count": 0,
        "completed": False,
        "due_at": None,
        "guide_name": GUIDE_CREDS["username"],
        "cancelled_at": None,
    }

    learner.answer_correctly(ANON)
    assert learner.progress(ANON)["task"]["answered_count"] == 1

    # 答错同样算作答了一道：题量数的是「做了几道」，不是「做对几道」。
    learner.answer_wrongly(ANON)
    assert learner.progress(ANON)["task"]["answered_count"] == 2


def test_answers_given_before_the_task_do_not_count(client: TestClient, learner: Learner) -> None:
    """进度从布置之后算起：布置前在同一个知识点上练过的不算进任务。"""
    for _ in range(2):
        assert point_of(learner) == "add-within-10"
        learner.answer_correctly(ANON)
    enrol(client)

    assign(client, "add-within-10", target_count=2)
    assert learner.progress(ANON)["task"]["answered_count"] == 0

    learner.answer_correctly(ANON)
    assert learner.progress(ANON)["task"]["answered_count"] == 1
    assert learner.progress(ANON)["task"]["completed"] is False

    learner.answer_correctly(ANON)
    (task,) = client.get("/api/tasks", headers=ANON).json()
    assert task["completed"] is True
    # 做完的任务不再接管学习循环：进度端点里没有「正在做的任务」。
    assert learner.progress(ANON)["task"] is None


@pytest.fixture
def other_device(db_path: Path) -> Iterator[TestClient]:
    """另一位学习者的浏览器：同一份数据库、空的 Cookie 罐，不带任何人的会话。"""
    with TestClient(create_app()) as client:
        yield client


def test_tasks_are_private_to_the_learner_they_were_assigned_to(
    learner: Learner, client: TestClient, other_device: TestClient
) -> None:
    """任务按学习者隔离：别人看不到这条任务，学习循环也不会被它带走。"""
    enrol(client)
    assign(client, "make-ten", target_count=3)

    other = {"X-Learner-Id": "someone-else"}
    assert other_device.get("/api/tasks", headers=other).json() == []
    assert other_device.get("/api/progress", headers=other).json()["task"] is None
    assert other_device.get("/api/question", headers=other).json()["knowledge_point"]["id"] == (
        "add-within-10"
    )


def test_tasks_can_only_be_assigned_to_a_bound_learner(client: TestClient) -> None:
    """没登录进不了 /guide；学习者没绑定就布置不了，也不会落下一条任务。"""
    assert (
        client.post(
            "/guide/tasks",
            json={
                "learner_id": "anon-learner",
                "knowledge_point_id": "make-ten",
                "target_count": 3,
            },
        ).status_code
        == 401
    )

    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert registration.status_code == 200
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200

    unbound = client.post(
        "/guide/tasks",
        json={"learner_id": "anon-learner", "knowledge_point_id": "make-ten", "target_count": 3},
    )
    assert unbound.status_code == 404
    assert client.get("/api/tasks", headers=ANON).json() == []

    bound = client.post("/guide/learners", json={"invite_code": registration.json()["invite_code"]})
    assert bound.status_code == 201
    assign(client, "make-ten", target_count=3)


def test_assigning_rejects_unknown_knowledge_point_and_out_of_range_counts(
    client: TestClient,
) -> None:
    """图谱里没有的知识点 404；题量必须是 1–100 的整数，布置即拦住，不留半截任务。"""
    enrol(client)

    unknown = client.post(
        "/guide/tasks",
        json={"learner_id": "anon-learner", "knowledge_point_id": "calculus", "target_count": 3},
    )
    assert unknown.status_code == 404

    for count in (0, 101):
        response = client.post(
            "/guide/tasks",
            json={
                "learner_id": "anon-learner",
                "knowledge_point_id": "make-ten",
                "target_count": count,
            },
        )
        assert response.status_code == 422, response.text

    assert client.get("/api/tasks", headers=ANON).json() == []


def test_a_learner_cannot_hold_two_open_tasks_on_the_same_knowledge_point(
    client: TestClient, learner: Learner
) -> None:
    """同一知识点已有进行中的任务就不再布置：连点两次不会让孩子做两遍。

    前一条做完或撤销之后才能再布置同一个点。
    """
    enrol(client)
    assign(client, "make-ten", target_count=2)

    duplicate = client.post(
        "/guide/tasks",
        json={"learner_id": "anon-learner", "knowledge_point_id": "make-ten", "target_count": 5},
    )
    assert duplicate.status_code == 409
    assert [task["target_count"] for task in client.get("/api/tasks", headers=ANON).json()] == [2]

    learner.answer_correctly(ANON)
    learner.answer_correctly(ANON)
    assign(client, "make-ten", target_count=5)


def test_due_date_is_kept_and_returned_in_utc(client: TestClient) -> None:
    """截止时间原样保留：带时区的换成 UTC 存；不带时区的按 UTC 算。"""
    enrol(client)

    with_offset = assign(client, "make-ten", target_count=3, due_at="2026-12-31T23:59:59+08:00")
    assert with_offset["due_at"] == "2026-12-31T15:59:59+00:00"

    without_offset = assign(client, "add-within-10", target_count=3, due_at="2026-12-20T10:00:00")
    assert without_offset["due_at"] == "2026-12-20T10:00:00+00:00"


def test_a_due_date_in_the_past_is_rejected(client: TestClient) -> None:
    """截止时间必须晚于现在：布置一条已经过期的任务没有意义。"""
    enrol(client)
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()

    response = client.post(
        "/guide/tasks",
        json={
            "learner_id": "anon-learner",
            "knowledge_point_id": "make-ten",
            "target_count": 3,
            "due_at": yesterday,
        },
    )
    assert response.status_code == 422
    assert client.get("/api/tasks", headers=ANON).json() == []


def test_guide_sees_progress_of_assigned_tasks_as_the_learner_answers(
    client: TestClient, learner: Learner
) -> None:
    """完成进度回写：指导者端任务列表里的进度跟着孩子的作答走，做完即标记完成。"""
    enrol(client)
    first = assign(client, "make-ten", target_count=2)
    second = assign(client, "add-within-20-no-carry", target_count=5)

    learner.answer_correctly(ANON)
    learner.answer_correctly(ANON)

    listed = client.get("/guide/tasks").json()
    assert [task["id"] for task in listed] == [second["id"], first["id"]]  # 最近布置的在前
    by_id = {task["id"]: task for task in listed}
    assert by_id[first["id"]]["answered_count"] == 2
    assert by_id[first["id"]]["completed"] is True
    assert by_id[second["id"]]["answered_count"] == 0
    assert by_id[second["id"]]["completed"] is False


def days_from_now(days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def test_open_tasks_run_in_due_date_order_then_assignment_order(
    client: TestClient, learner: Learner
) -> None:
    """多条任务怎么排：有截止的先、截止早的先；没截止的排在后面；同级按布置先后。

    布置顺序是：无截止 A → 截止较晚 B → 截止较早 C → 无截止 D。
    """
    enrol(client)
    assign(client, "make-ten")
    assign(client, "add-within-20-carry", due_at=days_from_now(20))
    assign(client, "subtract-within-10", due_at=days_from_now(10))
    assign(client, "mixed-within-20")

    for point in ("subtract-within-10", "add-within-20-carry", "make-ten", "mixed-within-20"):
        assert point_of(learner) == point
        assert learner.progress(ANON)["task"]["knowledge_point"]["id"] == point
        for _ in range(3):
            learner.answer_correctly(ANON)

    assert learner.progress(ANON)["task"] is None
    assert point_of(learner) == "add-within-10"


def test_cancelled_task_leaves_the_loop_and_the_learner_page(
    client: TestClient, learner: Learner
) -> None:
    """撤销：任务不再接管学习循环，学习者任务页不再显示；作答记录保留；重复撤销无副作用。"""
    enrol(client)
    task = assign(client, "make-ten", target_count=5)
    learner.answer_correctly(ANON)

    cancelled = client.post(f"/guide/tasks/{task['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["cancelled_at"] is not None
    assert cancelled.json()["answered_count"] == 1
    assert point_of(learner) == "add-within-10"
    assert learner.progress(ANON)["task"] is None
    assert client.get("/api/tasks", headers=ANON).json() == []

    (listed,) = client.get("/guide/tasks").json()
    assert listed["cancelled_at"] == cancelled.json()["cancelled_at"]

    assert client.post(f"/guide/tasks/{task['id']}/cancel").status_code == 200

    # 撤销之后同一个知识点可以重新布置，进度从这次布置起算。
    reassigned = assign(client, "make-ten", target_count=2)
    assert reassigned["answered_count"] == 0
    assert [task["id"] for task in client.get("/api/tasks", headers=ANON).json()] == [
        reassigned["id"]
    ]


def test_a_completed_task_cannot_be_cancelled(client: TestClient, learner: Learner) -> None:
    """已经做完的任务是历史，不能再撤销。"""
    enrol(client)
    task = assign(client, "make-ten", target_count=2)
    learner.answer_correctly(ANON)
    learner.answer_correctly(ANON)

    assert client.post(f"/guide/tasks/{task['id']}/cancel").status_code == 409
    assert client.get("/api/tasks", headers=ANON).json()[0]["completed"] is True


def test_a_guide_only_sees_and_cancels_their_own_tasks(
    client: TestClient, other_device: TestClient
) -> None:
    """任务按指导者归属：另一位指导者看不到、也撤销不了别人布置的任务。"""
    enrol(client)
    task = assign(client, "make-ten", target_count=3)
    registered = other_device.post(
        "/guide/register", json={"username": "李老师", "password": "teacherpass123"}
    )
    assert registered.status_code == 200

    assert other_device.get("/guide/tasks").json() == []
    assert other_device.post(f"/guide/tasks/{task['id']}/cancel").status_code == 404
    assert [entry["id"] for entry in client.get("/guide/tasks").json()] == [task["id"]]


def test_unbinding_suspends_the_guides_open_tasks(client: TestClient, learner: Learner) -> None:
    """解绑只动绑定关系：TA 布置的任务留在表里但不再生效，重新绑定即恢复。

    否则孩子会被一位已经解绑的指导者留下的任务卡在那个知识点上。
    """
    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    invite_code = registration.json()["invite_code"]
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    assert client.post("/guide/learners", json={"invite_code": invite_code}).status_code == 201
    task = assign(client, "make-ten", target_count=5)
    assert point_of(learner) == "make-ten"

    assert client.delete("/guide/learners/anon-learner").status_code == 204

    assert client.get("/api/tasks", headers=ANON).json() == []
    assert learner.progress(ANON)["task"] is None
    assert point_of(learner) == "add-within-10"
    assert [entry["id"] for entry in client.get("/guide/tasks").json()] == [task["id"]]

    assert client.post("/guide/learners", json={"invite_code": invite_code}).status_code == 201

    assert point_of(learner) == "make-ten"
    (restored,) = client.get("/api/tasks", headers=ANON).json()
    assert restored["id"] == task["id"]
    assert restored["answered_count"] == 0
