"""离线模拟学生评估 CLI（不进入生产运行时）。

用法（在 backend/ 下）：
    python scripts/evaluate_simulated_students.py \
        --students 3 --level 0.8 --error-pattern random --rounds 30 --seed 42 \
        --output-dir simulated-eval-report

默认使用离线 fake provider，不访问真实 DeepSeek API；需要真实模型时显式传
``--provider deepseek`` 并设置 ``DEEPSEEK_API_KEY``。

掌握度算法对比（同一配置并行运行 elo 与 sliding_window）：
    python scripts/evaluate_simulated_students.py \
        --students 3 --level 0.8 --error-pattern random --rounds 30 --seed 42 \
        --algorithm compare --output-dir simulated-eval-report

对比报告写入 ``simulated_eval_comparison.json`` 与 ``simulated_eval_comparison.md``；
``--algorithm elo`` / ``--algorithm sliding_window`` 可单独运行一种算法。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.evaluation_cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
