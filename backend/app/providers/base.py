"""统一 LLM 调用接口与结构化异常。

调用方（各智能体）只依赖本模块定义的接口；调用失败一律以 LLMProviderError
子类暴露，交由调用方兜底降级，不中断学习循环（ADR-0001、Implementation Decision 4）。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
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
