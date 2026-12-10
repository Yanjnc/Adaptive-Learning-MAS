"""统一 LLM 调用接口与结构化异常。

调用方（各智能体）只依赖本模块定义的接口；调用失败一律以 LLMProviderError
子类暴露，交由调用方兜底降级，不中断学习循环（ADR-0001、Implementation Decision 4）。

Token 用量（#8 C）也在这里留一个上报缝隙：provider 解析到上游 ``usage`` 时
``report_usage`` 一次，谁在听由 ``collect_usage`` 决定——埋点（``MeteredProvider``）
在外层开收集器，provider 不必知道自己被记账。返回类型不变，未上报即按 NULL 记账。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TypeAlias

UsageSink: TypeAlias = "Callable[[LLMUsage], None]"


class LLMProviderError(Exception):
    """LLM 调用失败的基类，调用方可据此统一兜底降级。"""


class LLMTimeoutError(LLMProviderError):
    """调用超时。"""


class LLMOutputError(LLMProviderError):
    """模型输出不合规（格式错误或缺少预期内容）。"""


@dataclass(frozen=True)
class LLMUsage:
    """上游报的 Token 用量；任何一项没给就是 None，不补 0。"""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class LLMRequest:
    """一次 LLM 调用的输入：系统指令与用户提示，外加发起它的智能体名。"""

    system: str
    user: str
    # agent 带默认值：老调用与测试不必改，未标明时归入 unknown（Token 统计按它分组）。
    agent: str = "unknown"


_usage_sink: ContextVar[UsageSink | None] = ContextVar("llm_usage_sink", default=None)


def report_usage(usage: LLMUsage) -> None:
    """provider 解析到上游 usage 时调用；没有收集器时安静丢弃。"""
    sink = _usage_sink.get()
    if sink is not None:
        sink(usage)


@contextmanager
def collect_usage(sink: UsageSink) -> Iterator[None]:
    """包住一次真实 provider 调用，把期间上报的用量交给 ``sink``。

    用 ContextVar 而非全局变量：并发请求各占一份上下文，记账不会串号。
    """
    token = _usage_sink.set(sink)
    try:
        yield
    finally:
        _usage_sink.reset(token)


class LLMProvider(ABC):
    """统一调用接口；实现可替换，调用方不感知具体实现。"""

    @abstractmethod
    def complete(self, request: LLMRequest) -> str:
        """按提示生成文本；失败抛 LLMProviderError 子类，由调用方兜底。"""
        ...

    def stream(self, request: LLMRequest) -> Iterator[str]:
        """按分片生成文本；失败同样抛 LLMProviderError 子类。

        默认实现退化为「一次 ``complete``，整段作为唯一分片」：不是真流式，
        但语义与 ``complete`` 完全一致，所以任何已有实现（含测试里的假
        provider）都不必改就能被流式调用方使用，降级路径也就天然覆盖到了。
        能真流式的实现（``DeepSeekProvider``）覆盖本方法。

        分片边界不保证落在标点上，也不保证一次一个字：调用方只能把它当
        「可增量追加的文本片段」，不能假设分片本身是完整句子。
        """
        yield self.complete(request)

    @property
    def provider_name(self) -> str:
        """实现标识（轨迹埋点的 provider 字段，#13）：子类覆盖为稳定名称。"""
        return "unknown"

    @property
    def model_name(self) -> str:
        """模型标识（Token 统计的 model 字段，#8 C）：不知道就回空串。"""
        return ""
