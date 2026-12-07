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


@pytest.fixture
def write_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, int]], Path]:
    """把一份配置写成文件并让应用读它；清掉 lru_cache 避免串味。"""

    def _write(config: dict[str, int]) -> Path:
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


def test_loads_window_size_from_config_file(write_config: Callable[[dict[str, int]], Path]) -> None:
    """窗口 N 来自配置文件：配置写 5，应用就用 5。"""
    write_config({"mastery_window_size": 5})

    assert load_config().mastery_window_size == 5


def test_rejects_window_size_below_one(
    write_config: Callable[[dict[str, int]], Path],
) -> None:
    """窗口 N 配成 0 没有意义，加载即拒绝。"""
    write_config({"mastery_window_size": 0})

    with pytest.raises(ConfigError):
        load_config()


def test_rejects_config_without_window_size(
    write_config: Callable[[dict[str, int]], Path],
) -> None:
    """缺窗口 N 的配置不合法，加载即拒绝。"""
    write_config({})

    with pytest.raises(ConfigError):
        load_config()
