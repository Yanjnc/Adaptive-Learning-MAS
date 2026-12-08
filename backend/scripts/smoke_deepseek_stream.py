"""人工冒烟：用真实 DeepSeek 量流式首片延迟（#4 验收「首字节 < 2s」）。

仓库默认没有真实 API key，不要在没有授权 key 的环境下运行。两种口径：

1. **端点口径**（推荐，等于学习者实际等待的时长）：先起好后端，再
   ``ADAPTIVE_MATH_BASE_URL=http://127.0.0.1:8000 python scripts/smoke_deepseek_stream.py``
   —— 直接打 ``POST /api/tutor/stream``，量「发出请求 → 收到第一条 delta」，
   含题目定位、可能的出题与学习者消息落库。
2. **provider 口径**（只量上游）：
   ``DEEPSEEK_API_KEY=sk-... python scripts/smoke_deepseek_stream.py``
   —— 绕开本项目编排与 HTTP，用来区分「上游慢」还是「我们慢」。

首片预算是 2 秒；超了就返回非零，方便当验收门用。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers import LLMProvider, LLMProviderError, LLMRequest  # noqa: E402
from app.providers.deepseek import DeepSeekProvider  # noqa: E402

# 验收口径：有 key 的真实环境里，首片应在 2 秒内到达。
FIRST_CHUNK_BUDGET = 2.0
PROMPT = LLMRequest(
    system="你是小学数学老师，用小学生能听懂的话引导，不直接给答案。",
    user="角色: Tutor\n题目: 2 + 5 = ?\n学习者这次的话: 我不知道怎么算",
)


def main() -> int:
    base_url = os.environ.get("ADAPTIVE_MATH_BASE_URL")
    if base_url:
        return measure_endpoint(base_url)
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        print("未设置 DEEPSEEK_API_KEY 或 ADAPTIVE_MATH_BASE_URL；本仓库无真实 key，需人工提供。")
        return 2
    return measure_provider(api_key)


def measure_provider(api_key: str) -> int:
    """只量 provider：从发请求到第一片正文。"""
    provider: LLMProvider = DeepSeekProvider(api_key)
    started = time.perf_counter()
    first_at: float | None = None
    pieces: list[str] = []
    try:
        for chunk in provider.stream(PROMPT):
            if first_at is None:
                first_at = time.perf_counter()
            pieces.append(chunk)
    except LLMProviderError as exc:
        print(f"DeepSeek 流式冒烟失败：{exc}")
        return 1
    return _report("provider", started, first_at, time.perf_counter(), pieces)


def measure_endpoint(base_url: str) -> int:
    """量端点：含题目定位、出题与落库，等于学习者点下发送后真正等的时长。"""
    headers = {"X-Learner-Id": "smoke-stream", "Content-Type": "application/json"}
    body = {"message": "我不知道怎么算"}
    started = time.perf_counter()
    first_at: float | None = None
    pieces: list[str] = []
    try:
        with httpx2.Client(base_url=base_url, timeout=60.0) as client:
            with client.stream("POST", "/api/tutor/stream", json=body, headers=headers) as response:
                response.raise_for_status()
                for event in httpx2.EventSource(response):
                    if event.event == "delta" and first_at is None:
                        first_at = time.perf_counter()
                    if event.event == "delta":
                        pieces.append(str(json.loads(event.data)["text"]))
                    elif event.event == "done":
                        break
    except httpx2.HTTPError as exc:
        print(f"端点冒烟失败：{exc}")
        return 1
    return _report("端点", started, first_at, time.perf_counter(), pieces)


def _report(
    where: str, started: float, first_at: float | None, finished: float, pieces: list[str]
) -> int:
    if first_at is None:
        print(f"{where} 冒烟失败：一片正文都没收到")
        return 1
    first = first_at - started
    total = finished - started
    print(f"[{where}] 首片 {first:.2f}s / 收完 {total:.2f}s / 共 {len(pieces)} 片")
    print(f"回复：{''.join(pieces)}")
    if first > FIRST_CHUNK_BUDGET:
        print(f"首片超过 {FIRST_CHUNK_BUDGET:.0f}s 预算，需排查网络或上游")
        return 1
    print("首片在预算内。请人工确认：内容是否在引导而不是直接给答案。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
