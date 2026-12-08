"""统一 LLM provider 接口缝隙。

调用方只依赖接口与结构化异常；不感知 DeepSeek 或假实现的具体形态（ADR-0001）。
"""

from __future__ import annotations

import pytest

from app.providers import (
    LLMOutputError,
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMTimeoutError,
)


def test_caller_passes_prompt_through_the_provider_interface() -> None:
    """调用方经接口下发提示并拿到文本，提示内容原样到达实现。"""

    class EchoProvider(LLMProvider):
        def complete(self, request: LLMRequest) -> str:
            return f"回答：{request.user}"

    def ask_tutor(provider: LLMProvider, question: str) -> str:
        return provider.complete(LLMRequest(system="用小学生能听懂的话回答", user=question))

    assert ask_tutor(EchoProvider(), "3 + 4 = ?") == "回答：3 + 4 = ?"


@pytest.mark.parametrize(
    "fault",
    [LLMTimeoutError("调用超时"), LLMOutputError("返回格式错误")],
)
def test_llm_fault_is_structured_so_caller_can_degrade(fault: LLMProviderError) -> None:
    """失败统一抛 LLMProviderError 子类，调用方可捕获后兜底降级，不中断循环。"""

    class FailingProvider(LLMProvider):
        def complete(self, request: LLMRequest) -> str:
            raise fault

    def ask_with_fallback(provider: LLMProvider) -> str:
        try:
            return provider.complete(LLMRequest(system="", user="出一道题"))
        except LLMProviderError:
            return "稍后再试"

    assert ask_with_fallback(FailingProvider()) == "稍后再试"


def test_stream_falls_back_to_a_single_chunk_by_default() -> None:
    """只实现 ``complete`` 的 provider 也能被流式调用：整段作为唯一分片。

    默认实现让「会不会流式」变成可选的优化而不是接入门槛——测试里的假
    provider、以及将来新写的 provider 都不必先学会分片才能被答疑用上。
    """

    class EchoProvider(LLMProvider):
        def complete(self, request: LLMRequest) -> str:
            return f"回答：{request.user}"

    request = LLMRequest(system="用小学生能听懂的话回答", user="3 + 4 = ?")

    assert list(EchoProvider().stream(request)) == ["回答：3 + 4 = ?"]
