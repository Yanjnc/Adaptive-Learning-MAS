"""离线模拟学生评估：批量驱动真实学习循环并汇总 JSON/Markdown 量化报告。

评估不进入生产运行时：脚本自行构造协调者，用可注入的 provider 扮演出题与
模拟学生，学习者答题记录落在独立 SQLite（默认临时库）里。报告里的每个汇总
指标都可由随报告保存的逐轮记录与运行配置复算，固定种子下输出可复现。
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import AppConfig, MasteryAlgorithm, load_config
from app.content import load_knowledge_graph
from app.coordinator import Coordinator
from app.db import ensure_schema
from app.graph import KnowledgeGraph
from app.mastery import MasteryProfile, analyse
from app.models import AnswerRecord, Difficulty
from app.providers import LLMProvider
from app.records import records_for_learner
from app.simulated_student import ErrorPattern, SimulatedStudent, SimulatedStudentConfig

SCHEMA_VERSION = 1
EVALUATION_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
"""离线评估的固定起点：答题记录时间戳按轮次从此刻起算，不读系统时钟。"""

EVALUATION_ROUND_INTERVAL = timedelta(minutes=1)
"""相邻两轮之间的固定间隔：遗忘曲线衰减因此只取决于轮次，固定种子下可复现。"""

_DIFFICULTY_SCORE: dict[Difficulty, float] = {
    Difficulty.LOW: 0.0,
    Difficulty.MEDIUM: 0.5,
    Difficulty.HIGH: 1.0,
}


class EvaluationConfig(BaseModel):
    """批量评估配置：学生数量、水平、错误模式、运行轮次与随机种子。"""

    students: int = Field(default=3, ge=1, description="模拟学生数量")
    level: float = Field(default=0.8, ge=0, le=1, description="模拟学生水平（0–1）")
    error_pattern: ErrorPattern = ErrorPattern.RANDOM
    rounds: int = Field(default=30, ge=1, description="每个模拟学生的作答轮次")
    seed: int = 42


class RoundRecord(BaseModel):
    """一轮练习记录：题目、作答与判分结果（不含时间戳，保证报告可复现）。"""

    round: int
    question_id: str
    knowledge_point: str
    difficulty: Difficulty
    stem: str
    answer: str
    correct: bool


class MasteryPoint(BaseModel):
    """掌握度收敛曲线上的一个点：第几轮结束后的全图平均掌握度与达标点数。"""

    round: int
    mean_mastery: float
    mastered_points: int


class StudentMetrics(BaseModel):
    """单个模拟学生的量化指标。"""

    total_answers: int
    accuracy: float
    final_mastery: dict[str, float]
    final_mean_mastery: float
    mastered_points: int
    total_points: int
    mastered_rate: float
    completed: bool
    rounds_to_completion: int | None
    mastery_gain: float
    mastery_curve: list[MasteryPoint]
    path: list[str]
    prerequisite_violations: int
    prerequisite_violation_rate: float
    difficulty_distribution: dict[str, int]
    accuracy_by_difficulty: dict[str, float | None]
    difficulty_fit: float


class StudentReport(BaseModel):
    """单个模拟学生的配置、逐轮记录与指标。"""

    student_index: int
    learner_id: str
    config: SimulatedStudentConfig
    records: list[RoundRecord]
    metrics: StudentMetrics


class MasterySummary(BaseModel):
    mean_final_mastery: float
    mean_mastered_rate: float
    completion_rate: float
    mean_rounds_to_completion: float | None
    mean_mastery_gain: float


class PathSummary(BaseModel):
    mean_points_visited: float
    total_prerequisite_violations: int
    prerequisite_violation_rate: float


class DifficultySummary(BaseModel):
    mean_fit_score: float
    distribution: dict[str, int]
    accuracy_by_difficulty: dict[str, float | None]


class BatchMetrics(BaseModel):
    total_students: int
    total_answers: int
    accuracy: float
    mastery: MasterySummary
    path_planning: PathSummary
    difficulty_fit: DifficultySummary


class ReportConfig(BaseModel):
    evaluation: EvaluationConfig
    app_config: AppConfig
    question_provider: str
    student_provider: str


class EvaluationReport(BaseModel):
    """离线评估报告：运行配置 + 逐学生明细 + 汇总指标。"""

    schema_version: int = SCHEMA_VERSION
    config: ReportConfig
    students: list[StudentReport]
    metrics: BatchMetrics


class MetricComparison(BaseModel):
    """两种算法在同一项汇总指标上的对比；``delta = elo - sliding_window``。"""

    metric: str
    label: str
    elo: float | None
    sliding_window: float | None
    delta: float | None


class ComparisonReport(BaseModel):
    """掌握度算法对比报告：同一配置下两种算法的完整报告与指标差值。"""

    schema_version: int = SCHEMA_VERSION
    evaluation: EvaluationConfig
    question_provider: str
    student_provider: str
    configs: dict[str, AppConfig]
    reports: dict[str, EvaluationReport]
    metrics: list[MetricComparison]


COMPARISON_ALGORITHMS: tuple[MasteryAlgorithm, ...] = (
    MasteryAlgorithm.ELO,
    MasteryAlgorithm.SLIDING_WINDOW,
)
"""对比报告固定并行运行的两种算法（顺序即报告中的呈现顺序）。"""

_METRIC_COMPARISONS: tuple[tuple[str, str, Callable[[BatchMetrics], float | None]], ...] = (
    ("total_answers", "总答题数", lambda metrics: float(metrics.total_answers)),
    ("accuracy", "总体正确率", lambda metrics: metrics.accuracy),
    (
        "mean_final_mastery",
        "平均最终掌握度",
        lambda metrics: metrics.mastery.mean_final_mastery,
    ),
    (
        "mean_mastered_rate",
        "平均掌握率",
        lambda metrics: metrics.mastery.mean_mastered_rate,
    ),
    ("completion_rate", "完成率", lambda metrics: metrics.mastery.completion_rate),
    (
        "mean_rounds_to_completion",
        "平均完成轮次",
        lambda metrics: metrics.mastery.mean_rounds_to_completion,
    ),
    (
        "mean_mastery_gain",
        "平均掌握度增益",
        lambda metrics: metrics.mastery.mean_mastery_gain,
    ),
    (
        "mean_points_visited",
        "平均路径覆盖知识点数",
        lambda metrics: metrics.path_planning.mean_points_visited,
    ),
    (
        "prerequisite_violation_rate",
        "前置知识点违规率",
        lambda metrics: metrics.path_planning.prerequisite_violation_rate,
    ),
    ("mean_fit_score", "难度贴合度", lambda metrics: metrics.difficulty_fit.mean_fit_score),
)


class _EvaluationClock:
    """离线评估用的确定性时钟：从固定起点按固定间隔推进，不读系统墙钟。"""

    def __init__(self, start: datetime, interval: timedelta) -> None:
        self._current = start
        self._interval = interval

    def __call__(self) -> datetime:
        return self._current

    def advance(self) -> None:
        self._current += self._interval


def summarize_student(
    graph: KnowledgeGraph,
    app_config: AppConfig,
    student_config: SimulatedStudentConfig,
    records: Sequence[AnswerRecord],
) -> StudentMetrics:
    """由逐轮答题记录复算单个模拟学生的全部指标（纯函数）。

    - 掌握度收敛：对每个前缀重跑 ``analyse``，取全图掌握度均值与达标点数；
      记录时间戳按轮次归一到固定起点（不读原始作答时间与系统时钟），
      因此 ELO 遗忘衰减只取决于轮次，指标可由报告记录与配置复算；
    - 路径规划：首次练习知识点顺序，以及作答时先修尚未达标的次数；
    - 难度贴合度：难度分值低=0/中=0.5/高=1，``1 - 平均|分值 - 学生水平|``。
    """
    point_ids = [point.id for point in graph.knowledge_points]
    total_points = len(point_ids)
    normalized = [
        record.model_copy(
            update={
                "answered_at": (EVALUATION_EPOCH + index * EVALUATION_ROUND_INTERVAL).isoformat()
            }
        )
        for index, record in enumerate(records)
    ]
    profiles: list[MasteryProfile] = [analyse([], point_ids, app_config, now=EVALUATION_EPOCH)]
    for length in range(1, len(normalized) + 1):
        moment = EVALUATION_EPOCH + length * EVALUATION_ROUND_INTERVAL
        profiles.append(analyse(normalized[:length], point_ids, app_config, now=moment))

    records = normalized

    mastery_curve = [
        MasteryPoint(
            round=index,
            mean_mastery=_mean_mastery(profile, total_points),
            mastered_points=_mastered_count(profile, app_config.mastery_threshold),
        )
        for index, profile in enumerate(profiles)
    ]
    final_profile = profiles[-1]
    final_mastery = {point_id: final_profile.mastery[point_id] for point_id in point_ids}
    final_mean = mastery_curve[-1].mean_mastery
    initial_mean = mastery_curve[0].mean_mastery
    mastered_points = mastery_curve[-1].mastered_points
    completed = mastered_points == total_points

    rounds_to_completion: int | None = None
    if completed:
        rounds_to_completion = next(
            point.round for point in mastery_curve if point.mastered_points == total_points
        )

    path: list[str] = []
    seen: set[str] = set()
    for record in records:
        point_id = record.knowledge_point.id
        if point_id not in seen:
            seen.add(point_id)
            path.append(point_id)

    prerequisites = _prerequisites(graph)
    violations = 0
    for index, record in enumerate(records):
        before = profiles[index].mastery
        required = prerequisites.get(record.knowledge_point.id, set())
        if any(before.get(point_id, 0.0) < app_config.mastery_threshold for point_id in required):
            violations += 1

    total_answers = len(records)
    correct_count = sum(1 for record in records if record.correct)
    distribution = {difficulty.value: 0 for difficulty in Difficulty}
    attempts_by_difficulty = {difficulty: 0 for difficulty in Difficulty}
    correct_by_difficulty = {difficulty: 0 for difficulty in Difficulty}
    for record in records:
        distribution[record.difficulty.value] += 1
        attempts_by_difficulty[record.difficulty] += 1
        if record.correct:
            correct_by_difficulty[record.difficulty] += 1
    accuracy_by_difficulty: dict[str, float | None] = {
        difficulty.value: (
            correct_by_difficulty[difficulty] / attempts_by_difficulty[difficulty]
            if attempts_by_difficulty[difficulty] > 0
            else None
        )
        for difficulty in Difficulty
    }

    if total_answers == 0:
        difficulty_fit = 0.0
    else:
        mean_distance = (
            sum(
                abs(_DIFFICULTY_SCORE[record.difficulty] - student_config.level)
                for record in records
            )
            / total_answers
        )
        difficulty_fit = 1.0 - mean_distance

    return StudentMetrics(
        total_answers=total_answers,
        accuracy=correct_count / total_answers if total_answers else 0.0,
        final_mastery=final_mastery,
        final_mean_mastery=final_mean,
        mastered_points=mastered_points,
        total_points=total_points,
        mastered_rate=mastered_points / total_points if total_points else 0.0,
        completed=completed,
        rounds_to_completion=rounds_to_completion,
        mastery_gain=final_mean - initial_mean,
        mastery_curve=mastery_curve,
        path=path,
        prerequisite_violations=violations,
        prerequisite_violation_rate=violations / total_answers if total_answers else 0.0,
        difficulty_distribution=distribution,
        accuracy_by_difficulty=accuracy_by_difficulty,
        difficulty_fit=difficulty_fit,
    )


def run_batch_evaluation(
    config: EvaluationConfig,
    *,
    question_provider: LLMProvider,
    student_provider: LLMProvider | None = None,
    database_path: Path | None = None,
    graph: KnowledgeGraph | None = None,
    algorithm: MasteryAlgorithm | None = None,
) -> EvaluationReport:
    """批量运行真实学习循环（诊断→规划→练习→判分），返回可复现评估报告。

    ``algorithm`` 缺省沿用集中配置；指定时只在本次运行内覆盖掌握度算法，
    结束后恢复原配置。
    """
    resolved_student_provider = (
        student_provider if student_provider is not None else question_provider
    )
    with _algorithm_config(algorithm) as app_config, _database_env(database_path):
        loaded_graph = graph if graph is not None else load_knowledge_graph()
        ensure_schema()
        students: list[StudentReport] = []
        for index in range(config.students):
            learner_id = f"sim-eval-{config.seed}-{index}"
            student_config = SimulatedStudentConfig(
                level=config.level,
                error_pattern=config.error_pattern,
                seed=config.seed + index,
            )
            student = SimulatedStudent(resolved_student_provider, student_config)
            clock = _EvaluationClock(EVALUATION_EPOCH, EVALUATION_ROUND_INTERVAL)
            coordinator = Coordinator(loaded_graph, question_provider, clock=clock)
            for round_index in range(config.rounds):
                question = coordinator.current_question(learner_id)
                answer = student.answer(question, round_index)
                coordinator.submit_answer(learner_id, question.id, answer)
                clock.advance()
            records = records_for_learner(learner_id)
            metrics = summarize_student(loaded_graph, app_config, student_config, records)
            round_records = [
                RoundRecord(
                    round=position,
                    question_id=record.question_id,
                    knowledge_point=record.knowledge_point.id,
                    difficulty=record.difficulty,
                    stem=record.question_stem,
                    answer=record.answer,
                    correct=record.correct,
                )
                for position, record in enumerate(records, start=1)
            ]
            students.append(
                StudentReport(
                    student_index=index,
                    learner_id=learner_id,
                    config=student_config,
                    records=round_records,
                    metrics=metrics,
                )
            )

        report_config = ReportConfig(
            evaluation=config,
            app_config=app_config,
            question_provider=question_provider.provider_name,
            student_provider=resolved_student_provider.provider_name,
        )
        return EvaluationReport(
            config=report_config,
            students=students,
            metrics=_aggregate(students),
        )


def run_comparison_evaluation(
    config: EvaluationConfig,
    *,
    question_provider_factory: Callable[[], LLMProvider],
    student_provider_factory: Callable[[], LLMProvider] | None = None,
    database_path: Path | None = None,
    graph: KnowledgeGraph | None = None,
) -> ComparisonReport:
    """同一配置下分别用两种掌握度算法运行模拟学生评估，返回可复现对比报告。

    每次运行都从 factory 新建 provider 并使用独立 SQLite，避免上一次运行的出题位
    计数或答题记录影响下一次；模拟学生配置与随机种子保持一致。
    """
    reports: dict[str, EvaluationReport] = {}
    for algorithm in COMPARISON_ALGORITHMS:
        question_provider = question_provider_factory()
        student_provider = (
            student_provider_factory() if student_provider_factory is not None else None
        )
        reports[algorithm.value] = run_batch_evaluation(
            config,
            question_provider=question_provider,
            student_provider=student_provider,
            database_path=_algorithm_database_path(database_path, algorithm),
            graph=graph,
            algorithm=algorithm,
        )
    first = reports[COMPARISON_ALGORITHMS[0].value]
    return ComparisonReport(
        evaluation=config,
        question_provider=first.config.question_provider,
        student_provider=first.config.student_provider,
        configs={algorithm: report.config.app_config for algorithm, report in reports.items()},
        reports=reports,
        metrics=_compare_metrics(reports),
    )


def render_markdown(report: EvaluationReport) -> str:
    """把评估报告渲染成可直接引用的 Markdown（确定性输出）。"""
    evaluation = report.config.evaluation
    app_config = report.config.app_config
    metrics = report.metrics
    lines: list[str] = [
        "# 模拟学生评估报告",
        "",
        "## 运行配置",
        "",
        "| 配置项 | 值 |",
        "| --- | --- |",
        f"| 模拟学生数量 | {evaluation.students} |",
        f"| 水平 | {evaluation.level:.2f} |",
        f"| 错误模式 | {evaluation.error_pattern.value} |",
        f"| 运行轮次 | {evaluation.rounds} |",
        f"| 随机种子 | {evaluation.seed} |",
        f"| 出题 provider | {report.config.question_provider} |",
        f"| 模拟学生 provider | {report.config.student_provider} |",
        f"| 掌握度阈值 | {app_config.mastery_threshold} |",
        f"| 掌握度算法 | {app_config.mastery_algorithm.value} |",
    ]
    if app_config.mastery_algorithm is MasteryAlgorithm.ELO:
        lines.extend(
            [
                f"| ELO 步长 K | {app_config.elo_k_factor} |",
                f"| ELO 尺度 | {app_config.elo_rating_scale} |",
                f"| ELO 初始评分 | {app_config.elo_initial_rating} |",
                f"| ELO 参考评分 | {app_config.elo_reference_rating} |",
                "| ELO 难度评分（低/中/高） | "
                f"{app_config.elo_difficulty_low} / {app_config.elo_difficulty_medium} / "
                f"{app_config.elo_difficulty_high} |",
                f"| 遗忘曲线半衰期（天） | {app_config.elo_half_life_days} |",
            ]
        )
    else:
        lines.append(f"| 掌握度滑动窗口 | {app_config.mastery_window_size} |")
    lines.extend(
        [
            f"| 中性先验掌握度 | {app_config.neutral_prior_mastery} |",
            f"| 连对升档阈值 | {app_config.correct_streak_to_raise_difficulty} |",
            f"| 答错降档阈值 | {app_config.wrong_streak_to_lower_difficulty} |",
            "",
            "## 汇总指标",
        ]
    )
    lines.extend(
        [
            "",
            "| 指标 | 数值 |",
            "| --- | --- |",
            f"| 模拟学生数量 | {metrics.total_students} |",
            f"| 总答题数 | {metrics.total_answers} |",
            f"| 总体正确率 | {_format_number(metrics.accuracy)} |",
            f"| 平均最终掌握度 | {_format_number(metrics.mastery.mean_final_mastery)} |",
            f"| 平均掌握率 | {_format_number(metrics.mastery.mean_mastered_rate)} |",
            f"| 完成率 | {_format_number(metrics.mastery.completion_rate)} |",
            f"| 平均完成轮次 | {_format_optional(metrics.mastery.mean_rounds_to_completion)} |",
            f"| 平均掌握度增益 | {_format_number(metrics.mastery.mean_mastery_gain)} |",
            "| 平均路径覆盖知识点数 | "
            f"{_format_number(metrics.path_planning.mean_points_visited)} |",
            "| 前置知识点违规率 | "
            f"{_format_number(metrics.path_planning.prerequisite_violation_rate)} |",
            f"| 难度贴合度 | {_format_number(metrics.difficulty_fit.mean_fit_score)} |",
            "",
            "## 难度档分布",
            "",
            "| 难度档 | 作答数 | 正确率 |",
            "| --- | --- | --- |",
        ]
    )
    for difficulty in Difficulty:
        accuracy = metrics.difficulty_fit.accuracy_by_difficulty.get(difficulty.value)
        lines.append(
            f"| {difficulty.value} | {metrics.difficulty_fit.distribution[difficulty.value]} "
            f"| {_format_optional(accuracy)} |"
        )

    lines.extend(
        [
            "",
            "## 各模拟学生",
            "",
            "| 序号 | 种子 | 答题数 | 正确率 | 掌握知识点 | 是否完成 | 完成轮次 "
            "| 难度贴合度 | 前置违规 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for student in report.students:
        student_metrics = student.metrics
        lines.append(
            f"| {student.student_index} | {student.config.seed} "
            f"| {student_metrics.total_answers} | {_format_number(student_metrics.accuracy)} "
            f"| {student_metrics.mastered_points}/{student_metrics.total_points} "
            f"| {'是' if student_metrics.completed else '否'} "
            f"| {_format_optional(_optional_round(student_metrics.rounds_to_completion))} "
            f"| {_format_number(student_metrics.difficulty_fit)} "
            f"| {student_metrics.prerequisite_violations} |"
        )

    lines.extend(["", "## 路径规划", ""])
    for student in report.students:
        path = " → ".join(student.metrics.path) if student.metrics.path else "—"
        lines.append(f"- 学生 {student.student_index}：{path}")

    lines.extend(
        [
            "",
            "## 指标口径",
            "",
            "- 掌握度收敛：每轮结束后按学情分析重算各知识点掌握度，取全图均值；"
            "`mastery_curve` 从第 0 轮中性先验记录到最终轮。",
            "- 路径规划：`path` 为首次练习的知识点顺序；前置违规为作答时仍有先修知识点"
            "未达掌握度阈值的次数。",
            "- 难度贴合度：难度分值低=0、中=0.5、高=1，`1 - 平均|难度分值 - 模拟学生水平|`。",
            "",
        ]
    )
    return "\n".join(lines)


def render_comparison_markdown(report: ComparisonReport) -> str:
    """把算法对比报告渲染成可直接引用的 Markdown（确定性输出）。"""
    evaluation = report.evaluation
    elo_config = report.configs[MasteryAlgorithm.ELO.value]
    sliding_config = report.configs[MasteryAlgorithm.SLIDING_WINDOW.value]
    lines: list[str] = [
        "# 掌握度算法对比报告",
        "",
        "## 运行配置",
        "",
        "| 配置项 | 值 |",
        "| --- | --- |",
        f"| 模拟学生数量 | {evaluation.students} |",
        f"| 水平 | {evaluation.level:.2f} |",
        f"| 错误模式 | {evaluation.error_pattern.value} |",
        f"| 运行轮次 | {evaluation.rounds} |",
        f"| 随机种子 | {evaluation.seed} |",
        f"| 出题 provider | {report.question_provider} |",
        f"| 模拟学生 provider | {report.student_provider} |",
        "| 对比算法 | elo / sliding_window |",
        f"| 掌握度阈值 | {elo_config.mastery_threshold} |",
        f"| 中性先验掌握度 | {elo_config.neutral_prior_mastery} |",
        f"| 连对升档阈值 | {elo_config.correct_streak_to_raise_difficulty} |",
        f"| 答错降档阈值 | {elo_config.wrong_streak_to_lower_difficulty} |",
        "",
        "## 算法参数",
        "",
        "| 参数 | elo | sliding_window |",
        "| --- | --- | --- |",
        "| 掌握度算法 | "
        f"{elo_config.mastery_algorithm.value} | {sliding_config.mastery_algorithm.value} |",
        f"| 掌握度滑动窗口 | — | {sliding_config.mastery_window_size} |",
        f"| ELO 步长 K | {elo_config.elo_k_factor} | — |",
        f"| ELO 尺度 | {elo_config.elo_rating_scale} | — |",
        f"| ELO 初始评分 | {elo_config.elo_initial_rating} | — |",
        f"| ELO 参考评分 | {elo_config.elo_reference_rating} | — |",
        "| ELO 难度评分（低/中/高） | "
        f"{elo_config.elo_difficulty_low} / {elo_config.elo_difficulty_medium} / "
        f"{elo_config.elo_difficulty_high} | — |",
        f"| 遗忘曲线半衰期（天） | {elo_config.elo_half_life_days} | — |",
        "",
        "## 汇总指标对比",
        "",
        "| 指标 | elo | sliding_window | 差值（elo - sliding_window） |",
        "| --- | --- | --- | --- |",
    ]
    for metric in report.metrics:
        lines.append(
            f"| {metric.label} | {_format_optional(metric.elo)} "
            f"| {_format_optional(metric.sliding_window)} "
            f"| {_format_optional(metric.delta)} |"
        )
    lines.extend(
        [
            "",
            "## 各模拟学生对比",
            "",
            "| 序号 | 种子 | 算法 | 答题数 | 正确率 | 掌握知识点 | 完成轮次 "
            "| 难度贴合度 | 前置违规 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for algorithm in COMPARISON_ALGORITHMS:
        for student in report.reports[algorithm.value].students:
            student_metrics = student.metrics
            lines.append(
                f"| {student.student_index} | {student.config.seed} | {algorithm.value} "
                f"| {student_metrics.total_answers} | {_format_number(student_metrics.accuracy)} "
                f"| {student_metrics.mastered_points}/{student_metrics.total_points} "
                f"| {_format_optional(_optional_round(student_metrics.rounds_to_completion))} "
                f"| {_format_number(student_metrics.difficulty_fit)} "
                f"| {student_metrics.prerequisite_violations} |"
            )
    lines.extend(
        [
            "",
            "## 指标口径",
            "",
            "- 对比在相同评估配置（模拟学生数量、水平、错误模式、运行轮次、随机种子）下"
            "分别运行两种掌握度算法；",
            "- 差值 = elo - sliding_window，正值表示 ELO + 遗忘曲线在该指标上更高；"
            "无定义时记作 —；",
            "- 每次运行使用独立 SQLite 与新建的离线 provider，答题记录与出题位互不干扰；",
            "- 掌握度收敛、路径规划与难度贴合度口径同单算法评估报告，"
            "可由随报告保存的逐轮记录复算。",
            "",
        ]
    )
    return "\n".join(lines)


@contextmanager
def _algorithm_config(algorithm: MasteryAlgorithm | None) -> Iterator[AppConfig]:
    """为一次评估临时覆盖集中配置里的掌握度算法，结束后恢复环境与缓存。"""
    previous = os.environ.get("ADAPTIVE_MATH_CONFIG")
    load_config.cache_clear()
    base = load_config()
    if algorithm is None or base.mastery_algorithm is algorithm:
        yield base
        return
    data = base.model_dump(mode="json")
    data["mastery_algorithm"] = algorithm.value
    with tempfile.TemporaryDirectory(prefix="sim-eval-config-") as directory:
        path = Path(directory) / "config.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.environ["ADAPTIVE_MATH_CONFIG"] = str(path)
        load_config.cache_clear()
        try:
            yield load_config()
        finally:
            if previous is None:
                os.environ.pop("ADAPTIVE_MATH_CONFIG", None)
            else:
                os.environ["ADAPTIVE_MATH_CONFIG"] = previous
            load_config.cache_clear()


@contextmanager
def _database_env(database_path: Path | None) -> Iterator[None]:
    """为一次评估提供隔离的 SQLite：指定路径或临时文件，结束后恢复环境变量。"""
    previous = os.environ.get("ADAPTIVE_MATH_DB")
    temporary: tempfile.TemporaryDirectory[str] | None = None
    try:
        if database_path is None:
            temporary = tempfile.TemporaryDirectory(prefix="sim-eval-")
            resolved = Path(temporary.name) / "evaluation.sqlite3"
        else:
            resolved = database_path
        os.environ["ADAPTIVE_MATH_DB"] = str(resolved)
        yield
    finally:
        if previous is None:
            os.environ.pop("ADAPTIVE_MATH_DB", None)
        else:
            os.environ["ADAPTIVE_MATH_DB"] = previous
        if temporary is not None:
            temporary.cleanup()


def _algorithm_database_path(
    database_path: Path | None, algorithm: MasteryAlgorithm
) -> Path | None:
    """对比运行时给每种算法分配独立的 SQLite 文件，避免答题记录互相污染。"""
    if database_path is None:
        return None
    return database_path.with_name(f"{database_path.stem}-{algorithm.value}{database_path.suffix}")


def _compare_metrics(reports: dict[str, EvaluationReport]) -> list[MetricComparison]:
    """从两种算法的汇总指标提取可比较项，并计算 elo - sliding_window 差值。"""
    elo_metrics = reports[MasteryAlgorithm.ELO.value].metrics
    sliding_metrics = reports[MasteryAlgorithm.SLIDING_WINDOW.value].metrics
    comparisons: list[MetricComparison] = []
    for metric, label, extract in _METRIC_COMPARISONS:
        elo_value = extract(elo_metrics)
        sliding_value = extract(sliding_metrics)
        delta = (
            elo_value - sliding_value
            if elo_value is not None and sliding_value is not None
            else None
        )
        comparisons.append(
            MetricComparison(
                metric=metric,
                label=label,
                elo=elo_value,
                sliding_window=sliding_value,
                delta=delta,
            )
        )
    return comparisons


def _aggregate(students: list[StudentReport]) -> BatchMetrics:
    count = len(students)
    total_answers = sum(student.metrics.total_answers for student in students)
    total_correct = sum(
        sum(1 for record in student.records if record.correct) for student in students
    )
    completion_rounds = [
        student.metrics.rounds_to_completion
        for student in students
        if student.metrics.rounds_to_completion is not None
    ]
    total_violations = sum(student.metrics.prerequisite_violations for student in students)
    distribution = {difficulty.value: 0 for difficulty in Difficulty}
    attempts = {difficulty: 0 for difficulty in Difficulty}
    correct = {difficulty: 0 for difficulty in Difficulty}
    for student in students:
        for record in student.records:
            distribution[record.difficulty.value] += 1
            attempts[record.difficulty] += 1
            if record.correct:
                correct[record.difficulty] += 1
    accuracy_by_difficulty: dict[str, float | None] = {
        difficulty.value: (
            correct[difficulty] / attempts[difficulty] if attempts[difficulty] > 0 else None
        )
        for difficulty in Difficulty
    }

    return BatchMetrics(
        total_students=count,
        total_answers=total_answers,
        accuracy=total_correct / total_answers if total_answers else 0.0,
        mastery=MasterySummary(
            mean_final_mastery=_average(
                [student.metrics.final_mean_mastery for student in students]
            ),
            mean_mastered_rate=_average([student.metrics.mastered_rate for student in students]),
            completion_rate=(
                sum(1 for student in students if student.metrics.completed) / count
                if count
                else 0.0
            ),
            mean_rounds_to_completion=(
                sum(completion_rounds) / len(completion_rounds) if completion_rounds else None
            ),
            mean_mastery_gain=_average([student.metrics.mastery_gain for student in students]),
        ),
        path_planning=PathSummary(
            mean_points_visited=_average(
                [float(len(student.metrics.path)) for student in students]
            ),
            total_prerequisite_violations=total_violations,
            prerequisite_violation_rate=(
                total_violations / total_answers if total_answers else 0.0
            ),
        ),
        difficulty_fit=DifficultySummary(
            mean_fit_score=_average([student.metrics.difficulty_fit for student in students]),
            distribution=distribution,
            accuracy_by_difficulty=accuracy_by_difficulty,
        ),
    )


def _prerequisites(graph: KnowledgeGraph) -> dict[str, set[str]]:
    prerequisites: dict[str, set[str]] = {point.id: set() for point in graph.knowledge_points}
    for edge in graph.edges:
        prerequisites.setdefault(edge.target, set()).add(edge.source)
    return prerequisites


def _mean_mastery(profile: MasteryProfile, total_points: int) -> float:
    if total_points == 0:
        return 0.0
    return sum(profile.mastery.values()) / total_points


def _mastered_count(profile: MasteryProfile, threshold: float) -> int:
    return sum(1 for value in profile.mastery.values() if value >= threshold)


def _average(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _format_number(value: float) -> str:
    return f"{value:.4f}"


def _format_optional(value: float | None) -> str:
    return "—" if value is None else _format_number(value)


def _optional_round(value: int | None) -> float | None:
    return None if value is None else float(value)
