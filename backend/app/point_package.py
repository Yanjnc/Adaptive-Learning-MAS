"""新知识点题包（课本导入闭环）：AI 起草例题/三档题/难度带 → 指导者审核 → 启用。

分工沿用「AI 生成草案，人来审核，运行时规则算法说了算」：指导者上传教材并接受
新知识点后，可以按知识点生成一份完整题包；题包先过程序化校验（结构、三档覆盖、
每道题过算式校验门、例题可被降级路径解析），再由指导者接受才写入图谱。
只有已接受的题包会由 content.py 合并进 KnowledgeGraph，进入学习循环。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import ValidationError

from app import system_log
from app.content import load_knowledge_graph, validate_extra_package
from app.corpus import Fragment, fragments
from app.db import connect
from app.graph import ContentError
from app.models import Difficulty
from app.providers import LLMOutputError, LLMProvider, LLMProviderError, LLMRequest
from app.question_fallback import validate_example_template
from app.question_validation import DifficultyBand, QuestionInvalid, validate_question

MARKER = "角色: 知识点题包"
MAX_ATTEMPTS = 2
MAX_FRAGMENT_CHARS = 12_000

SYSTEM_PROMPT = (
    "你是人教版小学数学教研员。请为给定的知识点设计一份可直接教学的题包："
    "一道例题（含分步讲解）、低/中/高三档练习题，以及每档的数值范围。"
    "只输出一个 JSON 对象，不要输出解释或 Markdown。格式为："
    '{"example": {"stem": "例题题面", "explanation": "分步讲解"}, '
    '"questions": [{"stem": "题面", "answer": 整数答案, "difficulty": "low"}, ...], '
    '"difficulty_bands": {"low": {"terms": [2], "max_operand": 20, "max_result": 20}, '
    '"medium": {...}, "high": {...}}}。'
    "要求：questions 必须覆盖 low、medium、high 三档，每档至少一道；"
    "题面只使用整数与 + - × ÷ ? = 组成的算式，答案必须是非负整数；"
    "difficulty_bands 的 terms 是运算项数，max_operand 是每个操作数上限，"
    "max_result 是结果上限；例题与练习题必须符合该知识点与难度档，不要编造教材原文。"
)


class PointPackageError(Exception):
    """题包流程的基类错误；HTTP 层按子类映射状态码。"""


class UnknownExtraPoint(PointPackageError):
    """知识点不在新知识点登记表里。"""


class PointAlreadyInGraph(PointPackageError):
    """知识点已在基线图谱里，不需要生成题包。"""


class PackageAlreadyAccepted(PointPackageError):
    """题包已启用，不能再拒绝或重复生成。"""


class PackageRejected(PointPackageError):
    """题包已被拒绝，需重新生成后才能启用。"""


class PackageNotFound(PointPackageError):
    """还没有为这个知识点生成题包。"""


class PackageNotApplicable(PointPackageError):
    """题包内容不能启用（结构不合法、题目过不了校验门或图谱校验失败）。"""


class PackageUnavailable(PointPackageError):
    """provider 不可用或连续生成不出合格题包。"""


class PointPackageStatus(StrEnum):
    """新知识点题包的审核状态；JSON 输出仍是这些字符串值。"""

    MISSING = "missing"
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


@dataclass(frozen=True)
class PointPackage:
    """一个知识点的题包状态；``payload`` 为 None 表示尚未生成。"""

    knowledge_point_id: str
    knowledge_point_name: str
    status: PointPackageStatus
    payload: dict[str, Any] | None
    created_at: str | None
    reviewed_at: str | None


@dataclass(frozen=True)
class PackageAcceptResult:
    """接受题包的结果。"""

    knowledge_point_id: str
    status: PointPackageStatus
    message: str
    needs_graph_refresh: bool
    reviewed_at: str


class PointPackageDrafter:
    """拼提示、调 provider、过校验门；失败记日志并抛 ``PackageUnavailable``。"""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    def draft(
        self, point_id: str, point_name: str, fragment_rows: Sequence[Fragment]
    ) -> dict[str, Any]:
        request = build_request(point_id, point_name, fragment_rows)
        detail = ""
        for _ in range(MAX_ATTEMPTS):
            try:
                raw = self._provider.complete(request)
            except LLMProviderError as exc:
                detail = f"provider 不可用：{exc}"
                continue
            try:
                return parse_package(raw, point_id)
            except LLMOutputError as exc:
                detail = str(exc)
        system_log.log_event(
            "warning",
            "point_package",
            "AI 知识点题包生成不可用",
            detail=f"{point_id}: {detail}"[:500],
            source="corpus",
        )
        raise PackageUnavailable(f"AI 题包生成暂不可用：{detail}")


def build_request(point_id: str, point_name: str, fragment_rows: Sequence[Fragment]) -> LLMRequest:
    """拼题包提示：知识点身份 + 已映射的教材片段（截断，避免整本书塞进提示）。"""
    lines = [MARKER, f"知识点 ID: {point_id}", f"知识点名称: {point_name}", "教材片段:"]
    remaining = MAX_FRAGMENT_CHARS
    if not fragment_rows:
        lines.append("（暂无映射片段，请按人教版教材口径与知识点名称命题）")
    for row in fragment_rows:
        if remaining <= 0:
            break
        text = row.text[:remaining]
        lines.append(f"- {row.title}: {text}")
        remaining -= len(text)
    return LLMRequest(system=SYSTEM_PROMPT, user="\n".join(lines), agent="point_package")


def parse_package(raw: str, point_id: str) -> dict[str, Any]:
    """解析并校验模型输出的题包 JSON；不合规抛 ``LLMOutputError``。"""
    data = _load_json_object(raw)
    return normalize_package(data, point_id)


def normalize_package(data: dict[str, Any], point_id: str) -> dict[str, Any]:
    """校验并规范化题包载荷；结构、三档覆盖、算式校验门全部通过才返回。"""
    example = _parse_example(data.get("example"), point_id)
    questions = _parse_questions(data.get("questions"), point_id)
    bands = _parse_bands(data.get("difficulty_bands"))
    for question in questions:
        difficulty = Difficulty(question["difficulty"])
        band = DifficultyBand.model_validate(bands[difficulty.value])
        try:
            validate_question(question["stem"], question["answer"], band)
        except QuestionInvalid as exc:
            raise LLMOutputError(f"知识点题包题目未通过校验门: {exc}") from exc
    return {"example": example, "questions": questions, "difficulty_bands": bands}


def list_packages() -> list[PointPackage]:
    """所有已登记新知识点及其题包状态，按登记顺序。"""
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT k.id, k.name, p.payload, p.status, p.created_at, p.reviewed_at "
            "FROM extra_knowledge_points k "
            "LEFT JOIN extra_point_packages p ON p.knowledge_point_id = k.id "
            "ORDER BY k.created_at, k.id"
        ).fetchall()
    result: list[PointPackage] = []
    for row in rows:
        payload: dict[str, Any] | None = None
        if row["payload"] is not None:
            try:
                parsed: Any = json.loads(str(row["payload"]))
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                payload = parsed
        result.append(
            PointPackage(
                knowledge_point_id=str(row["id"]),
                knowledge_point_name=str(row["name"]),
                status=(
                    PointPackageStatus(str(row["status"]))
                    if row["status"] is not None
                    else PointPackageStatus.MISSING
                ),
                payload=payload,
                created_at=None if row["created_at"] is None else str(row["created_at"]),
                reviewed_at=None if row["reviewed_at"] is None else str(row["reviewed_at"]),
            )
        )
    return result


def generate_package(point_id: str, provider: LLMProvider) -> PointPackage:
    """为新知识点起草题包并落为待审核状态。"""
    with closing(connect()) as connection:
        point = connection.execute(
            "SELECT id, name FROM extra_knowledge_points WHERE id = ?", (point_id,)
        ).fetchone()
        if point is None:
            if point_id in {p.id for p in load_knowledge_graph().knowledge_points}:
                raise PointAlreadyInGraph("该知识点已在基线图谱中，无需生成题包")
            raise UnknownExtraPoint(f"知识点 {point_id} 不存在")
        existing = connection.execute(
            "SELECT status FROM extra_point_packages WHERE knowledge_point_id = ?", (point_id,)
        ).fetchone()
        if existing is not None and str(existing["status"]) == PointPackageStatus.ACCEPTED:
            raise PackageAlreadyAccepted("该知识点题包已启用，不能重新生成")

    payload = PointPackageDrafter(provider).draft(point_id, str(point["name"]), fragments(point_id))
    now = system_log.now_iso()
    with closing(connect()) as connection, connection:
        connection.execute(
            "INSERT INTO extra_point_packages "
            "(knowledge_point_id, payload, status, created_at, reviewed_at) "
            "VALUES (?, ?, 'pending', ?, NULL) "
            "ON CONFLICT(knowledge_point_id) DO UPDATE SET "
            "payload = excluded.payload, status = 'pending', "
            "created_at = excluded.created_at, reviewed_at = NULL",
            (point_id, json.dumps(payload, ensure_ascii=False), now),
        )
    return PointPackage(
        knowledge_point_id=point_id,
        knowledge_point_name=str(point["name"]),
        status=PointPackageStatus.PENDING,
        payload=payload,
        created_at=now,
        reviewed_at=None,
    )


def accept_package(point_id: str, overrides: dict[str, Any] | None = None) -> PackageAcceptResult:
    """接受题包并校验合并后的图谱；成功后才标记为已启用。"""
    with closing(connect()) as connection, connection:
        point = connection.execute(
            "SELECT id, name FROM extra_knowledge_points WHERE id = ?", (point_id,)
        ).fetchone()
        if point is None:
            raise UnknownExtraPoint(f"知识点 {point_id} 不存在")
        row = connection.execute(
            "SELECT payload, status, reviewed_at FROM extra_point_packages "
            "WHERE knowledge_point_id = ?",
            (point_id,),
        ).fetchone()
        if row is None:
            raise PackageNotFound("还没有为这个知识点生成题包")
        if str(row["status"]) == PointPackageStatus.ACCEPTED:
            reviewed_at = row["reviewed_at"]
            return PackageAcceptResult(
                knowledge_point_id=point_id,
                status=PointPackageStatus.ACCEPTED,
                message="题包已经启用过，未重复入库",
                needs_graph_refresh=False,
                reviewed_at=str(reviewed_at) if reviewed_at is not None else "",
            )
        if str(row["status"]) == PointPackageStatus.REJECTED:
            raise PackageRejected("题包已被拒绝，请重新生成后再启用")
        try:
            stored: Any = json.loads(str(row["payload"]))
        except json.JSONDecodeError as exc:
            raise PackageNotApplicable("题包内容不是合法 JSON，请重新生成") from exc
        if not isinstance(stored, dict):
            raise PackageNotApplicable("题包内容不是 JSON 对象，请重新生成")
        merged: dict[str, Any] = {**stored, **({} if overrides is None else overrides)}
        try:
            payload = normalize_package(merged, point_id)
        except (LLMOutputError, ValidationError) as exc:
            raise PackageNotApplicable(f"题包未通过校验：{exc}") from exc
        try:
            validate_extra_package(point_id, str(point["name"]), payload)
        except ContentError as exc:
            raise PackageNotApplicable(f"题包无法进入图谱：{exc}") from exc

        reviewed_at = system_log.now_iso()
        connection.execute(
            "UPDATE extra_point_packages SET payload = ?, status = 'accepted', reviewed_at = ? "
            "WHERE knowledge_point_id = ?",
            (json.dumps(payload, ensure_ascii=False), reviewed_at, point_id),
        )
    return PackageAcceptResult(
        knowledge_point_id=point_id,
        status=PointPackageStatus.ACCEPTED,
        message=f"题包已启用，知识点「{point['name']}」进入学习循环",
        needs_graph_refresh=True,
        reviewed_at=reviewed_at,
    )


def reject_package(point_id: str) -> tuple[str, PointPackageStatus, str]:
    """拒绝待审题包；已启用的题包不能改判拒绝。"""
    with closing(connect()) as connection, connection:
        row = connection.execute(
            "SELECT status FROM extra_point_packages WHERE knowledge_point_id = ?", (point_id,)
        ).fetchone()
        if row is None:
            raise PackageNotFound("还没有为这个知识点生成题包")
        if str(row["status"]) == PointPackageStatus.ACCEPTED:
            raise PackageAlreadyAccepted("题包已启用，不能改判拒绝")
        reviewed_at = system_log.now_iso()
        connection.execute(
            "UPDATE extra_point_packages SET status = 'rejected', reviewed_at = ? "
            "WHERE knowledge_point_id = ?",
            (reviewed_at, point_id),
        )
    return point_id, PointPackageStatus.REJECTED, reviewed_at


def _parse_example(value: object, point_id: str) -> dict[str, str]:
    record = _as_object(value, "example")
    stem = _require_text(record, "stem", "例题题面")
    explanation = _require_text(record, "explanation", "例题讲解")
    try:
        validate_example_template(stem)
    except QuestionInvalid as exc:
        raise LLMOutputError(f"例题题面无法被降级路径解析: {exc}") from exc
    return {"id": f"{point_id}-ex", "stem": stem, "explanation": explanation}


def _parse_questions(value: object, point_id: str) -> list[dict[str, Any]]:
    items = _as_list(value, "questions")
    if not items:
        raise LLMOutputError("知识点题包缺少 questions")
    counts: dict[str, int] = {}
    questions: list[dict[str, Any]] = []
    for item in items:
        record = _as_object(item, "questions")
        stem = _require_text(record, "stem", "题面")
        answer = record.get("answer")
        if not isinstance(answer, int) or isinstance(answer, bool):
            raise LLMOutputError(f"题目答案必须是整数: {answer!r}")
        raw_difficulty = record.get("difficulty")
        if not isinstance(raw_difficulty, str):
            raise LLMOutputError(f"题目缺少难度档: {raw_difficulty!r}")
        try:
            difficulty = Difficulty(raw_difficulty)
        except ValueError as exc:
            raise LLMOutputError(f"未知难度档: {raw_difficulty!r}") from exc
        counts[difficulty.value] = counts.get(difficulty.value, 0) + 1
        questions.append(
            {
                "id": f"{point_id}-{difficulty.value}-{counts[difficulty.value]}",
                "stem": stem,
                "answer": answer,
                "difficulty": difficulty.value,
            }
        )
    missing = [difficulty.value for difficulty in Difficulty if difficulty.value not in counts]
    if missing:
        raise LLMOutputError(f"题包缺少难度档题目: {', '.join(missing)}")
    return questions


def _parse_bands(value: object) -> dict[str, dict[str, Any]]:
    record = _as_object(value, "difficulty_bands")
    bands: dict[str, dict[str, Any]] = {}
    for difficulty in Difficulty:
        raw = record.get(difficulty.value)
        if raw is None:
            raise LLMOutputError(f"题包缺少 {difficulty.value} 难度带")
        try:
            band = DifficultyBand.model_validate(raw)
        except ValidationError as exc:
            raise LLMOutputError(f"{difficulty.value} 难度带不合法: {exc}") from exc
        bands[difficulty.value] = band.model_dump()
    return bands


def _as_list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise LLMOutputError(f"知识点题包的 {label} 必须是列表")
    return value


def _as_object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise LLMOutputError(f"知识点题包的 {label} 必须是 JSON 对象")
    return value


def _require_text(record: dict[str, Any], key: str, label: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LLMOutputError(f"知识点题包缺少{label}（{key}）")
    return value.strip()


def _load_json_object(raw: str) -> dict[str, Any]:
    """读取一个 JSON 对象；允许模型用 ```json 围栏包住结果，其余严格拒绝。"""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.removeprefix("json")
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMOutputError(f"知识点题包不是合法 JSON: {raw!r}") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise LLMOutputError(f"知识点题包不是合法 JSON: {raw!r}") from None
    if not isinstance(data, dict):
        raise LLMOutputError(f"知识点题包必须是 JSON 对象: {raw!r}")
    return data
