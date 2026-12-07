"""DeepSeek 实现：用 MockTransport 顶替真实 HTTP 边界，自动化测试不触网。"""

from __future__ import annotations

import json

import httpx2
import pytest

from app.providers import (
    LLMOutputError,
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMTimeoutError,
)
from app.providers.deepseek import DeepSeekProvider

_REQUEST = LLMRequest(system="你是小学数学老师", user="出一道变式题")


def _ok_response(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, json={"choices": [{"message": {"content": "8 - 5 = ?"}}]})


def test_deepseek_sends_prompt_and_returns_generated_text() -> None:
    """真实实现经统一接口下发系统/用户提示，并解析返回文本。"""
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return _ok_response(request)

    provider: LLMProvider = DeepSeekProvider(
        "test-key", transport=httpx2.MockTransport(handler)
    )

    assert provider.complete(_REQUEST) == "8 - 5 = ?"
    request = seen[0]
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert request.headers["Authorization"] == "Bearer test-key"
    assert json.loads(request.content) == {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "你是小学数学老师"},
            {"role": "user", "content": "出一道变式题"},
        ],
    }


def test_deepseek_applies_configured_timeout() -> None:
    """超时参数传到 HTTP 边界，生产调用不会无限等待。"""
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return _ok_response(request)

    provider = DeepSeekProvider(
        "test-key", timeout=7.5, transport=httpx2.MockTransport(handler)
    )

    provider.complete(_REQUEST)

    timeout = seen[0].extensions["timeout"]
    assert timeout["read"] == 7.5
    assert timeout["connect"] == 7.5


def test_deepseek_timeout_becomes_structured_error() -> None:
    """网络超时映射为结构化超时异常，交由调用方兜底。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.TimeoutException("模拟网络超时")

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMTimeoutError, match="模拟网络超时"):
        provider.complete(_REQUEST)


@pytest.mark.parametrize(
    "payload",
    [
        {"unexpected": "shape"},
        {"choices": []},
        {"choices": [{"message": {}}]},
    ],
)
def test_deepseek_malformed_response_becomes_structured_error(
    payload: dict[str, object],
) -> None:
    """响应缺少预期内容时抛结构化输出异常，不把不可信内容交给调用方。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=payload)

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMOutputError):
        provider.complete(_REQUEST)


def test_deepseek_non_json_response_becomes_structured_error() -> None:
    """非 JSON 响应同样按格式错误暴露。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, text="not json")

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMOutputError):
        provider.complete(_REQUEST)


def test_deepseek_http_failure_becomes_structured_error() -> None:
    """DeepSeek 返回错误状态时映射为结构化异常，消息带上状态码。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(429, json={"error": "rate limited"})

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMProviderError, match="429"):
        provider.complete(_REQUEST)
