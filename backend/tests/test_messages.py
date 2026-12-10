"""留言（#7）的 HTTP 级验收：指导者单向发送，学习者只读，两端看到同一条。

留言不是任务：没有完成状态，也不接管学习循环。这条边界要测出来——发一条
留言不该改变学习者正在练的知识点，解绑也不该让说过的话消失。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from conftest import Learner
from fastapi.testclient import TestClient

from app.main import create_app

ANON = {"X-Learner-Id": "anon-learner"}
CREDS = {"username": "小明", "password": "mypassword123"}
GUIDE_CREDS = {"username": "陈老师", "password": "teacherpass123"}


def enrol(client: TestClient) -> None:
    """注册一位学习者与一位指导者并凭邀请码绑定。"""
    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert registration.status_code == 200, registration.text
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    bound = client.post("/guide/learners", json={"invite_code": registration.json()["invite_code"]})
    assert bound.status_code == 201, bound.text


def send(client: TestClient, text: str, learner_id: str = "anon-learner") -> Any:
    """当前登录的指导者给学习者写一条留言，并断言写成功。"""
    response = client.post(f"/guide/learners/{learner_id}/messages", json={"text": text})
    assert response.status_code == 201, response.text
    return response.json()


def test_guide_sends_a_message_and_the_learner_reads_the_same_one(client: TestClient) -> None:
    """指导者写完，学习者在留言页看到同一句话，署名是写它的那位指导者。"""
    enrol(client)

    created = send(client, "今天的口算做得不错，继续保持。")
    assert created["text"] == "今天的口算做得不错，继续保持。"
    assert created["guide_name"] == GUIDE_CREDS["username"]
    assert created["learner_id"] == "anon-learner"

    listed = client.get("/api/messages", headers=ANON)
    assert listed.status_code == 200
    assert listed.json() == [created]


def test_messages_are_read_in_the_order_they_were_written(client: TestClient) -> None:
    """留言页是时间线：按写下的先后排，先说的话在上面。"""
    enrol(client)
    first = send(client, "先做完作业再玩。")
    second = send(client, "记得检查进位。")

    assert [entry["id"] for entry in client.get("/api/messages", headers=ANON).json()] == [
        first["id"],
        second["id"],
    ]


def test_the_learner_side_is_read_only(client: TestClient) -> None:
    """学习者没有写留言的路径：留言页只读，想说话走练习页的 Tutor。"""
    enrol(client)
    send(client, "加油。")

    assert client.post("/api/messages", headers=ANON, json={"text": "我也想说"}).status_code == 405
    assert [entry["text"] for entry in client.get("/api/messages", headers=ANON).json()] == [
        "加油。"
    ]


def test_a_message_does_not_move_the_learning_loop(client: TestClient, learner: Learner) -> None:
    """留言只是话：写一条不该改变学习者正在练的知识点，也不该被当成任务。"""
    enrol(client)
    before = learner.question(ANON)["knowledge_point"]["id"]

    send(client, "今天练到哪了？")

    assert learner.question(ANON)["knowledge_point"]["id"] == before
    assert client.get("/api/tasks", headers=ANON).json() == []
    assert learner.progress(ANON)["task"] is None


@pytest.fixture
def other_device(db_path: Path) -> Iterator[TestClient]:
    """另一位学习者的浏览器：同一份数据库、空的 Cookie 罐，不带任何人的会话。"""
    with TestClient(create_app()) as client:
        yield client


def test_messages_are_private_to_the_learner_they_were_sent_to(
    client: TestClient, other_device: TestClient
) -> None:
    """留言按学习者隔离：别人看不到写给这个孩子的话。"""
    enrol(client)
    send(client, "写完作业再玩。")

    assert other_device.get("/api/messages", headers={"X-Learner-Id": "someone-else"}).json() == []


def test_messages_can_only_be_sent_to_a_bound_learner(client: TestClient) -> None:
    """没登录进不了 /guide；没绑定就写不了，也不会落下一条留言。"""
    assert client.post(
        "/guide/learners/anon-learner/messages", json={"text": "你好"}
    ).status_code == (401)

    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert registration.status_code == 200
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200

    unbound = client.post("/guide/learners/anon-learner/messages", json={"text": "你好"})
    assert unbound.status_code == 404
    assert client.get("/api/messages", headers=ANON).json() == []


@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_an_empty_message_is_rejected(client: TestClient, text: str) -> None:
    """空白留言拦在请求体这一层：发出去孩子也只看到一片空白。"""
    enrol(client)

    response = client.post("/guide/learners/anon-learner/messages", json={"text": text})
    assert response.status_code == 422, response.text
    assert client.get("/api/messages", headers=ANON).json() == []


def test_an_over_long_message_is_rejected_and_whitespace_is_trimmed(client: TestClient) -> None:
    """500 字是上限；首尾空白去掉再存，孩子看到的不是一堆空行。"""
    enrol(client)

    too_long = client.post("/guide/learners/anon-learner/messages", json={"text": "字" * 501})
    assert too_long.status_code == 422
    assert client.get("/api/messages", headers=ANON).json() == []

    assert send(client, "  记得检查进位。  ")["text"] == "记得检查进位。"


def test_the_guide_sees_what_they_sent_and_another_guide_does_not(client: TestClient) -> None:
    """指导者能看到自己写过的留言（最近写的在前）；另一位指导者看不到别人的。"""
    enrol(client)
    first = send(client, "先做任务再玩。")
    second = send(client, "做完记得休息。")

    listed = client.get("/guide/messages").json()
    assert [entry["id"] for entry in listed] == [second["id"], first["id"]]

    other = TestClient(create_app())
    with other:
        assert (
            other.post(
                "/guide/register", json={"username": "李老师", "password": "teacherpass123"}
            ).status_code
            == 200
        )
        assert other.get("/guide/messages").json() == []


def test_messages_survive_unbinding(client: TestClient) -> None:
    """解绑只动绑定关系：说过的话还在孩子的留言页上，不会被一并抹掉。"""
    enrol(client)
    sent = send(client, "这周的重点是凑十法。")

    assert client.delete("/guide/learners/anon-learner").status_code == 204

    (still_there,) = client.get("/api/messages", headers=ANON).json()
    assert still_there["id"] == sent["id"]


@pytest.fixture
def other_guide(db_path: Path) -> Iterator[TestClient]:
    """另一位指导者的浏览器：同一份数据库、空的 Cookie 罐。"""
    with TestClient(create_app()) as client:
        yield client


def test_a_guide_cannot_write_to_a_learner_they_did_not_bind(
    client: TestClient, other_guide: TestClient
) -> None:
    """绑定是写留言的前提：另一位指导者写不进去，孩子那边一条都不会多。"""
    enrol(client)
    send(client, "妈妈的话。")
    assert (
        other_guide.post(
            "/guide/register", json={"username": "李老师", "password": "teacherpass123"}
        ).status_code
        == 200
    )

    blocked = other_guide.post("/guide/learners/anon-learner/messages", json={"text": "老师的话。"})
    assert blocked.status_code == 404
    assert [entry["text"] for entry in client.get("/api/messages", headers=ANON).json()] == [
        "妈妈的话。"
    ]


def test_an_unregistered_learner_still_receives_messages(client: TestClient) -> None:
    """留言不要求孩子注册：匿名学习者一样能在留言页看到爸妈说的话。"""
    registration = client.post("/api/learners/register", headers=ANON, json=CREDS)
    assert registration.status_code == 200
    assert client.post("/guide/register", json=GUIDE_CREDS).status_code == 200
    bound = client.post("/guide/learners", json={"invite_code": registration.json()["invite_code"]})
    assert bound.status_code == 201
    send(client, "今天很棒。")

    # 退出学习者会话后仍以匿名 ID 读得到：留言挂在身份上，不挂在会话上。
    assert client.post("/api/learners/logout").status_code == 204
    assert [entry["text"] for entry in client.get("/api/messages", headers=ANON).json()] == [
        "今天很棒。"
    ]
    assert cast(list[dict[str, Any]], client.get("/api/messages", headers=ANON).json())[0][
        "created_at"
    ]
