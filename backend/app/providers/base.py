"""统一 LLM 调用接口与结构化异常。

调用方（各智能体）只依赖本模块定义的接口；调用失败一律以 LLMProviderError
子类暴露，交由调用方兜底降级，不中断学习循环（ADR-0001、Implementation Decision 4）。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass


class LLMProviderError(Exception):
    """LLM 调用失败的基类，调用方可据此统一兜底降级。"""


class LLMTimeoutError(LLMProviderError):
    """调用超时。"""


class LLMOutputError(LLMProviderError):
    """模型输出不合规（格式错误或缺少预期内容）。"""


@dataclass(frozen=True)
class LLMRequest:
    """一次 LLM 调用的输入：系统指令与用户提示。"""

    system: str
    user: str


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
