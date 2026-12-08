"""超时与最简重试：借脚本化假 provider 驱动，不触网。"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.providers import LLMOutputError, LLMProvider, LLMRequest, LLMTimeoutError
from app.providers.fake import ScriptedProvider
from app.providers.retry import RetryingProvider


def _request() -> LLMRequest:
    return LLMRequest(system="你是小学数学老师", user="出一道变式题")


def test_timeout_is_retried_and_then_succeeds() -> None:
    """超时后重试一次拿到文本；包装后仍是同一接口，调用方不感知。"""
    fake = ScriptedProvider([LLMTimeoutError("模拟超时"), "重试后的回答"])
    provider: LLMProvider = RetryingProvider(fake, max_attempts=2)

    assert provider.complete(_request()) == "重试后的回答"
    assert len(fake.calls) == 2


def test_exhausted_retries_raise_the_last_structured_error() -> None:
    """重试耗尽后把最后一次结构化异常交给调用方兜底，不吞不包装。"""
    fake = ScriptedProvider([LLMTimeoutError("第一次超时"), LLMTimeoutError("第二次超时")])
    provider = RetryingProvider(fake, max_attempts=2)

    with pytest.raises(LLMTimeoutError, match="第二次超时"):
        provider.complete(_request())
    assert len(fake.calls) == 2


def test_successful_call_is_not_retried() -> None:
    """一次成功即返回，不产生多余调用。"""
    fake = ScriptedProvider(["一次成功"])
    provider = RetryingProvider(fake, max_attempts=3)

    assert provider.complete(_request()) == "一次成功"
    assert len(fake.calls) == 1


def test_malformed_output_is_retried_too() -> None:
    """格式错误按同样的最简重试策略处理。"""
    fake = ScriptedProvider([LLMOutputError("不是合法 JSON"), "合规回答"])
    provider = RetryingProvider(fake, max_attempts=2)

    assert provider.complete(_request()) == "合规回答"
    assert len(fake.calls) == 2


def test_retry_can_be_limited_to_a_single_attempt() -> None:
    """可配置只调用一次，故障立即暴露给调用方。"""
    fake = ScriptedProvider([LLMTimeoutError("模拟超时"), "不应被调用"])
    provider = RetryingProvider(fake, max_attempts=1)

    with pytest.raises(LLMTimeoutError):
        provider.complete(_request())
    assert len(fake.calls) == 1


def test_stream_retries_when_nothing_was_sent_yet() -> None:
    """一片都没发出去就失败：整段重试，学习者不会看到重复内容。"""
    fake = ScriptedProvider([LLMTimeoutError("模拟超时"), "重试后的回答"])
    provider = RetryingProvider(fake, max_attempts=2)

    assert "".join(provider.stream(_request())) == "重试后的回答"
    assert len(fake.calls) == 2


def test_stream_does_not_retry_after_a_chunk_was_sent() -> None:
    """已经发过分片再失败：直接上抛，绝不重放前半段。"""

    class HalfwayProvider(LLMProvider):
        def __init__(self) -> None:
            self.attempts = 0

        def complete(self, request: LLMRequest) -> str:
            raise AssertionError("流式路径不该回落到非流式")

        def stream(self, request: LLMRequest) -> Iterator[str]:
            self.attempts += 1
            yield "前半段"
            raise LLMTimeoutError("中途断流")

    inner = HalfwayProvider()
    provider = RetryingProvider(inner, max_attempts=3)
    seen: list[str] = []

    with pytest.raises(LLMTimeoutError):
        for chunk in provider.stream(_request()):
            seen.append(chunk)

    assert seen == ["前半段"]
    assert inner.attempts == 1
