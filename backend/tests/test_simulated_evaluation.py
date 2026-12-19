"""批量模拟学生评估：真实学习循环、报告结构、指标复算与可复现性。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

import pytest

from app.config import MasteryAlgorithm, load_config
from app.content import load_knowledge_graph
from app.evaluation_cli import main
from app.models import AnswerRecord, Difficulty, KnowledgePoint
from app.providers import LLMProvider, LLMRequest
from app.providers.offline import OfflineProvider
from app.simulated_evaluation import (
    ComparisonReport,
    EvaluationConfig,
    EvaluationReport,
    render_comparison_markdown,
    render_markdown,
    run_batch_evaluation,
    run_comparison_evaluation,
    summarize_student,
)
from app.simulated_student import ErrorPattern, SimulatedStudentConfig

ADAPTIVE_PATH = [
    "add-within-10",
    "subtract-within-10",
    "make-ten",
    "add-within-20-no-carry",
    "subtract-within-20-no-borrow",
    "add-within-20-carry",
    "subtract-within-20-borrow",
    "add-subtract-relation",
    "solve-unknown-addend",
    "mixed-within-20",
    "round-ten-add-subtract",
    "two-digit-plus-one-no-carry",
    "two-digit-minus-one-no-borrow",
    "two-digit-plus-one-carry",
    "two-digit-add-two-digit-no-carry",
    "two-digit-minus-one-borrow",
    "two-digit-sub-two-digit-no-borrow",
    "two-digit-add-two-digit-carry",
    "two-digit-sub-two-digit-borrow",
    "add-subtract-within-100",
    "solve-unknown-within-100",
    "multiplication-basic",
    "multiplication-7-9",
    "solve-unknown-factor",
    "division-basic",
    "solve-unknown-dividend",
    "solve-unknown-divisor",
    "mixed-multiply-divide",
]


class RecordingProvider(LLMProvider):
    """记录经 provider 缝隙发出的请求，内部委托给离线 provider。"""

    def __init__(self, inner: LLMProvider) -> None:
        self._inner = inner
        self.agents: list[str] = []

    @property
    def provider_name(self) -> str:
        return self._inner.provider_name

    def complete(self, request: LLMRequest) -> str:
        self.agents.append(request.agent)
        return self._inner.complete(request)


def _record(
    point_id: str,
    difficulty: Difficulty,
    correct: bool,
    index: int,
) -> AnswerRecord:
    return AnswerRecord(
        learner_id="learner-x",
        question_id=f"gen:{point_id}:{difficulty.value}:{index}",
        question_stem="4 + 3 = ?",
        knowledge_point=KnowledgePoint(id=point_id, name=point_id),
        difficulty=difficulty,
        answer="7" if correct else "8",
        correct=correct,
        answered_at="2026-12-18T00:00:00+00:00",
    )


def test_batch_evaluation_drives_real_learning_loop_and_builds_report(tmp_path: Path) -> None:
    """批量运行真实走诊断→规划→练习→判分，产出含配置与汇总指标的完整报告。"""
    provider = RecordingProvider(OfflineProvider())
    rounds = len(ADAPTIVE_PATH) * 3
    config = EvaluationConfig(
        students=2,
        level=1.0,
        error_pattern=ErrorPattern.NONE,
        rounds=rounds,
        seed=42,
    )

    report = run_batch_evaluation(
        config,
        question_provider=provider,
        database_path=tmp_path / "eval.sqlite3",
    )

    assert isinstance(report, EvaluationReport)
    assert report.config.evaluation == config
    assert report.config.question_provider == "offline"
    assert report.config.student_provider == "offline"
    app_config = load_config()
    assert app_config.mastery_algorithm is MasteryAlgorithm.ELO
    assert report.config.app_config == app_config
    assert "question_gen" in provider.agents
    assert "simulated_student" in provider.agents
    assert provider.agents.count("simulated_student") == config.students * config.rounds

    assert len(report.students) == 2
    for student in report.students:
        assert len(student.records) == rounds
        assert student.metrics.total_answers == rounds
        assert student.metrics.accuracy == 1.0
        assert student.metrics.completed is True
        assert student.metrics.mastered_points == student.metrics.total_points == len(ADAPTIVE_PATH)
        assert student.metrics.rounds_to_completion == rounds
        assert student.metrics.path == ADAPTIVE_PATH
        assert student.metrics.prerequisite_violations == 0
        assert all(
            value >= app_config.mastery_threshold
            for value in student.metrics.final_mastery.values()
        )
        assert app_config.mastery_threshold <= student.metrics.final_mean_mastery < 1.0
        assert student.metrics.mastery_gain == pytest.approx(
            student.metrics.final_mean_mastery - app_config.neutral_prior_mastery
        )
        assert student.metrics.mastery_curve[-1].mean_mastery == pytest.approx(
            student.metrics.final_mean_mastery
        )
        assert student.records[0].knowledge_point == "add-within-10"
        assert student.records[-1].knowledge_point == ADAPTIVE_PATH[-1]

    assert report.metrics.total_students == 2
    assert report.metrics.total_answers == rounds * 2
    assert report.metrics.accuracy == 1.0
    assert report.metrics.mastery.completion_rate == 1.0
    assert app_config.mastery_threshold <= report.metrics.mastery.mean_final_mastery < 1.0
    assert report.metrics.mastery.mean_rounds_to_completion == float(rounds)
    assert report.metrics.path_planning.prerequisite_violation_rate == 0.0
    assert report.metrics.path_planning.mean_points_visited == float(len(ADAPTIVE_PATH))

    markdown = render_markdown(report)
    assert "# 模拟学生评估报告" in markdown
    assert "## 运行配置" in markdown
    assert "## 汇总指标" in markdown
    assert "add-within-10" in markdown
    assert "mixed-within-20" in markdown
    assert "| 掌握度算法 | elo |" in markdown
    assert f"| ELO 步长 K | {app_config.elo_k_factor} |" in markdown
    assert f"| ELO 尺度 | {app_config.elo_rating_scale} |" in markdown
    assert f"| ELO 初始评分 | {app_config.elo_initial_rating} |" in markdown
    assert f"| ELO 参考评分 | {app_config.elo_reference_rating} |" in markdown
    assert (
        "| ELO 难度评分（低/中/高） | "
        f"{app_config.elo_difficulty_low} / {app_config.elo_difficulty_medium} / "
        f"{app_config.elo_difficulty_high} |"
    ) in markdown
    assert f"| 遗忘曲线半衰期（天） | {app_config.elo_half_life_days} |" in markdown
    assert "掌握度滑动窗口" not in markdown


def test_error_pattern_changes_learning_outcomes(tmp_path: Path) -> None:
    """错误模式配置生效：总答错停在入口点，全对沿先修路径推进。"""
    failing = run_batch_evaluation(
        EvaluationConfig(
            students=1,
            level=1.0,
            error_pattern=ErrorPattern.ALWAYS_WRONG,
            rounds=6,
            seed=7,
        ),
        question_provider=OfflineProvider(),
        database_path=tmp_path / "failing.sqlite3",
    )
    passing = run_batch_evaluation(
        EvaluationConfig(
            students=1,
            level=1.0,
            error_pattern=ErrorPattern.NONE,
            rounds=6,
            seed=7,
        ),
        question_provider=OfflineProvider(),
        database_path=tmp_path / "passing.sqlite3",
    )

    fail_metrics = failing.students[0].metrics
    assert fail_metrics.accuracy == 0.0
    assert fail_metrics.mastered_points == 0
    assert fail_metrics.completed is False
    assert fail_metrics.rounds_to_completion is None
    assert fail_metrics.path == ["add-within-10"]
    assert fail_metrics.difficulty_distribution["low"] > 0

    pass_metrics = passing.students[0].metrics
    assert pass_metrics.accuracy == 1.0
    assert pass_metrics.mastered_points == 2
    assert pass_metrics.completed is False
    assert pass_metrics.path == ["add-within-10", "subtract-within-10"]


def test_report_metrics_are_recomputable_from_records(tmp_path: Path) -> None:
    """报告里的正确率、难度分布、难度贴合度与掌握度曲线可由记录独立复算。"""
    report = run_batch_evaluation(
        EvaluationConfig(
            students=2,
            level=0.5,
            error_pattern=ErrorPattern.RANDOM,
            rounds=12,
            seed=123,
        ),
        question_provider=OfflineProvider(),
        database_path=tmp_path / "recompute.sqlite3",
    )

    for student in report.students:
        records = student.records
        metrics = student.metrics
        total = len(records)
        assert metrics.total_answers == total
        assert metrics.accuracy == pytest.approx(sum(r.correct for r in records) / total)

        distribution = {"low": 0, "medium": 0, "high": 0}
        for record in records:
            distribution[record.difficulty.value] += 1
        assert metrics.difficulty_distribution == distribution

        scores = {"low": 0.0, "medium": 0.5, "high": 1.0}
        expected_fit = 1.0 - sum(
            abs(scores[record.difficulty.value] - student.config.level) for record in records
        ) / len(records)
        assert metrics.difficulty_fit == pytest.approx(expected_fit)

        assert metrics.mastery_curve[0].round == 0
        assert metrics.mastery_curve[0].mean_mastery == pytest.approx(0.5)
        assert len(metrics.mastery_curve) == total + 1
        assert metrics.mastery_curve[-1].mean_mastery == pytest.approx(metrics.final_mean_mastery)
        assert metrics.mastery_gain == pytest.approx(
            metrics.final_mean_mastery - metrics.mastery_curve[0].mean_mastery
        )
        assert metrics.total_points == len(ADAPTIVE_PATH)
        assert metrics.mastered_rate == pytest.approx(metrics.mastered_points / len(ADAPTIVE_PATH))

    dumped = report.model_dump(mode="json")
    assert dumped["config"]["evaluation"]["seed"] == 123
    assert len(dumped["students"]) == 2


def test_report_is_reproducible_with_fixed_seed(tmp_path: Path) -> None:
    """固定种子与确定性离线 provider 下，两次运行的 JSON 与 Markdown 完全一致。"""
    config = EvaluationConfig(
        students=2,
        level=0.5,
        error_pattern=ErrorPattern.RANDOM,
        rounds=15,
        seed=2026,
    )

    first = run_batch_evaluation(
        config,
        question_provider=OfflineProvider(),
        database_path=tmp_path / "first.sqlite3",
    )
    second = run_batch_evaluation(
        config,
        question_provider=OfflineProvider(),
        database_path=tmp_path / "second.sqlite3",
    )

    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert render_markdown(first) == render_markdown(second)


def test_rerunning_on_same_database_path_does_not_accumulate_records(tmp_path: Path) -> None:
    """显式传入同一 database_path 连跑两次：报告一致且该批 learner 的记录不累积。"""
    config = EvaluationConfig(
        students=2,
        level=0.5,
        error_pattern=ErrorPattern.RANDOM,
        rounds=12,
        seed=99,
    )
    database = tmp_path / "same.sqlite3"

    first = run_batch_evaluation(
        config,
        question_provider=OfflineProvider(),
        database_path=database,
    )
    second = run_batch_evaluation(
        config,
        question_provider=OfflineProvider(),
        database_path=database,
    )

    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert render_markdown(first) == render_markdown(second)
    with closing(sqlite3.connect(database)) as connection:
        for student in second.students:
            count = connection.execute(
                "SELECT COUNT(*) FROM answer_records WHERE learner_id = ?",
                (student.learner_id,),
            ).fetchone()[0]
            assert count == config.rounds
        total = connection.execute("SELECT COUNT(*) FROM answer_records").fetchone()[0]
        assert total == config.students * config.rounds


def test_markdown_shows_sliding_window_config_when_selected(tmp_path: Path) -> None:
    """Markdown 运行配置按所选算法展示：滑动窗口模式写窗口大小，不写 ELO 参数。"""
    report = run_batch_evaluation(
        EvaluationConfig(
            students=1,
            level=1.0,
            error_pattern=ErrorPattern.NONE,
            rounds=3,
            seed=7,
        ),
        question_provider=OfflineProvider(),
        database_path=tmp_path / "sliding.sqlite3",
    )
    sliding_config = load_config().model_copy(
        update={"mastery_algorithm": MasteryAlgorithm.SLIDING_WINDOW}
    )
    sliding_report = report.model_copy(
        update={"config": report.config.model_copy(update={"app_config": sliding_config})}
    )

    markdown = render_markdown(sliding_report)

    assert "| 掌握度算法 | sliding_window |" in markdown
    assert f"| 掌握度滑动窗口 | {sliding_config.mastery_window_size} |" in markdown
    assert "ELO 步长 K" not in markdown
    assert "遗忘曲线半衰期" not in markdown


def test_summarize_student_ignores_raw_timestamps() -> None:
    """掌握度指标只取决于轮次顺序，与记录原始时间戳或系统墙钟无关。"""
    graph = load_knowledge_graph()
    config = load_config()
    student_config = SimulatedStudentConfig(level=1.0, error_pattern=ErrorPattern.NONE, seed=1)
    first_records = [_record("add-within-10", Difficulty.MEDIUM, True, index) for index in range(3)]
    second_records = [
        record.model_copy(update={"answered_at": "2035-06-01T12:00:00+00:00"})
        for record in first_records
    ]

    first = summarize_student(graph, config, student_config, first_records)
    second = summarize_student(graph, config, student_config, second_records)

    assert first == second


def test_summarize_student_counts_prerequisite_violations() -> None:
    """路径规划指标：先修未达标就练后续知识点，计为前置违规。"""
    graph = load_knowledge_graph()
    config = load_config()
    student_config = SimulatedStudentConfig(level=1.0, error_pattern=ErrorPattern.NONE, seed=1)
    records: Sequence[AnswerRecord] = [
        _record("subtract-within-10", Difficulty.MEDIUM, True, 0),
    ]

    metrics = summarize_student(graph, config, student_config, records)

    assert metrics.prerequisite_violations == 1
    assert metrics.prerequisite_violation_rate == 1.0
    assert metrics.path == ["subtract-within-10"]


def test_cli_main_writes_json_and_markdown_offline(tmp_path: Path) -> None:
    """CLI 默认离线 provider 可配置参数并写出 JSON 与 Markdown 报告。"""
    exit_code = main(
        [
            "--students",
            "1",
            "--level",
            "1.0",
            "--error-pattern",
            "none",
            "--rounds",
            "6",
            "--seed",
            "7",
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert exit_code == 0
    json_path = tmp_path / "simulated_eval_report.json"
    markdown_path = tmp_path / "simulated_eval_report.md"
    assert json_path.exists()
    assert markdown_path.exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["config"]["evaluation"]["students"] == 1
    assert payload["config"]["evaluation"]["error_pattern"] == "none"
    assert payload["metrics"]["accuracy"] == 1.0
    assert "# 模拟学生评估报告" in markdown_path.read_text(encoding="utf-8")


def test_run_batch_evaluation_switches_mastery_algorithm(tmp_path: Path) -> None:
    """同一配置可按参数切换算法：报告配置与 Markdown 反映所选算法，运行后恢复默认配置。"""
    config = EvaluationConfig(
        students=1,
        level=1.0,
        error_pattern=ErrorPattern.NONE,
        rounds=len(ADAPTIVE_PATH) * 3,
        seed=42,
    )

    elo = run_batch_evaluation(
        config,
        question_provider=OfflineProvider(),
        database_path=tmp_path / "elo.sqlite3",
        algorithm=MasteryAlgorithm.ELO,
    )
    sliding = run_batch_evaluation(
        config,
        question_provider=OfflineProvider(),
        database_path=tmp_path / "sliding.sqlite3",
        algorithm=MasteryAlgorithm.SLIDING_WINDOW,
    )

    assert elo.config.app_config.mastery_algorithm is MasteryAlgorithm.ELO
    assert sliding.config.app_config.mastery_algorithm is MasteryAlgorithm.SLIDING_WINDOW
    assert load_config().mastery_algorithm is MasteryAlgorithm.ELO
    assert "| 掌握度算法 | sliding_window |" in render_markdown(sliding)
    assert (
        f"| 掌握度滑动窗口 | {sliding.config.app_config.mastery_window_size} |"
        in render_markdown(sliding)
    )
    assert "ELO 步长 K" not in render_markdown(sliding)
    assert sliding.metrics.mastery.mean_final_mastery == 1.0
    assert elo.metrics.mastery.mean_final_mastery < 1.0


def test_comparison_report_runs_both_algorithms_on_same_students(tmp_path: Path) -> None:
    """对比报告在同一批模拟学生上并行运行两种算法，并给出配置与指标差值。"""
    config = EvaluationConfig(
        students=2,
        level=0.5,
        error_pattern=ErrorPattern.RANDOM,
        rounds=12,
        seed=123,
    )

    report = run_comparison_evaluation(
        config,
        question_provider_factory=OfflineProvider,
        database_path=tmp_path / "comparison.sqlite3",
    )

    assert isinstance(report, ComparisonReport)
    assert report.evaluation == config
    assert report.question_provider == "offline"
    assert report.student_provider == "offline"
    assert set(report.reports) == {"elo", "sliding_window"}
    assert set(report.configs) == {"elo", "sliding_window"}
    elo_config = report.configs["elo"]
    sliding_config = report.configs["sliding_window"]
    assert elo_config.mastery_algorithm is MasteryAlgorithm.ELO
    assert sliding_config.mastery_algorithm is MasteryAlgorithm.SLIDING_WINDOW
    assert elo_config.elo_k_factor == load_config().elo_k_factor
    assert elo_config.elo_half_life_days == load_config().elo_half_life_days
    assert sliding_config.mastery_window_size == load_config().mastery_window_size

    elo_students = report.reports["elo"].students
    sliding_students = report.reports["sliding_window"].students
    assert [student.student_index for student in elo_students] == [0, 1]
    assert [student.learner_id for student in elo_students] == [
        student.learner_id for student in sliding_students
    ]
    assert [student.config for student in elo_students] == [
        student.config for student in sliding_students
    ]
    assert report.reports["elo"].config.app_config.mastery_algorithm is MasteryAlgorithm.ELO
    assert (
        report.reports["sliding_window"].config.app_config.mastery_algorithm
        is MasteryAlgorithm.SLIDING_WINDOW
    )

    metrics = {metric.metric: metric for metric in report.metrics}
    assert set(metrics) == {
        "total_answers",
        "accuracy",
        "mean_final_mastery",
        "mean_mastered_rate",
        "completion_rate",
        "mean_rounds_to_completion",
        "mean_mastery_gain",
        "mean_points_visited",
        "prerequisite_violation_rate",
        "mean_fit_score",
    }
    elo_metrics = report.reports["elo"].metrics
    sliding_metrics = report.reports["sliding_window"].metrics
    assert metrics["accuracy"].elo == pytest.approx(elo_metrics.accuracy)
    assert metrics["accuracy"].sliding_window == pytest.approx(sliding_metrics.accuracy)
    assert metrics["mean_final_mastery"].elo == pytest.approx(
        elo_metrics.mastery.mean_final_mastery
    )
    assert metrics["mean_final_mastery"].sliding_window == pytest.approx(
        sliding_metrics.mastery.mean_final_mastery
    )
    assert metrics["mean_fit_score"].elo == pytest.approx(elo_metrics.difficulty_fit.mean_fit_score)
    for metric in report.metrics:
        if metric.elo is not None and metric.sliding_window is not None:
            assert metric.delta == pytest.approx(metric.elo - metric.sliding_window)

    markdown = render_comparison_markdown(report)
    assert "# 掌握度算法对比报告" in markdown
    assert "## 运行配置" in markdown
    assert "## 算法参数" in markdown
    assert "## 汇总指标对比" in markdown
    assert "## 各模拟学生对比" in markdown
    assert "差值（elo - sliding_window）" in markdown
    assert f"| ELO 步长 K | {elo_config.elo_k_factor} | — |" in markdown
    assert f"| 掌握度滑动窗口 | — | {sliding_config.mastery_window_size} |" in markdown
    assert "## 指标口径" in markdown


def test_comparison_report_is_reproducible_with_fixed_seed(tmp_path: Path) -> None:
    """固定种子与离线 provider 下，两次对比运行的 JSON 与 Markdown 完全一致。"""
    config = EvaluationConfig(
        students=2,
        level=0.5,
        error_pattern=ErrorPattern.RANDOM,
        rounds=10,
        seed=2026,
    )

    first = run_comparison_evaluation(
        config,
        question_provider_factory=OfflineProvider,
        database_path=tmp_path / "first.sqlite3",
    )
    second = run_comparison_evaluation(
        config,
        question_provider_factory=OfflineProvider,
        database_path=tmp_path / "second.sqlite3",
    )

    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert render_comparison_markdown(first) == render_comparison_markdown(second)


@pytest.mark.parametrize("provider_kind", ["fake", "offline"])
def test_cli_accepts_fake_and_offline_provider_aliases(tmp_path: Path, provider_kind: str) -> None:
    """--provider fake 保持兼容，--provider offline 是同一离线 provider 的显式别名。"""
    exit_code = main(
        [
            "--students",
            "1",
            "--level",
            "1.0",
            "--error-pattern",
            "none",
            "--rounds",
            "3",
            "--seed",
            "7",
            "--provider",
            provider_kind,
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert exit_code == 0
    payload = json.loads((tmp_path / "simulated_eval_report.json").read_text(encoding="utf-8"))
    assert payload["config"]["question_provider"] == "offline"
    assert payload["config"]["student_provider"] == "offline"


def test_cli_compare_reports_missing_deepseek_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """compare 模式延迟到工厂里构造 provider：缺 key 同样回退出码 2 而不是抛异常。"""
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    exit_code = main(
        [
            "--students",
            "1",
            "--rounds",
            "3",
            "--algorithm",
            "compare",
            "--provider",
            "deepseek",
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert exit_code == 2
    assert not (tmp_path / "simulated_eval_comparison.json").exists()


def test_cli_compare_runs_both_algorithms_offline(tmp_path: Path) -> None:
    """CLI 的 compare 模式默认离线并行运行两种算法并写出对比报告。"""
    exit_code = main(
        [
            "--students",
            "1",
            "--level",
            "1.0",
            "--error-pattern",
            "none",
            "--rounds",
            "30",
            "--seed",
            "7",
            "--algorithm",
            "compare",
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert exit_code == 0
    json_path = tmp_path / "simulated_eval_comparison.json"
    markdown_path = tmp_path / "simulated_eval_comparison.md"
    assert json_path.exists()
    assert markdown_path.exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["evaluation"]["seed"] == 7
    assert set(payload["reports"]) == {"elo", "sliding_window"}
    assert payload["configs"]["elo"]["mastery_algorithm"] == "elo"
    assert payload["configs"]["sliding_window"]["mastery_algorithm"] == "sliding_window"
    metric_names = {metric["metric"] for metric in payload["metrics"]}
    assert {
        "accuracy",
        "mean_final_mastery",
        "completion_rate",
        "mean_fit_score",
    } <= metric_names
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "# 掌握度算法对比报告" in markdown
    assert "## 汇总指标对比" in markdown
    assert "## 各模拟学生对比" in markdown


def test_cli_can_run_single_algorithm_override(tmp_path: Path) -> None:
    """CLI 可显式指定单个算法，报告与 Markdown 反映该算法配置。"""
    exit_code = main(
        [
            "--students",
            "1",
            "--level",
            "1.0",
            "--error-pattern",
            "none",
            "--rounds",
            "30",
            "--seed",
            "7",
            "--algorithm",
            "sliding_window",
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert exit_code == 0
    payload = json.loads((tmp_path / "simulated_eval_report.json").read_text(encoding="utf-8"))
    assert payload["config"]["app_config"]["mastery_algorithm"] == "sliding_window"
    markdown = (tmp_path / "simulated_eval_report.md").read_text(encoding="utf-8")
    assert "| 掌握度算法 | sliding_window |" in markdown
    assert "ELO 步长 K" not in markdown
