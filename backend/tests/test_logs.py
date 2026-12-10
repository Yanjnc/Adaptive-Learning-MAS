"""系统日志（#8 D）：GET /guide/logs 的筛选、分页与降级事件埋点。

观察缝隙在 HTTP 上：日志怎么写由 ``app.system_log.log_event``（骨架已给），
而指导者看到的筛选、分页与排序全部经端点断言——页面读到的才是契约。
降级埋点同样从端点看回来：业务流程里真发生降级，日志表里就该有对应事件。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers import LLMTimeoutError
from app.providers.fake import ScriptedProvider
from app.system_log import log_event

GUIDE_CREDENTIALS = {"username": "导师小王", "password": "password123"}
LEARNER_HEADERS = {"X-Learner-Id": "learner-a"}
# 合法变式题（答案 7）与「直接说出答案」的 Tutor 回复。
GOOD_OUTPUT = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 7"}, ensure_ascii=False
)
REVEALING = "这道题很简单，答案是 7。"


def register_guide(client: TestClient) -> None:
    """注册并登录一名指导者：会话 Cookie 落在 client 里，后续请求自带。"""
    response = client.post("/guide/register", json=GUIDE_CREDENTIALS)
    assert response.status_code == 200, response.text


def fetch_logs(client: TestClient, query: str = "") -> dict[str, Any]:
    """指导者视角拉取日志页；query 形如 "?level=warning&limit=2"。"""
    response = client.get(f"/guide/logs{query}")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def seed_three_logs() -> None:
    """三条不同级别/事件/来源的日志，供筛选断言区分。"""
    log_event("info", "graph_updated", "图谱合并完成", source="corpus")
    log_event(
        "warning",
        "question_degraded",
        "出题重试耗尽，改为例题变形",
        detail="模拟超时",
        source="coordinator",
    )
    log_event("error", "provider_error", "tutor 调用失败：超时", source="provider")


def test_logs_require_guide_session(client: TestClient) -> None:
    """没有指导者会话一律 401：系统日志不对学习者开放。"""
    response = client.get("/guide/logs")

    assert response.status_code == 401


def test_logs_are_empty_for_a_fresh_guide(client: TestClient) -> None:
    """注册登录后可读：还没发生事件时是一页空结果，不是错误。"""
    register_guide(client)

    page = fetch_logs(client)

    assert page["items"] == []
    assert page["total"] == 0
    assert page["limit"] == 50
    assert page["offset"] == 0


def test_logs_are_newest_first_with_all_fields(client: TestClient) -> None:
    """默认整页：新在前（id 倒序），一条日志带全六个字段。"""
    register_guide(client)
    seed_three_logs()

    page = fetch_logs(client)
    items = cast(list[dict[str, Any]], page["items"])

    assert page["total"] == 3
    assert [item["event"] for item in items] == [
        "provider_error",
        "question_degraded",
        "graph_updated",
    ]
    assert items[1]["level"] == "warning"
    assert items[1]["message"] == "出题重试耗尽，改为例题变形"
    assert items[1]["detail"] == "模拟超时"
    assert items[1]["source"] == "coordinator"
    assert items[1]["ts"]
    assert items[0]["id"] > items[1]["id"] > items[2]["id"]


def test_logs_filter_by_level(client: TestClient) -> None:
    """level 精确筛选：警告只看得到警告那一条。"""
    register_guide(client)
    seed_three_logs()

    page = fetch_logs(client, "?level=warning")
    items = cast(list[dict[str, Any]], page["items"])

    assert page["total"] == 1
    assert [item["event"] for item in items] == ["question_degraded"]


def test_logs_filter_by_event(client: TestClient) -> None:
    """event 精确筛选：provider 错误只看得到那一行。"""
    register_guide(client)
    seed_three_logs()

    page = fetch_logs(client, "?event=provider_error")
    items = cast(list[dict[str, Any]], page["items"])

    assert page["total"] == 1
    assert [item["level"] for item in items] == ["error"]


def test_logs_filter_by_source(client: TestClient) -> None:
    """source 精确筛选：来自协调者的降级只看得到那一条。"""
    register_guide(client)
    seed_three_logs()

    page = fetch_logs(client, "?source=coordinator")
    items = cast(list[dict[str, Any]], page["items"])

    assert page["total"] == 1
    assert [item["event"] for item in items] == ["question_degraded"]


def test_logs_combine_filters(client: TestClient) -> None:
    """多个筛选条件是「且」：级别+来源一起收窄，命中数为零也要正常回一页空结果。"""
    register_guide(client)
    seed_three_logs()

    hit = fetch_logs(client, "?level=warning&source=coordinator")
    miss = fetch_logs(client, "?level=error&source=coordinator")

    assert hit["total"] == 1
    assert miss["total"] == 0
    assert miss["items"] == []


def test_logs_pagination_and_total(client: TestClient) -> None:
    """limit/offset 切页：total 是筛选后的总数，翻页沿用同一排序。"""
    register_guide(client)
    for index in range(5):
        log_event("info", "graph_updated", f"第 {index} 条", source="corpus")

    first = fetch_logs(client, "?limit=2")
    second = fetch_logs(client, "?limit=2&offset=2")
    last = fetch_logs(client, "?limit=2&offset=4")

    assert first["total"] == second["total"] == last["total"] == 5
    assert first["limit"] == 2
    assert second["offset"] == 2
    assert [item["message"] for item in first["items"]] == ["第 4 条", "第 3 条"]
    assert [item["message"] for item in second["items"]] == ["第 2 条", "第 1 条"]
    assert [item["message"] for item in last["items"]] == ["第 0 条"]


def test_logs_pagination_respects_filters(client: TestClient) -> None:
    """分页作用于筛选之后：total 与翻页都只数命中的那几条。"""
    register_guide(client)
    seed_three_logs()
    log_event("error", "http_5xx", "GET /api/question → 500", source="http")

    page = fetch_logs(client, "?level=error&limit=1")

    assert page["total"] == 2
    assert len(cast(list[dict[str, Any]], page["items"])) == 1
    assert cast(list[dict[str, Any]], page["items"])[0]["event"] == "http_5xx"


@pytest.mark.parametrize(
    "query",
    [
        "?level=debug",  # 只有 info/warning/error 三档
        "?limit=0",  # 下限 1
        "?limit=201",  # 上限 200
        "?limit=abc",  # 非整数
        "?offset=-1",  # 偏移不能为负
        "?offset=abc",  # 非整数
    ],
)
def test_logs_invalid_parameters_are_rejected(client: TestClient, query: str) -> None:
    """非法参数一律 422：端点自己守边界，不静默截成默认值。"""
    register_guide(client)

    assert client.get(f"/guide/logs{query}").status_code == 422


def test_question_degradation_is_logged(db_path: Path) -> None:
    """出题重试耗尽改例题变形：日志里有一行 question_degraded（warning）。

    学习者拿到 degraded 题面是业务事实，日志要能把这次降级指出来——指导者
    在系统日志页按事件筛选，就能解释「这道题为什么来自例题变形」。
    """
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=LEARNER_HEADERS).json()
        assert question["degraded"] is True
        register_guide(client)
        page = fetch_logs(client, "?event=question_degraded")

    items = cast(list[dict[str, Any]], page["items"])
    assert page["total"] == 1
    assert items[0]["level"] == "warning"
    assert items[0]["source"] == "coordinator"
    assert "模拟超时" in (items[0]["detail"] or "")


def test_tutor_failure_is_logged(db_path: Path) -> None:
    """Tutor 调用失败换兜底提示（非流式）：日志里有一行 tutor_degraded。"""
    provider = ScriptedProvider([GOOD_OUTPUT, LLMTimeoutError("模拟超时")])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post("/api/tutor", headers=LEARNER_HEADERS, json={"message": "帮帮我"})
        assert response.status_code == 200, response.text
        assert response.json()["degraded"] is True
        register_guide(client)
        page = fetch_logs(client, "?event=tutor_degraded")

    items = cast(list[dict[str, Any]], page["items"])
    assert page["total"] == 1
    assert items[0]["level"] == "warning"
    assert items[0]["source"] == "tutor"
    assert "模拟超时" in (items[0]["detail"] or "")


def test_tutor_stream_failure_is_logged(db_path: Path) -> None:
    """Tutor 调用失败换兜底提示（流式）：流式是另一条路径，同样要有一行。"""
    provider = ScriptedProvider([GOOD_OUTPUT, LLMTimeoutError("模拟超时")])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post(
            "/api/tutor/stream", headers=LEARNER_HEADERS, json={"message": "帮帮我"}
        )
        assert response.status_code == 200, response.text
        register_guide(client)
        page = fetch_logs(client, "?event=tutor_degraded")

    items = cast(list[dict[str, Any]], page["items"])
    assert page["total"] == 1
    assert items[0]["level"] == "warning"
    assert items[0]["source"] == "tutor"


def test_tutor_leak_is_logged(db_path: Path) -> None:
    """泄题护栏命中：后端换上了兜底提示，同属 tutor_degraded，detail 写明泄题。"""
    provider = ScriptedProvider([GOOD_OUTPUT, REVEALING])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post(
            "/api/tutor", headers=LEARNER_HEADERS, json={"message": "答案是什么"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["degraded"] is True
        register_guide(client)
        page = fetch_logs(client, "?event=tutor_degraded")

    items = cast(list[dict[str, Any]], page["items"])
    assert page["total"] == 1
    assert items[0]["level"] == "warning"
    assert items[0]["source"] == "tutor"
    assert "泄露答案" in (items[0]["detail"] or "")
