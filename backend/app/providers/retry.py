"""最简重试：包装任意 provider，对结构化失败重试，接口保持不变。"""

from __future__ import annotations

from collections.abc import Iterator

from app.providers.base import LLMProvider, LLMProviderError, LLMRequest


class RetryingProvider(LLMProvider):
    """为内层 provider 叠加固定次数重试；调用方仍只依赖 LLMProvider。"""

    def __init__(self, inner: LLMProvider, *, max_attempts: int = 2) -> None:
        self._inner = inner
        self._max_attempts = max_attempts

    @property
    def provider_name(self) -> str:
        """透传内层实现标识：重试不改变「谁在服务」。"""
        return self._inner.provider_name

    def complete(self, request: LLMRequest) -> str:
        attempts_left = self._max_attempts
        while True:
            try:
                return self._inner.complete(request)
            except LLMProviderError:
                attempts_left -= 1
                if attempts_left <= 0:
                    raise

    def stream(self, request: LLMRequest) -> Iterator[str]:
        """流式重试：只在「一片都还没发出去」时重试。

        已经发过分片再重试，会把前半段原样重放一遍，学习者会看到重复内容；
        中途失败因此一律上抛，由调用方把整段换成兜底提示（协调者的既有降级）。
        """
        attempts_left = self._max_attempts
        while True:
            produced = False
            try:
                for chunk in self._inner.stream(request):
                    produced = True
                    yield chunk
                return
            except LLMProviderError:
                attempts_left -= 1
                if produced or attempts_left <= 0:
                    raise
