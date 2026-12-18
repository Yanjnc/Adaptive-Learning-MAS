"""模拟学生评估 CLI：默认离线 provider，也可显式切换 DeepSeek。"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path

from app.providers import LLMProvider
from app.providers.deepseek import DeepSeekProvider
from app.providers.offline import OfflineProvider
from app.providers.retry import RetryingProvider
from app.simulated_evaluation import EvaluationConfig, render_markdown, run_batch_evaluation
from app.simulated_student import ErrorPattern

JSON_FILENAME = "simulated_eval_report.json"
MARKDOWN_FILENAME = "simulated_eval_report.md"


def main(argv: Sequence[str] | None = None) -> int:
    """解析参数、运行批量评估并把 JSON 与 Markdown 报告写到输出目录。"""
    parser = _build_parser()
    args = parser.parse_args(argv)
    students: int = args.students
    level: float = args.level
    error_pattern = ErrorPattern(args.error_pattern)
    rounds: int = args.rounds
    seed: int = args.seed
    provider_kind: str = args.provider
    student_provider_kind: str = args.student_provider or args.provider
    output_dir = Path(args.output_dir)

    try:
        question_provider = _build_provider(provider_kind)
        student_provider = (
            question_provider
            if student_provider_kind == provider_kind
            else _build_provider(student_provider_kind)
        )
    except ValueError as exc:
        print(f"无法构造 provider：{exc}")
        return 2

    config = EvaluationConfig(
        students=students,
        level=level,
        error_pattern=error_pattern,
        rounds=rounds,
        seed=seed,
    )
    report = run_batch_evaluation(
        config,
        question_provider=question_provider,
        student_provider=student_provider,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / JSON_FILENAME
    markdown_path = output_dir / MARKDOWN_FILENAME
    json_path.write_text(
        json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    print(
        "模拟学生评估完成："
        f"学生 {report.metrics.total_students} 名，"
        f"答题 {report.metrics.total_answers} 次，"
        f"正确率 {report.metrics.accuracy:.4f}，"
        f"完成率 {report.metrics.mastery.completion_rate:.4f}"
    )
    print(f"JSON 报告：{json_path}")
    print(f"Markdown 报告：{markdown_path}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="离线模拟学生评估：批量驱动学习循环并输出 JSON/Markdown 报告",
    )
    parser.add_argument("--students", type=int, default=3, help="模拟学生数量（默认 3）")
    parser.add_argument("--level", type=float, default=0.8, help="模拟学生水平 0–1（默认 0.8）")
    parser.add_argument(
        "--error-pattern",
        choices=[pattern.value for pattern in ErrorPattern],
        default=ErrorPattern.RANDOM.value,
        help="错误模式（默认 random）",
    )
    parser.add_argument("--rounds", type=int, default=30, help="每个学生作答轮次（默认 30）")
    parser.add_argument("--seed", type=int, default=42, help="随机种子（默认 42）")
    parser.add_argument(
        "--provider",
        choices=["fake", "deepseek"],
        default="fake",
        help="出题与模拟学生 provider（默认 fake 离线）",
    )
    parser.add_argument(
        "--student-provider",
        choices=["fake", "deepseek"],
        default=None,
        help="模拟学生 provider；缺省与 --provider 相同",
    )
    parser.add_argument(
        "--output-dir",
        default="simulated-eval-report",
        help="报告输出目录（默认 simulated-eval-report）",
    )
    return parser


def _build_provider(kind: str) -> LLMProvider:
    if kind == "fake":
        return OfflineProvider()
    if kind == "deepseek":
        api_key = os.environ.get("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("未设置 DEEPSEEK_API_KEY")
        return RetryingProvider(DeepSeekProvider(api_key=api_key))
    raise ValueError(f"未知 provider: {kind}")


if __name__ == "__main__":
    raise SystemExit(main())
