"""指导者端 Token 统计（#8 C）的 HTTP 契约：总量、按 agent、按日。

观察缝隙全部在 HTTP 上：原始行用 ``record_call`` 直接播种（provider 埋点的
写入策略已在 test_llm_calls.py 钉过），这里只看 ``GET /guide/token-stats``
说了什么——指导者看到的那份汇总才是契约。

口径（design §4.C）：按 UTC 日期分桶、``outcome='error'`` 算失败、没上报 usage
的行 tokens 记 0 但仍计入 calls/failed、``by_day`` 补齐区间内缺失日期且日期升序。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi.testclient import TestClient

from app.llm_calls import LLMCall, record_call
from app.providers.base import LLMUsage

GUIDE_CREDENTIALS = {"username": "导师小王", "password": "password123"}


def register_guide(client: TestClient) -> None:
    """注册并登录一名指导者：会话 Cookie 落在 client 里，后续请求自带。"""
    response = client.post("/guide/register", json=GUIDE_CREDENTIALS)
    assert response.status_code == 200, response.text


def utc_days_ago(days: int) -> str:
    """``days`` 天前的 UTC ISO 时间戳：与后端分桶口径同一个时钟。"""
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


def seed(
    agent: str,
    *,
    days_ago: int = 0,
    usage: tuple[int, int, int] | None = None,
    failed: bool = False,
) -> None:
    """播种一行调用记录：失败行按契约不带 usage（provider 抛错时上游没给用量）。"""
    record_call(
        LLMCall(
            ts=utc_days_ago(days_ago),
            agent=agent,
            provider="deepseek",
            model="deepseek-chat",
            usage=(
                None
                if usage is None
                else LLMUsage(
                    prompt_tokens=usage[0],
                    completion_tokens=usage[1],
                    total_tokens=usage[2],
                )
            ),
            outcome="error" if failed else "ok",
            error_kind="timeout" if failed else None,
            latency_ms=12,
        )
    )


def fetch_stats(client: TestClient, query: str = "") -> dict[str, Any]:
    response = client.get(f"/guide/token-stats{query}")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def test_token_stats_requires_guide_session(client: TestClient) -> None:
    """没有指导者会话一律 401：Token 统计属系统组，不对学习者开放。"""
    assert client.get("/guide/token-stats").status_code == 401


def test_empty_database_reports_zeros_and_fills_every_day(client: TestClient) -> None:
    """空库不是错误：全 0，且 by_day 有 days 条、日期连续到昨天为止的倒推区间。"""
    register_guide(client)

    stats = fetch_stats(client, "?days=7")

    assert stats["days"] == 7
    assert stats["totals"] == {
        "calls": 0,
        "failed": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }
    assert stats["by_agent"] == []
    today = datetime.now(UTC).date()
    expected_dates = [(today - timedelta(days=6 - offset)).isoformat() for offset in range(7)]
    assert [entry["date"] for entry in stats["by_day"]] == expected_dates
    assert all(entry["calls"] == 0 and entry["total_tokens"] == 0 for entry in stats["by_day"])


def test_totals_agent_split_and_daily_buckets(client: TestClient) -> None:
    """三天四行的混合数据：总量、按 agent（total_tokens 倒序）与按日补零逐项核对。

    播种（相对 UTC 今天）：今天 question_gen 成功 150 + 失败无 usage、tutor 成功 30；
    2 天前 tutor 成功 10。外加两条区间外的行（7 天前、20 天前），days=7 时不该出现。
    """
    seed("question_gen", usage=(100, 50, 150))
    seed("question_gen", failed=True)
    seed("tutor", usage=(20, 10, 30))
    seed("tutor", days_ago=2, usage=(5, 5, 10))
    seed("question_gen", days_ago=7, usage=(999, 999, 1998))
    seed("tutor", days_ago=20, usage=(999, 999, 1998))
    register_guide(client)

    stats = fetch_stats(client, "?days=7")

    assert stats["totals"] == {
        "calls": 4,
        "failed": 1,
        "prompt_tokens": 125,
        "completion_tokens": 65,
        "total_tokens": 190,
    }
    assert stats["by_agent"] == [
        {
            "agent": "question_gen",
            "calls": 2,
            "failed": 1,
            "total_tokens": 150,
            "prompt_tokens": 100,
            "completion_tokens": 50,
        },
        {
            "agent": "tutor",
            "calls": 2,
            "failed": 0,
            "total_tokens": 40,
            "prompt_tokens": 25,
            "completion_tokens": 15,
        },
    ]
    today = datetime.now(UTC).date()
    by_day = stats["by_day"]
    assert [entry["date"] for entry in by_day] == [
        (today - timedelta(days=6 - offset)).isoformat() for offset in range(7)
    ]
    assert by_day[-1] == {"date": today.isoformat(), "calls": 3, "total_tokens": 180}
    assert by_day[-3] == {
        "date": (today - timedelta(days=2)).isoformat(),
        "calls": 1,
        "total_tokens": 10,
    }
    assert by_day[0] == {
        "date": (today - timedelta(days=6)).isoformat(),
        "calls": 0,
        "total_tokens": 0,
    }


def test_successful_call_without_usage_still_counts(client: TestClient) -> None:
    """成功调用但上游没给 usage：tokens 记 0，calls / by_agent / by_day 仍各算一次。

    design §4.C 的「无 usage 记 0 计入 calls/failed」不只针对失败行——成功行没拿到
    用量时同样不能把这次调用丢掉。
    """
    seed("tutor")
    register_guide(client)

    stats = fetch_stats(client, "?days=1")

    assert stats["totals"] == {
        "calls": 1,
        "failed": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }
    assert stats["by_agent"] == [
        {
            "agent": "tutor",
            "calls": 1,
            "failed": 0,
            "total_tokens": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        }
    ]
    today = datetime.now(UTC).date().isoformat()
    assert stats["by_day"] == [{"date": today, "calls": 1, "total_tokens": 0}]


def test_window_boundary_includes_the_first_day_only(client: TestClient) -> None:
    """区间是「今天往前 days-1 天到 UTC 今天」：days=3 时含 2 天前，不含 3 天前。"""
    seed("question_gen", days_ago=2, usage=(1, 1, 2))
    seed("question_gen", days_ago=3, usage=(50, 50, 100))
    register_guide(client)

    stats = fetch_stats(client, "?days=3")

    assert stats["totals"]["calls"] == 1
    assert stats["totals"]["total_tokens"] == 2
    assert len(stats["by_day"]) == 3


def test_days_out_of_range_and_non_integer_are_rejected(client: TestClient) -> None:
    """days 只收 1–90 的整数：0、91、非整数一律 422，端点自己守边界。"""
    register_guide(client)

    for query in ("?days=0", "?days=91", "?days=abc", "?days=1.5"):
        assert client.get(f"/guide/token-stats{query}").status_code == 422, query
    assert client.get("/guide/token-stats?days=1").status_code == 200
    assert client.get("/guide/token-stats?days=90").status_code == 200


def test_default_window_is_thirty_days(client: TestClient) -> None:
    """不给 days 时默认 30 天：与 design §4.C 的默认值一致，界面与接口不各说各话。"""
    register_guide(client)

    stats = fetch_stats(client)

    assert stats["days"] == 30
    assert len(stats["by_day"]) == 30
