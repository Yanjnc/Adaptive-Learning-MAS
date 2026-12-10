"""脚本化假 provider：按脚本返回响应并可注入故障，供测试在 provider 缝隙驱动。

``complete`` 一次交回整段，``stream`` 把同一段按 ``chunk_size`` 切开逐片交出：
两者消费同一份脚本，所以「流式多片」与「非流式一整段」是同一句回复的两种
呈现，测试才能分别断言分片序列与最终正文。
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from app.providers.base import LLMProvider, LLMProviderError, LLMRequest


class ScriptedProvider(LLMProvider):
    """按序消费脚本；脚本项是正常文本或结构化故障，并记下每次调用的请求。"""

    def __init__(self, script: Sequence[str | LLMProviderError], *, chunk_size: int = 4) -> None:
        self._script = list(script)
        self._index = 0
        self._chunk_size = chunk_size
        self.calls: list[LLMRequest] = []

    @property
    def provider_name(self) -> str:
        return "scripted"

    def complete(self, request: LLMRequest) -> str:
        outcome = self._next(request)
        if isinstance(outcome, LLMProviderError):
            raise outcome
        return outcome

    def stream(self, request: LLMRequest) -> Iterator[str]:
        """按 ``chunk_size`` 切片交出；故障项在交出任何分片之前抛出。"""
        outcome = self._next(request)
        if isinstance(outcome, LLMProviderError):
            raise outcome
        for start in range(0, len(outcome), self._chunk_size):
            yield outcome[start : start + self._chunk_size]

    def _next(self, request: LLMRequest) -> str | LLMProviderError:
        """取下一个脚本项并记下这次调用；脚本用尽即报错，暴露多余的调用。"""
        self.calls.append(request)
        if self._index >= len(self._script):
            raise AssertionError("脚本已耗尽：假 provider 收到了超出脚本的调用")
        outcome = self._script[self._index]
        self._index += 1
        return outcome
