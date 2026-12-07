"""最简重试：包装任意 provider，对结构化失败重试，接口保持不变。"""

from __future__ import annotations

from app.providers.base import LLMProvider, LLMProviderError, LLMRequest


class RetryingProvider(LLMProvider):
    """为内层 provider 叠加固定次数重试；调用方仍只依赖 LLMProvider。"""

    def __init__(self, inner: LLMProvider, *, max_attempts: int = 2) -> None:
        self._inner = inner
        self._max_attempts = max_attempts

    def complete(self, request: LLMRequest) -> str:
        attempts_left = self._max_attempts
        while True:
            try:
                return self._inner.complete(request)
            except LLMProviderError:
                attempts_left -= 1
                if attempts_left <= 0:
                    raise
