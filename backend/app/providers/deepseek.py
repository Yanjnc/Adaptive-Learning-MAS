"""DeepSeek provider：OpenAI 兼容的 chat/completions 实现。

真实网络只由人工冒烟入口触发；自动化测试注入 MockTransport，不触网。
``complete`` 一次拿全文，``stream`` 用 ``stream=true`` 逐片拿增量（#4）。
上游返回的 ``usage`` 经 ``report_usage`` 上报给外层埋点（#8 C），返回类型不变。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import cast

import httpx2

from app.providers.base import (
    LLMOutputError,
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMTimeoutError,
    LLMUsage,
    report_usage,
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

    @property
    def model_name(self) -> str:
        """Token 统计的 model 字段（#8 C）：生产调用用的是构造时给的模型名。"""
        return self._model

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
        _report_usage_from(data)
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
                        if event.data.strip() == STREAM_DONE:
                            continue
                        data = _decode_chunk(event)
                        # 开了 include_usage 之后，末尾会多一条只带 usage 的分片；
                        # 先上报再用它的 choices（那条没有 choices，不算正文）。
                        _report_usage_from(data)
                        chunk = _delta_text(data)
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
            # 让上游在末尾多发一条只带 usage 的分片（#8 C）：不开启的话，
            # 流式调用拿不到任何 Token 数，统计里就只能记 NULL。
            payload["stream_options"] = {"include_usage": True}
        return payload


def _decode_chunk(event: httpx2.ServerSentEvent) -> dict[str, object]:
    """把一条 SSE 事件解析成 JSON 对象；非 JSON / 非对象都按输出错误暴露。"""
    try:
        data = json.loads(event.data)
    except (ValueError, TypeError) as exc:
        raise LLMOutputError(f"DeepSeek 流式分片格式错误：{exc}") from exc
    if not isinstance(data, dict):
        raise LLMOutputError("DeepSeek 流式分片不是 JSON 对象")
    return cast("dict[str, object]", data)


def _delta_text(data: dict[str, object]) -> str | None:
    """从一条已解析的分片里取出增量文本；``[DONE]`` 与空增量返回 None。

    DeepSeek 的增量形状是 ``choices[0].delta.content``；首片可能只带
    ``role``、末片只带 ``finish_reason``，都不算正文。开启 include_usage 后
    末尾还有一条 ``choices: []`` 的纯 usage 分片，同样没有正文，跳过。
    """
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        raise LLMOutputError("DeepSeek 流式分片缺少 delta")
    delta = first.get("delta")
    if not isinstance(delta, dict):
        raise LLMOutputError("DeepSeek 流式分片缺少 delta")
    content = delta.get("content")
    return content if isinstance(content, str) and content else None


def _report_usage_from(data: object) -> None:
    """把响应体里的 ``usage`` 报给外层埋点；没有或不完整就什么都不报。"""
    usage = _usage_from(data)
    if usage is not None:
        report_usage(usage)


def _usage_from(data: object) -> LLMUsage | None:
    """解析 ``usage`` 对象；三项全缺视为未上报（返回 None，而不是全 NULL 的用量）。"""
    if not isinstance(data, dict):
        return None
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt = _token(usage.get("prompt_tokens"))
    completion = _token(usage.get("completion_tokens"))
    total = _token(usage.get("total_tokens"))
    if prompt is None and completion is None and total is None:
        return None
    return LLMUsage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)


def _token(value: object) -> int | None:
    """Token 计数只收整数（bool 除外）；上游给空值就记为未上报。"""
    return value if isinstance(value, int) and not isinstance(value, bool) else None
