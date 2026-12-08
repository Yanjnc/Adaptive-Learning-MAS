"""账号体系（#5）的 HTTP 级验收：默认匿名、可选注册、指导者会话与邀请码绑定。

硬性回归断言：不注册的 learner 仍走原来那条 ``X-Learner-Id`` 路径，练习、
进度、答疑一个都不少；注册只是把同一条匿名身份加上口令与邀请码，不搬记录。
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from conftest import Learner
from fastapi.testclient import TestClient

from app.main import create_app

ANON = {"X-Learner-Id": "anon-learner"}
OTHER_DEVICE = {"X-Learner-Id": "fresh-browser-id"}
CREDS = {"username": "小明", "password": "mypassword123"}
GUIDE_CREDS = {"username": "陈老师", "password": "teacherpass123"}


@pytest.fixture
def other_client(db_path: Path) -> Iterator[TestClient]:
    """另一台浏览器：同一份数据库、空的 Cookie 罐，模拟换设备续学。"""
    with TestClient(create_app()) as client:
        yield client


def test_anonymous_path_still_works_without_any_account(
    client: TestClient, learner: Learner
) -> None:
    """没注册也能练习、查进度、问 Tutor；会话查询如实说「未注册」。"""
    learner.answer_correctly(ANON)
    assert learner.progress(ANON)["mastered_points"] >= 0

    reply = client.post("/api/tutor", headers=ANON, json={"message": "为什么这样做"})
    assert reply.status_code == 200

    session = client.get("/api/learners/session", headers=ANON)
    assert session.status_code == 200
    assert session.json() == {
        "registered": False,
        "learner_id": "anon-learner",
        "username": None,
        "invite_code": None,
    }


def test_registration_binds_existing_progress_and_login_restores_it_on_other_device(
    client: TestClient,
    other_client: TestClient,
    learner: Learner,
    db_path: Path,
) -> None:
    """注册前答过的题仍归原匿名 ID；新设备登录后拿到的是同一份进度。"""
    learner.answer_correctly(ANON)
    before = learner.records(ANON)

    response = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert response.status_code == 200, response.text
    account = response.json()
    assert account["learner_id"] == "anon-learner"
    assert re.fullmatch(r"\d{6}", account["invite_code"])
    assert "password" not in account and "password_hash" not in account
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=lax" in response.headers["set-cookie"].lower()

    # 新浏览器先以匿名身份打开：它自己生成的 ID 下什么都没有。
    assert other_client.get("/api/question", headers=OTHER_DEVICE).status_code == 200
    assert other_client.get("/api/answers", headers=OTHER_DEVICE).json() == []

    login = other_client.post("/api/learners/login", json=CREDS)
    assert login.status_code == 200, login.text
    assert login.json() == account
    restored = cast(
        list[dict[str, Any]],
        other_client.get("/api/answers", headers=OTHER_DEVICE).json(),
    )
    assert [item["question_id"] for item in restored] == [item["question_id"] for item in before]

    # 记录没被搬过家，口令也没以明文落库。
    with sqlite3.connect(db_path) as connection:
        owners = connection.execute("SELECT DISTINCT learner_id FROM answer_records").fetchall()
        stored = connection.execute(
            "SELECT password_hash FROM learners WHERE learner_id = ?", ("anon-learner",)
        ).fetchone()
    assert owners == [("anon-learner",)]
    assert stored is not None
    assert CREDS["password"] not in str(stored[0])


def test_duplicate_registration_bad_password_and_logout(client: TestClient) -> None:
    """重复注册/重名/错密码分别 409/409/401；退出后匿名路径照常可用。"""
    first = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert first.status_code == 200

    again = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert again.status_code == 409
    assert "已经注册" in again.json()["detail"]

    # 换一位没登录的学习者再注册同账号名：清 Cookie 才是真的另一身份。
    client.cookies.clear()
    taken = client.post(
        "/api/learners/register",
        headers={"X-Learner-Id": "someone-else"},
        json=CREDS,
    )
    assert taken.status_code == 409
    assert "账号名" in taken.json()["detail"]

    wrong = client.post(
        "/api/learners/login",
        json={"username": CREDS["username"], "password": "wrongpassword"},
    )
    assert wrong.status_code == 401

    short = client.post(
        "/api/learners/login",
        json={"username": CREDS["username"], "password": "short"},
    )
    assert short.status_code == 422

    logout = client.post("/api/learners/logout")
    assert logout.status_code == 204
    session = client.get("/api/learners/session", headers=ANON)
    assert session.status_code == 200
    assert session.json()["registered"] is False
    assert client.get("/api/question", headers=ANON).status_code == 200


def test_guide_registers_logs_in_and_binds_learner_by_invite_code(
    client: TestClient, other_client: TestClient
) -> None:
    """指导者是独立账号；没登录进不了 /guide，邀请码错了绑不上，绑定后能看进度。"""
    assert client.get("/guide/learners").status_code == 401

    learner_auth = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert learner_auth.status_code == 200
    invite_code = learner_auth.json()["invite_code"]

    guide = client.post("/guide/register", json=GUIDE_CREDS)
    assert guide.status_code == 200, guide.text
    assert guide.json() == {"username": GUIDE_CREDS["username"]}
    assert client.get("/guide/session").json()["username"] == GUIDE_CREDS["username"]

    bad = client.post("/guide/learners", json={"invite_code": "0000000"})
    assert bad.status_code == 422
    unknown = client.post("/guide/learners", json={"invite_code": "000000"})
    assert unknown.status_code == 404

    bound = client.post("/guide/learners", json={"invite_code": invite_code})
    assert bound.status_code == 201, bound.text
    assert bound.json()["learner_id"] == "anon-learner"
    assert bound.json()["username"] == CREDS["username"]

    duplicate = client.post("/guide/learners", json={"invite_code": invite_code})
    assert duplicate.status_code == 409

    listed = client.get("/guide/learners")
    assert listed.status_code == 200
    assert [item["learner_id"] for item in listed.json()] == ["anon-learner"]

    progress = client.get("/guide/learners/anon-learner/progress")
    assert progress.status_code == 200
    assert progress.json()["total_points"] > 0

    # 学习者 Cookie 不能冒充指导者；指导者 Cookie 也不能冒充学习者账号。
    assert other_client.get("/guide/learners").status_code == 401
    learner_session = client.get("/api/learners/session", headers=ANON)
    assert learner_session.json()["registered"] is True  # 同一浏览器确实两种会话都在
    guide_only = other_client.post("/guide/login", json=GUIDE_CREDS)
    assert guide_only.status_code == 200
    assert (
        other_client.get("/api/learners/session", headers=OTHER_DEVICE).json()["registered"]
        is False
    )


def test_guide_can_unbind_and_logout(client: TestClient) -> None:
    """解绑后指导者看不到这位学习者；退出后整个 /guide 区重新上锁。"""
    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    invite_code = registration.json()["invite_code"]
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    assert client.post("/guide/learners", json={"invite_code": invite_code}).status_code == 201

    removed = client.delete("/guide/learners/anon-learner")
    assert removed.status_code == 204
    assert client.get("/guide/learners").json() == []
    assert client.get("/guide/learners/anon-learner/progress").status_code == 404
    assert client.delete("/guide/learners/anon-learner").status_code == 404

    assert client.post("/guide/logout").status_code == 204
    assert client.get("/guide/session").status_code == 401
    # 指导者退出不影响学习者那份会话。
    assert client.get("/api/learners/session", headers=ANON).json()["registered"] is True
