"""模拟学生：由 LLM 扮演、可配置水平与错误模式的假想学习者。

模拟学生只负责「读题 → 经 provider 给出一个作答」，不接触判分、掌握度或路径
规划；这些仍由协调者的真实学习循环决定。水平与错误模式写进提示词，同时由
离线 provider 按同一份标记做确定性模拟，因此离线批量评估可复现、不依赖真实
DeepSeek API。
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, Field

from app.models import Question
from app.providers import LLMProvider, LLMRequest

STUDENT_SYSTEM_PROMPT = (
    "你正在扮演一名人教版小学数学学习者（模拟学生）。"
    "请根据给定的水平与错误模式，独立作答题目；只输出一个整数答案，不要解释。"
)

_ANSWER_NUMBER = re.compile(r"\d+")


class ErrorPattern(StrEnum):
    """模拟学生的错误模式：决定在什么情况下故意答错。"""

    NONE = "none"
    """稳定发挥：全部答对（上限基线）。"""

    RANDOM = "random"
    """随机失误：按水平折算的正确概率由种子决定每次对错。"""

    PERIODIC = "periodic"
    """周期粗心：按水平折算的间隔，每 k 题错一题（确定性）。"""

    ALWAYS_WRONG = "always_wrong"
    """总是答错（下限基线）。"""


_PATTERN_DESCRIPTIONS: dict[ErrorPattern, str] = {
    ErrorPattern.NONE: "稳定发挥，全部答对",
    ErrorPattern.RANDOM: "按水平概率随机失误",
    ErrorPattern.PERIODIC: "按水平折算的间隔周期性粗心答错",
    ErrorPattern.ALWAYS_WRONG: "总是答错",
}


class SimulatedStudentConfig(BaseModel):
    """单个模拟学生的配置。"""

    level: float = Field(ge=0, le=1, description="水平：0 最弱、1 最强")
    error_pattern: ErrorPattern = ErrorPattern.RANDOM
    seed: int = 0


class SimulatedStudent:
    """调用 LLM provider 扮演模拟学生作答。"""

    def __init__(self, provider: LLMProvider, config: SimulatedStudentConfig) -> None:
        self._provider = provider
        self._config = config

    @property
    def config(self) -> SimulatedStudentConfig:
        return self._config

    def answer(self, question: Question, attempt_index: int) -> str:
        """就当前题生成一个作答；``attempt_index`` 从 0 起，供错误模式与种子使用。"""
        request = self._request(question, attempt_index)
        raw = self._provider.complete(request)
        return _parse_answer(raw)

    def _request(self, question: Question, attempt_index: int) -> LLMRequest:
        user = "\n".join(
            [
                "角色: 模拟学生",
                f"水平: {self._config.level:.2f}",
                f"错误模式: {self._config.error_pattern.value}",
                f"错误模式说明: {_PATTERN_DESCRIPTIONS[self._config.error_pattern]}",
                f"作答序号: {attempt_index}",
                f"随机种子: {self._config.seed}",
                f"知识点: {question.knowledge_point.id}",
                f"知识点名称: {question.knowledge_point.name}",
                f"难度: {question.difficulty.value}",
                f"题目: {question.stem}",
            ]
        )
        return LLMRequest(
            system=STUDENT_SYSTEM_PROMPT,
            user=user,
            agent="simulated_student",
        )


def _parse_answer(raw: str) -> str:
    """从 LLM 回复中取出整数作答；取不到就原样返回（由判分按答错处理）。"""
    match = _ANSWER_NUMBER.search(raw)
    if match is None:
        return raw.strip()
    return match.group(0)
