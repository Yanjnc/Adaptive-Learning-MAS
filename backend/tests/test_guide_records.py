"""指导者查看练习记录明细（#7 收尾 Story 13）的 HTTP 级验收。

Story 13 要的是「掌握度与练习记录」两样：掌握度走 ``/progress``，明细走
``/answers``。两处与学习者自己看到的是同一份答题记录——指导者看到孩子刚
做的那道题，不另算一套。
"""

from __future__ import annotations

from typing import Any

from conftest import Learner
from fastapi.testclient import TestClient

ANON = {"X-Learner-Id": "anon-learner"}
CREDS = {"username": "小明", "password": "mypassword123"}
GUIDE_CREDS = {"username": "陈老师", "password": "teacherpass123"}


def enrol(client: TestClient) -> None:
    """注册学习者与指导者并绑定。"""
    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert registration.status_code == 200, registration.text
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    bound = client.post("/guide/learners", json={"invite_code": registration.json()["invite_code"]})
    assert bound.status_code == 201, bound.text


def test_the_guide_sees_the_same_records_the_learner_made(
    client: TestClient, learner: Learner
) -> None:
    """孩子答过的每道题，指导者按作答先后看得到题面、作答与对错。"""
    enrol(client)
    learner.answer_correctly(ANON)
    learner.answer_wrongly(ANON)

    response = client.get("/guide/learners/anon-learner/answers")

    assert response.status_code == 200, response.text
    assert response.json() == learner.records(ANON)


def test_records_of_a_learner_the_guide_did_not_bind_are_not_visible(
    client: TestClient, learner: Learner
) -> None:
    """没绑定就看不到：回 404，而不是把别人的练习记录递过来。"""
    learner.answer_correctly(ANON)
    assert client.get("/guide/learners/anon-learner/answers").status_code == 401

    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    assert client.get("/guide/learners/anon-learner/answers").status_code == 404


def test_unbinding_stops_the_records_view_but_keeps_the_records(
    client: TestClient, learner: Learner
) -> None:
    """解绑后看不到明细；重新绑定又看得到——记录本身一条都没动。"""
    enrol(client)
    learner.answer_correctly(ANON)
    before = client.get("/guide/learners/anon-learner/answers").json()
    assert len(before) == 1

    assert client.delete("/guide/learners/anon-learner").status_code == 204
    assert client.get("/guide/learners/anon-learner/answers").status_code == 404

    invite_code: Any = client.get("/api/learners/session", headers=ANON).json()["invite_code"]
    assert client.post("/guide/learners", json={"invite_code": invite_code}).status_code == 201
    assert client.get("/guide/learners/anon-learner/answers").json() == before
