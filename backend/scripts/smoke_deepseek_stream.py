"""人工冒烟：用真实 DeepSeek 量流式首片延迟（#4 验收「首字节 < 2s」）。

仓库默认没有真实 API key，不要在没有授权 key 的环境下运行。
用法（在 backend/ 下）：
    DEEPSEEK_API_KEY=sk-... python scripts/smoke_deepseek_stream.py

只量「从发请求到第一片正文」与「全部收完」两段时间：前者是学习者真正等待的
时长，后者用来对照首片到底省下了多少。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers import LLMProvider, LLMProviderError, LLMRequest  # noqa: E402
from app.providers.deepseek import DeepSeekProvider  # noqa: E402

# 验收口径：有 key 的真实环境里，首片应在 2 秒内到达。
FIRST_CHUNK_BUDGET = 2.0


def main() -> int:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        print("未设置 DEEPSEEK_API_KEY；本仓库无真实 key，冒烟需人工提供。")
        return 2

    provider: LLMProvider = DeepSeekProvider(api_key)
    request = LLMRequest(
        system="你是小学数学老师，用小学生能听懂的话引导，不直接给答案。",
        user="角色: Tutor\n题目: 2 + 5 = ?\n学习者这次的话: 我不知道怎么算",
    )

    started = time.perf_counter()
    first_at: float | None = None
    pieces: list[str] = []
    try:
        for chunk in provider.stream(request):
            if first_at is None:
                first_at = time.perf_counter()
            pieces.append(chunk)
    except LLMProviderError as exc:
        print(f"DeepSeek 流式冒烟失败：{exc}")
        return 1
    finished = time.perf_counter()

    if first_at is None:
        print("DeepSeek 流式冒烟失败：一片正文都没收到")
        return 1

    first = first_at - started
    total = finished - started
    print(f"首片 {first:.2f}s / 收完 {total:.2f}s / 共 {len(pieces)} 片")
    print(f"回复：{''.join(pieces)}")
    if first > FIRST_CHUNK_BUDGET:
        print(f"首片超过 {FIRST_CHUNK_BUDGET:.0f}s 预算，需排查网络或上游")
        return 1
    print("首片在预算内。请人工确认：内容是否在引导而不是直接给答案。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
