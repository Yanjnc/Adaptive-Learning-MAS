"""DeepSeek provider：OpenAI 兼容的 chat/completions 实现。

真实网络只由人工冒烟入口触发；自动化测试注入 MockTransport，不触网。
``complete`` 一次拿全文，``stream`` 用 ``stream=true`` 逐片拿增量（#4）。
"""

from __future__ import annotations

import json
from collections.abc import Iterator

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
# 流式结束标记：OpenAI 兼容接口在最后发一条 data: [DONE]。
STREAM_DONE = "[DONE]"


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

    @property
    def provider_name(self) -> str:
        return "deepseek"

    def complete(self, request: LLMRequest) -> str:
        payload = self._payload(request, stream=False)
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

    def stream(self, request: LLMRequest) -> Iterator[str]:
        """``stream=true`` 透传，逐片产出增量文本；首片到得快慢只由上游决定。

        分片原样转发，不攒批、不改写：攒批会把首字等待又加回来，正是本票要
        消掉的东西。解析失败、HTTP 失败、超时一律抛结构化异常——此时可能
        已经产出过若干片，调用方（Tutor → 协调者）负责把整段换成兜底提示。
        """
        payload = self._payload(request, stream=True)
        headers = {"Authorization": f"Bearer {self._api_key}"}
        produced = False
        try:
            with httpx2.Client(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                with client.stream(
                    "POST", COMPLETIONS_PATH, json=payload, headers=headers
                ) as response:
                    response.raise_for_status()
                    for event in httpx2.EventSource(response):
                        chunk = _delta_text(event)
                        if chunk is None:
                            continue
                        produced = True
                        yield chunk
        except httpx2.TimeoutException as exc:
            raise LLMTimeoutError(f"DeepSeek 流式调用超时：{exc}") from exc
        except httpx2.HTTPStatusError as exc:
            raise LLMProviderError(
                f"DeepSeek 流式调用失败（HTTP {exc.response.status_code}）：{exc}"
            ) from exc
        except httpx2.HTTPError as exc:
            raise LLMProviderError(f"DeepSeek 流式调用失败：{exc}") from exc

        if not produced:
            # 连上却一片内容都没有：按格式错误暴露，别让调用方以为模型说了空话。
            raise LLMOutputError("DeepSeek 流式返回没有内容")

    def _payload(self, request: LLMRequest, *, stream: bool) -> dict[str, object]:
        """请求体：两种调用共用一套消息与模型，只有 ``stream`` 开关不同。"""
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        if stream:
            payload["stream"] = True
        return payload


def _delta_text(event: httpx2.ServerSentEvent) -> str | None:
    """从一条 SSE 事件里取出增量文本；``[DONE]`` 与空增量返回 None。

    DeepSeek 的增量形状是 ``choices[0].delta.content``；首片可能只带
    ``role``、末片只带 ``finish_reason``，两种都没有正文，跳过即可。
    """
    if event.data.strip() == STREAM_DONE:
        return None
    try:
        data = json.loads(event.data)
        delta = data["choices"][0]["delta"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMOutputError(f"DeepSeek 流式分片格式错误：{exc}") from exc
    content = delta.get("content") if isinstance(delta, dict) else None
    return content if isinstance(content, str) and content else None
