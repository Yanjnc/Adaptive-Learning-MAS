"""集中配置：窗口 N 等参数集中在一处，改配置文件即改行为，不改代码。

默认读 backend/app/data/config.json，可用环境变量 ADAPTIVE_MATH_CONFIG
另指定路径（与 ADAPTIVE_MATH_DB 同一套约定）。坏配置加载即失败。
"""

from __future__ import annotations

import json
import os
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import BaseModel, Field, ValidationError, model_validator


class ConfigError(ValueError):
    """配置不合法：加载阶段即失败，不带病运行。"""


class MasteryAlgorithm(StrEnum):
    """掌握度算法：ELO + 遗忘曲线（默认）或滑动窗口（对比基线）。"""

    ELO = "elo"
    SLIDING_WINDOW = "sliding_window"


class AppConfig(BaseModel):
    """应用级集中配置。"""

    mastery_algorithm: MasteryAlgorithm = Field(
        default=MasteryAlgorithm.ELO,
        description="掌握度算法：elo（默认，ELO + 遗忘曲线）或 sliding_window（对比基线）",
    )
    mastery_window_size: int = Field(gt=0, description="掌握度滑动窗口 N（最近 N 题）")
    correct_streak_to_raise_difficulty: int = Field(ge=1, description="连续答对多少题升一档难度")
    wrong_streak_to_lower_difficulty: int = Field(ge=1, description="连续答错多少题降一档难度")
    mastery_threshold: float = Field(gt=0, le=1, description="掌握度达标阈值（0–1）")
    neutral_prior_mastery: float = Field(
        ge=0, lt=1, description="中性先验掌握度：没练过的知识点的起步掌握度"
    )
    question_generation_attempts: int = Field(
        default=3, ge=1, description="出题失败（provider 报错或校验不合格）后最多尝试几次"
    )
    elo_k_factor: float = Field(
        default=64.0, gt=0, allow_inf_nan=False, description="ELO 更新步长 K"
    )
    elo_rating_scale: float = Field(
        default=100.0, gt=0, allow_inf_nan=False, description="ELO 逻辑曲线尺度"
    )
    elo_initial_rating: float = Field(
        default=1000.0, allow_inf_nan=False, description="每个知识点能力评分的起步值"
    )
    elo_reference_rating: float = Field(
        default=1000.0, allow_inf_nan=False, description="换算掌握度 0.5 对应的参考评分"
    )
    elo_difficulty_low: float = Field(
        default=900.0, allow_inf_nan=False, description="低难度档对应的题目评分"
    )
    elo_difficulty_medium: float = Field(
        default=1000.0, allow_inf_nan=False, description="中难度档对应的题目评分"
    )
    elo_difficulty_high: float = Field(
        default=1100.0, allow_inf_nan=False, description="高难度档对应的题目评分"
    )
    elo_half_life_days: float = Field(
        default=7.0, gt=0, allow_inf_nan=False, description="遗忘曲线半衰期（天）"
    )

    @model_validator(mode="after")
    def _neutral_prior_below_threshold(self) -> Self:
        """中性先验必须低于达标阈值：否则新学习者一步没练就『全部达标』，无点可选。"""
        if self.neutral_prior_mastery >= self.mastery_threshold:
            raise ValueError("中性先验掌握度必须低于达标阈值")
        return self

    @model_validator(mode="after")
    def _elo_difficulty_ratings_ordered(self) -> Self:
        """低/中/高难度评分必须严格递增：否则难度档失去区分度。"""
        if not (self.elo_difficulty_low < self.elo_difficulty_medium < self.elo_difficulty_high):
            raise ValueError("ELO 难度评分必须满足 low < medium < high")
        return self


def config_path() -> Path:
    configured = os.environ.get("ADAPTIVE_MATH_CONFIG")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parent / "data" / "config.json"


@lru_cache(maxsize=1)
def load_config() -> AppConfig:
    """读取并校验集中配置；文件缺失、JSON 坏、字段不合法一律 ConfigError。"""
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return AppConfig.model_validate(data)
    except FileNotFoundError as exc:
        raise ConfigError(f"配置文件不存在: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON: {path}") from exc
    except ValidationError as exc:
        raise ConfigError(f"配置字段缺失或不合法: {exc}") from exc
