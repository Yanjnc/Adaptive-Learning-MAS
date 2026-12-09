"""人工冒烟：用真实 DeepSeek 验证连通性与出题质量，不进自动化测试。

仓库默认没有真实 API key，不要在没有授权 key 的环境下运行。
用法（在 backend/ 下）：
    DEEPSEEK_API_KEY=sk-... python scripts/smoke_deepseek.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers import LLMProvider, LLMProviderError, LLMRequest  # noqa: E402
from app.providers.deepseek import DeepSeekProvider  # noqa: E402
from app.providers.retry import RetryingProvider  # noqa: E402


def main() -> int:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        print("未设置 DEEPSEEK_API_KEY；本仓库无真实 key，冒烟需人工提供。")
        return 2

    provider: LLMProvider = RetryingProvider(DeepSeekProvider(api_key), max_attempts=2)
    try:
        reply = provider.complete(
            LLMRequest(
                system="你是小学数学老师，用小学生能听懂的话出题。",
                user="围绕 10 以内加法出一道变式题，只输出题目本身。",
            )
        )
    except LLMProviderError as exc:
        print(f"DeepSeek 冒烟失败：{exc}")
        return 1

    print(f"DeepSeek 冒烟成功，返回：{reply}")
    print("请人工确认：题目是否贴合人教版表述、难度是否合适。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
