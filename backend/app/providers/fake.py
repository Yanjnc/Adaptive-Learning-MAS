"""脚本化假 provider：按脚本返回响应并可注入故障，供测试在 provider 缝隙驱动。"""

from __future__ import annotations

from collections.abc import Sequence

from app.providers.base import LLMProvider, LLMProviderError, LLMRequest


class ScriptedProvider(LLMProvider):
    """按序消费脚本；脚本项是正常文本或结构化故障，并记下每次调用的请求。"""

    def __init__(self, script: Sequence[str | LLMProviderError]) -> None:
        self._script = list(script)
        self._index = 0
        self.calls: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> str:
        self.calls.append(request)
        if self._index >= len(self._script):
            raise AssertionError("脚本已耗尽：假 provider 收到了超出脚本的调用")
        outcome = self._script[self._index]
        self._index += 1
        if isinstance(outcome, LLMProviderError):
            raise outcome
        return outcome
