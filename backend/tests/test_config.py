"""集中配置的加载行为：改 data/config.json 即可调参，不改代码。

窗口 N 从配置文件读取（ADAPTIVE_MATH_CONFIG 可另指定路径），
坏配置在加载阶段即失败，不把非法参数带进学习循环。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from app.config import ConfigError, load_config

# 各组参数的合法取值：测某一组时，其余组用这些值补齐（配置字段一律必填）。
PATH_PLANNING = {"mastery_threshold": 0.8, "neutral_prior_mastery": 0.5}
DIFFICULTY = {"correct_streak_to_raise_difficulty": 2, "wrong_streak_to_lower_difficulty": 1}


@pytest.fixture
def write_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, int | float]], Path]:
    """把一份配置写成文件并让应用读它；清掉 lru_cache 避免串味。"""

    def _write(config: dict[str, int | float]) -> Path:
        path = tmp_path / "config.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        monkeypatch.setenv("ADAPTIVE_MATH_CONFIG", str(path))
        load_config.cache_clear()
        return path

    return _write


@pytest.fixture(autouse=True)
def restore_config_cache() -> None:
    """无论测试怎么改环境变量，结束后都让下个测试重新按默认配置加载。"""
    load_config.cache_clear()


def test_loads_window_size_from_config_file(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """窗口 N 来自配置文件：配置写 5，应用就用 5。"""
    write_config({"mastery_window_size": 5, **PATH_PLANNING, **DIFFICULTY})

    assert load_config().mastery_window_size == 5


def test_rejects_window_size_below_one(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """窗口 N 配成 0 没有意义，加载即拒绝。"""
    write_config({"mastery_window_size": 0, **PATH_PLANNING, **DIFFICULTY})

    with pytest.raises(ConfigError):
        load_config()


def test_rejects_config_without_window_size(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """缺窗口 N 的配置不合法，加载即拒绝。"""
    write_config({**PATH_PLANNING, **DIFFICULTY})

    with pytest.raises(ConfigError):
        load_config()


def test_loads_mastery_thresholds_from_config_file(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """路径规划的阈值来自配置文件：达标阈值写 0.7、中性先验写 0.4，应用就用这两个值。"""
    write_config(
        {
            "mastery_window_size": 3,
            **DIFFICULTY,
            "mastery_threshold": 0.7,
            "neutral_prior_mastery": 0.4,
        }
    )

    config = load_config()

    assert config.mastery_threshold == 0.7
    assert config.neutral_prior_mastery == 0.4


@pytest.mark.parametrize("threshold", [0, 1.01])
def test_rejects_mastery_threshold_outside_unit_interval(
    write_config: Callable[[dict[str, int | float]], Path], threshold: float
) -> None:
    """掌握度是 0–1 的正确率：达标阈值不在 (0, 1] 内就没有意义，加载即拒绝。"""
    write_config(
        {
            "mastery_window_size": 3,
            **DIFFICULTY,
            "neutral_prior_mastery": 0.5,
            "mastery_threshold": threshold,
        }
    )

    with pytest.raises(ConfigError):
        load_config()


@pytest.mark.parametrize("prior", [-0.1, 1])
def test_rejects_neutral_prior_outside_unit_interval(
    write_config: Callable[[dict[str, int | float]], Path], prior: float
) -> None:
    """中性先验掌握度是 0–1 之间的值，越界即拒绝。"""
    write_config(
        {
            "mastery_window_size": 3,
            **DIFFICULTY,
            "mastery_threshold": 0.8,
            "neutral_prior_mastery": prior,
        }
    )

    with pytest.raises(ConfigError):
        load_config()


def test_rejects_neutral_prior_reaching_mastery_threshold(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """中性先验必须低于达标阈值：否则新学习者一步没练就『全部达标』，无点可选。"""
    write_config(
        {
            "mastery_window_size": 3,
            **DIFFICULTY,
            "mastery_threshold": 0.6,
            "neutral_prior_mastery": 0.6,
        }
    )

    with pytest.raises(ConfigError):
        load_config()


def test_loads_difficulty_streak_thresholds_from_config_file(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """升降档阈值来自配置文件：配置写 3 题升档、2 题降档，应用就用这组阈值。"""
    write_config(
        {
            "mastery_window_size": 3,
            **PATH_PLANNING,
            "correct_streak_to_raise_difficulty": 3,
            "wrong_streak_to_lower_difficulty": 2,
        }
    )

    config = load_config()

    assert config.correct_streak_to_raise_difficulty == 3
    assert config.wrong_streak_to_lower_difficulty == 2


@pytest.mark.parametrize(
    "field", ["correct_streak_to_raise_difficulty", "wrong_streak_to_lower_difficulty"]
)
def test_rejects_difficulty_streak_threshold_below_one(
    write_config: Callable[[dict[str, int | float]], Path], field: str
) -> None:
    """升降档阈值至少为 1：配成 0 时规则永远触发不了，加载即拒绝。"""
    write_config(
        {
            "mastery_window_size": 3,
            **PATH_PLANNING,
            "correct_streak_to_raise_difficulty": 2,
            "wrong_streak_to_lower_difficulty": 1,
            field: 0,
        }
    )

    with pytest.raises(ConfigError):
        load_config()


def test_question_generation_attempts_defaults_to_three(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """老配置不写尝试次数时默认 3 次：升级配置不必改旧文件。"""
    write_config({"mastery_window_size": 3, **PATH_PLANNING, **DIFFICULTY})

    assert load_config().question_generation_attempts == 3


def test_loads_question_generation_attempts_from_config_file(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """出题尝试次数来自配置文件：写 5 就用 5。"""
    write_config(
        {
            "mastery_window_size": 3,
            **PATH_PLANNING,
            **DIFFICULTY,
            "question_generation_attempts": 5,
        }
    )

    assert load_config().question_generation_attempts == 5


def test_rejects_question_generation_attempts_below_one(
    write_config: Callable[[dict[str, int | float]], Path],
) -> None:
    """尝试次数至少为 1：配成 0 时一次都不试，出题永远失败。"""
    write_config(
        {
            "mastery_window_size": 3,
            **PATH_PLANNING,
            **DIFFICULTY,
            "question_generation_attempts": 0,
        }
    )

    with pytest.raises(ConfigError):
        load_config()
