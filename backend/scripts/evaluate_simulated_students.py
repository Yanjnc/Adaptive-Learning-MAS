"""离线模拟学生评估 CLI（不进入生产运行时）。

用法（在 backend/ 下）：
    python scripts/evaluate_simulated_students.py \
        --students 3 --level 0.8 --error-pattern random --rounds 30 --seed 42 \
        --output-dir simulated-eval-report

默认使用离线 fake provider，不访问真实 DeepSeek API；需要真实模型时显式传
``--provider deepseek`` 并设置 ``DEEPSEEK_API_KEY``。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.evaluation_cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
