"""DeepSeek provider：OpenAI 兼容的 chat/completions 实现。

真实网络只由人工冒烟入口触发；自动化测试注入 MockTransport，不触网。
"""

from __future__ import annotations

import httpx2

from app.providers.base import (
    LLMOutputError,
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMTimeoutError,
)

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
COMPLETIONS_PATH = "/chat/completions"
DEFAULT_TIMEOUT = 30.0


class DeepSeekProvider(LLMProvider):
    """统一接口的生产实现；所有失败转成结构化异常交给调用方兜底。"""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._timeout = timeout
        self._transport = transport

    def complete(self, request: LLMRequest) -> str:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            with httpx2.Client(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                response = client.post(COMPLETIONS_PATH, json=payload, headers=headers)
                response.raise_for_status()
        except httpx2.TimeoutException as exc:
            raise LLMTimeoutError(f"DeepSeek 调用超时：{exc}") from exc
        except httpx2.HTTPStatusError as exc:
            raise LLMProviderError(
                f"DeepSeek 调用失败（HTTP {exc.response.status_code}）：{exc}"
            ) from exc
        except httpx2.HTTPError as exc:
            raise LLMProviderError(f"DeepSeek 调用失败：{exc}") from exc

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMOutputError(f"DeepSeek 返回格式错误：{exc}") from exc
        if not isinstance(content, str) or not content:
            raise LLMOutputError("DeepSeek 返回内容为空或非文本")
        return content
