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

    provider: LLMProvider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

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

    provider = DeepSeekProvider("test-key", timeout=7.5, transport=httpx2.MockTransport(handler))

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


def _stream_body(deltas: list[dict[str, object]]) -> str:
    """按 OpenAI 兼容格式拼一条 SSE 响应体：每个增量一条 data，末条 [DONE]。"""
    lines = [
        "data: " + json.dumps({"choices": [{"delta": delta}]}, ensure_ascii=False) + "\n"
        for delta in deltas
    ]
    lines.append("data: [DONE]\n")
    return "\n".join(lines) + "\n"


def _stream_response(deltas: list[dict[str, object]]) -> httpx2.Response:
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text=_stream_body(deltas),
    )


def test_deepseek_stream_forwards_deltas_and_asks_for_stream_mode() -> None:
    """流式调用显式要 ``stream=true``，并把增量按到达顺序原样交出去。"""
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return _stream_response(
            [{"content": "先看"}, {"content": "看 2 + 5"}, {"content": " 怎么算。"}]
        )

    provider: LLMProvider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    assert list(provider.stream(_REQUEST)) == ["先看", "看 2 + 5", " 怎么算。"]
    payload = json.loads(seen[0].content)
    assert payload["stream"] is True
    assert payload["messages"][1] == {"role": "user", "content": "出一道变式题"}


def test_deepseek_stream_skips_chunks_without_content() -> None:
    """首片只带 role、末片只带 finish_reason：都不算正文，跳过即可。"""
    body = (
        'data: {"choices":[{"delta":{"role":"assistant"}}]}\n'
        "\n"
        'data: {"choices":[{"delta":{"content":"好的"}}]}\n'
        "\n"
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n'
        "\n"
        "data: [DONE]\n"
        "\n"
    )

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    assert list(provider.stream(_REQUEST)) == ["好的"]


def test_deepseek_stream_without_content_is_an_output_error() -> None:
    """连上了却一片正文都没有：按格式错误暴露，不让调用方以为模型说了空话。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return _stream_response([])

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMOutputError):
        list(provider.stream(_REQUEST))


def test_deepseek_stream_malformed_chunk_becomes_structured_error() -> None:
    """分片不是合法 JSON：同样按输出错误暴露，不把半截数据交给调用方。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="data: not json\n\n",
        )

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMOutputError):
        list(provider.stream(_REQUEST))


def test_deepseek_stream_http_failure_becomes_structured_error() -> None:
    """流式请求遇到错误状态码，同样映射成带状态码的结构化异常。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(429, json={"error": "rate limited"})

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMProviderError, match="429"):
        list(provider.stream(_REQUEST))


def test_deepseek_stream_timeout_becomes_structured_error() -> None:
    """流式请求超时映射为结构化超时异常，交由调用方兜底。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.TimeoutException("模拟网络超时")

    provider = DeepSeekProvider("test-key", transport=httpx2.MockTransport(handler))

    with pytest.raises(LLMTimeoutError, match="模拟网络超时"):
        list(provider.stream(_REQUEST))
