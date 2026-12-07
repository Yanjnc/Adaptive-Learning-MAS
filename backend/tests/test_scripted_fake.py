"""脚本化假 provider：按序响应、调用序列与提示内容可断言、故障可编程注入。"""

from __future__ import annotations

import pytest

from app.providers import LLMOutputError, LLMProvider, LLMRequest, LLMTimeoutError
from app.providers.fake import ScriptedProvider


def _request(user: str) -> LLMRequest:
    return LLMRequest(system="你是小学数学老师", user=user)


def test_fake_returns_scripted_responses_in_order() -> None:
    """假实现按脚本顺序返回预设响应。"""
    provider: LLMProvider = ScriptedProvider(["第一题", "第二题"])

    assert provider.complete(_request("出题")) == "第一题"
    assert provider.complete(_request("下一题")) == "第二题"


def test_fake_records_call_sequence_and_prompt_content() -> None:
    """在 provider 缝隙上可断言调用序列与提示内容。"""
    provider = ScriptedProvider(["a", "b"])

    provider.complete(_request("3 + 4 = ?"))
    provider.complete(_request("8 - 5 = ?"))

    assert provider.calls == [
        LLMRequest(system="你是小学数学老师", user="3 + 4 = ?"),
        LLMRequest(system="你是小学数学老师", user="8 - 5 = ?"),
    ]


def test_fake_injects_timeout_then_continues_script() -> None:
    """可编程注入超时故障，后续脚本项仍按序生效。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时"), "恢复后的回答"])

    with pytest.raises(LLMTimeoutError, match="模拟超时"):
        provider.complete(_request("出题"))
    assert provider.complete(_request("出题")) == "恢复后的回答"


def test_fake_injects_malformed_output() -> None:
    """可编程注入格式错误故障。"""
    provider = ScriptedProvider([LLMOutputError("不是合法 JSON")])

    with pytest.raises(LLMOutputError, match="不是合法 JSON"):
        provider.complete(_request("出题"))


def test_script_exhaustion_is_reported() -> None:
    """脚本耗尽时明确失败，不静默返回默认值掩盖测试设置错误。"""
    provider = ScriptedProvider([])

    with pytest.raises(AssertionError, match="脚本已耗尽"):
        provider.complete(_request("出题"))
