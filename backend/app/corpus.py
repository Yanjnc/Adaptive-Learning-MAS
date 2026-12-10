"""教材语料与图谱构建（#8 B）：上传教材/课表 → AI 草案 → 逐条审核入库。

分工照「AI 生成草案，人来审核，运行时规则算法说了算」（spec 实现决策 16）：
上传即调一次 LLM 提取「知识点 + 先修边 + 教材片段 + 映射」，输出过一道程序化
校验（JSON 可解析、字段齐全、引用的点与片段能对上）；不合格重试一次，仍不行
就退回确定性草案——按「第X单元 / 单元 / 课 / 章节」类标题行切片段，不造知识点
也不造边，并记一行 ``corpus_extract`` 降级日志。

审核按 kind 入库：片段进 ``corpus_fragments``；新知识点只登记在
``extra_knowledge_points``（没有例题与三档练习题，**不进学习循环**，需补例题与
练习题）；先修边进 ``extra_graph_edges``，两端必须在「基线图谱 ∪ 已接受新点」
里且加边后不成环；映射进 ``knowledge_fragment_links``，片段必须是已接受的。
不使用向量库：片段按「知识点 → 片段」映射表查取（spec 实现决策 10）。
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from app import system_log
from app.content import load_knowledge_graph
from app.db import connect
from app.graph import KnowledgeGraph
from app.providers import LLMOutputError, LLMProvider, LLMProviderError, LLMRequest

# 提示里的稳定标记：测试里的假 provider 靠它认出这类请求。
MARKER = "角色: 教材语料提取"
DRAFT_KINDS = ("knowledge_point", "edge", "fragment", "mapping")
SUPPORTED_SUFFIXES = (".pdf", ".txt", ".md")
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 100_000
PROMPT_TEXT_CHARS = 20_000
# 输出不合规重试一次，仍不合格就降级：草案是辅助，不值得为一个点反复调模型。
MAX_ATTEMPTS = 2
TITLE_MAX_CHARS = 60

SYSTEM_PROMPT = (
    "你是小学数学教材分析助手。请从给定的教材或课表文本里提取知识图谱草案，"
    "只输出一个 JSON 对象，不要输出解释或 Markdown。格式为："
    '{"knowledge_points": [{"name": "知识点名称", "suggested_id": "英文小写ID，用连字符", '
    '"prerequisite_names": ["先修知识点名称或ID"]}], '
    '"edges": [{"source_id_or_name": "先修点", "target_id_or_name": "后继点"}], '
    '"fragments": [{"title": "片段标题", "text": "教材原文摘录"}], '
    '"mappings": [{"knowledge_point_id_or_name": "知识点", "fragment_title": "片段标题"}]}。'
    "只提取文本里真实出现的内容：没有把握的知识点宁可不写，不要编造。"
    "知识点与片段名称必须前后一致，edges 与 mappings 只能引用上面定义过的名称或给定图谱里的知识点。"
)

# 「第X单元 / 单元 / 课 / 章节」类标题行：确定性草案只按这些行切片段。
_HEADING = re.compile(
    r"^\s*(?:第\s*[0-9一二三四五六七八九十百零]+\s*(?:单元|课|章|节)"
    r"|单元\s*[0-9一二三四五六七八九十百零]*"
    r"|章节?\s*[0-9一二三四五六七八九十百零]*"
    r"|课\s*[0-9一二三四五六七八九十百零]+)"
)


class UnreadableDocument(ValueError):
    """文件抽不出可用文本：扩展名不支持、超限、扫描件/加密 PDF 等。"""


class CorpusError(Exception):
    """语料审核的基类错误；HTTP 层按子类映射状态码。"""


class UnknownUpload(CorpusError):
    """上传记录不存在。"""


class UnknownDraft(CorpusError):
    """草案不存在。"""


class DraftAlreadyAccepted(CorpusError):
    """草案已接受后再改判拒绝：入库行不会回滚，回 409 让指导者重新上传更正。"""


class DraftNotApplicable(CorpusError):
    """草案内容不能入库（必填空、引用对不上、成环……），HTTP 层回 422。"""


@dataclass(frozen=True)
class DraftItem:
    """一条待入库的草案：kind 决定 payload 形状。"""

    kind: str
    payload: dict[str, object]


@dataclass(frozen=True)
class DraftBundle:
    """一次起草的结果；``degraded`` 表示来自确定性兜底而不是模型。"""

    degraded: bool
    items: list[DraftItem]


@dataclass(frozen=True)
class Draft:
    """落库后的草案行。"""

    id: int
    upload_id: int
    kind: str
    payload: dict[str, object]
    status: str
    created_at: str
    reviewed_at: str | None


@dataclass(frozen=True)
class UploadSummary:
    """上传列表的一行：文件与草案处理情况。"""

    id: int
    filename: str
    created_at: str
    draft_count: int
    pending_count: int


@dataclass(frozen=True)
class Fragment:
    """已入库的教材片段，附它映射到的知识点。"""

    id: int
    upload_id: int
    title: str
    text: str
    created_at: str
    knowledge_point_ids: list[str]


@dataclass(frozen=True)
class AcceptResult:
    """一条草案的入库结果；``needs_graph_refresh`` 让端点决定是否重载图谱。"""

    draft_id: int
    kind: str
    status: str
    message: str
    already_in_graph: bool
    needs_graph_refresh: bool
    reviewed_at: str


# ---------- 文本抽取 ----------


def extract_text(filename: str, content: bytes) -> str:
    """从上传文件抽出纯文本；抽不出内容抛 ``UnreadableDocument``（中文原因）。"""
    if len(content) > MAX_FILE_BYTES:
        raise UnreadableDocument("文件超过 2 MB 上限，请拆分后再上传")
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise UnreadableDocument("只支持 PDF、TXT、Markdown（.md）文件")
    text = _pdf_text(content) if suffix == ".pdf" else _plain_text(content)
    text = text.strip()
    if not text:
        raise UnreadableDocument("没能从文件里抽出文字；扫描件或加密 PDF 请换文字版")
    return text[:MAX_TEXT_CHARS]


def _plain_text(content: bytes) -> str:
    """TXT/MD：utf-8 优先，失败退 gbk（老教材转存常见），再失败就是读不出。"""
    for encoding in ("utf-8", "gbk"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnreadableDocument("文本既不是 UTF-8 也不是 GBK 编码，请转成 UTF-8 后再上传")


def _pdf_text(content: bytes) -> str:
    """PDF 逐页抽文本；pypdf 的解析异常统一换成可读的中文提示。"""
    try:
        reader = PdfReader(BytesIO(content))
        if reader.is_encrypted:
            raise UnreadableDocument("这个 PDF 已加密，请提供未加密的文字版")
        pages = [page.extract_text() or "" for page in reader.pages]
    except UnreadableDocument:
        raise
    except Exception as exc:  # pypdf 的各种解析异常都归为「抽不出文字」
        raise UnreadableDocument("没能从 PDF 里抽出文字；扫描件或加密 PDF 请换文字版") from exc
    return "\n".join(pages)


# ---------- AI 草案 ----------


class CorpusDrafter:
    """拼提示、调 provider、过校验门；不行就退回确定性草案。"""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    def draft(self, filename: str, text: str, graph: KnowledgeGraph) -> DraftBundle:
        """按上传文本起草；``graph`` 是接受新点与边之前可引用的基线。"""
        request = build_request(filename, text, graph)
        detail = ""
        for _ in range(MAX_ATTEMPTS):
            try:
                raw = self._provider.complete(request)
            except LLMProviderError as exc:
                detail = f"provider 不可用：{exc}"
                break
            try:
                return DraftBundle(degraded=False, items=_parse_draft(raw, graph))
            except LLMOutputError as exc:
                detail = str(exc)
        items = _fallback_items(filename, text)
        system_log.log_event(
            "warning",
            "corpus_extract",
            "AI 草案不可用，已改为按标题切分的确定性草案（只切片段，不造知识点与先修边）",
            detail=f"{filename}: {detail}"[:500],
            source="corpus",
        )
        return DraftBundle(degraded=True, items=items)


def build_request(filename: str, text: str, graph: KnowledgeGraph) -> LLMRequest:
    """拼教材提取提示：基线图谱清单 + 上传原文（截断，别把整本书塞进提示）。"""
    lines = [MARKER, f"文件名: {filename}", "基线图谱里的知识点（可被 edges/mappings 引用）:"]
    lines.extend(f"- {point.id} | {point.name}" for point in graph.knowledge_points)
    lines.append("教材或课表文本:")
    lines.append(text[:PROMPT_TEXT_CHARS])
    return LLMRequest(system=SYSTEM_PROMPT, user="\n".join(lines), agent="corpus_extract")


def _parse_draft(raw: str, graph: KnowledgeGraph) -> list[DraftItem]:
    """解析并校验模型输出；任何一项不合格都抛 ``LLMOutputError``。"""
    data = _load_json_object(raw)
    points = _parse_points(data.get("knowledge_points"))
    fragments = _parse_fragments(data.get("fragments"))
    refs = _known_refs(graph, points)
    fragment_titles = {_stored_text(fragment["title"]) for fragment in fragments}

    edges = _parse_edges(data.get("edges"), refs)
    mappings = _parse_mappings(data.get("mappings"), refs, fragment_titles)

    items: list[DraftItem] = [DraftItem("knowledge_point", point) for point in points]
    items.extend(DraftItem("edge", edge) for edge in edges)
    items.extend(DraftItem("fragment", fragment) for fragment in fragments)
    items.extend(DraftItem("mapping", mapping) for mapping in mappings)
    if not items:
        raise LLMOutputError("教材草案里没有任何知识点、边或片段")
    return items


def _parse_points(value: object) -> list[dict[str, object]]:
    items = _as_list(value, "knowledge_points")
    points: list[dict[str, object]] = []
    seen: set[str] = set()
    for item in items:
        record = _as_object(item, "knowledge_points")
        name = _require_text(record, "name", "知识点名称")
        suggested_id = _require_text(record, "suggested_id", "知识点 ID")
        if suggested_id in seen:
            raise LLMOutputError(f"知识点 ID 重复: {suggested_id}")
        seen.add(suggested_id)
        prerequisites = record.get("prerequisite_names", [])
        if not isinstance(prerequisites, list) or not all(
            isinstance(name_or_id, str) for name_or_id in prerequisites
        ):
            raise LLMOutputError(f"知识点 {suggested_id} 的 prerequisite_names 必须是字符串列表")
        points.append(
            {
                "name": name,
                "suggested_id": suggested_id,
                "prerequisite_names": [
                    name_or_id.strip() for name_or_id in prerequisites if name_or_id.strip()
                ],
            }
        )
    return points


def _parse_fragments(value: object) -> list[dict[str, object]]:
    items = _as_list(value, "fragments")
    fragments: list[dict[str, object]] = []
    seen: set[str] = set()
    for item in items:
        record = _as_object(item, "fragments")
        title = _require_text(record, "title", "片段标题")
        text = _require_text(record, "text", "片段正文")
        if title in seen:
            raise LLMOutputError(f"片段标题重复: {title}")
        seen.add(title)
        fragments.append({"title": title, "text": text})
    return fragments


def _parse_edges(value: object, refs: dict[str, str]) -> list[dict[str, object]]:
    items = _as_list(value, "edges")
    edges: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        record = _as_object(item, "edges")
        source = _resolve_ref(record, "source_id_or_name", "先修边起点", refs)
        target = _resolve_ref(record, "target_id_or_name", "先修边终点", refs)
        if source == target:
            raise LLMOutputError(f"先修边两端相同: {source}")
        if (source, target) in seen:
            raise LLMOutputError(f"先修边重复: {source} → {target}")
        seen.add((source, target))
        edges.append({"source_id_or_name": source, "target_id_or_name": target})
    return edges


def _parse_mappings(
    value: object, refs: dict[str, str], fragment_titles: set[str]
) -> list[dict[str, object]]:
    items = _as_list(value, "mappings")
    mappings: list[dict[str, object]] = []
    for item in items:
        record = _as_object(item, "mappings")
        point = _resolve_ref(record, "knowledge_point_id_or_name", "映射的知识点", refs)
        fragment_title = _require_text(record, "fragment_title", "映射的片段标题")
        if fragment_title not in fragment_titles:
            raise LLMOutputError(f"映射引用了不存在的片段: {fragment_title}")
        mappings.append({"knowledge_point_id_or_name": point, "fragment_title": fragment_title})
    return mappings


def _known_refs(graph: KnowledgeGraph, points: Sequence[dict[str, object]]) -> dict[str, str]:
    """草案内可引用的知识点：基线图谱的 ID/名称 + 本草案新点的名称/建议 ID。"""
    refs = {point.id: point.id for point in graph.knowledge_points}
    refs.update({point.name: point.id for point in graph.knowledge_points})
    for point in points:
        name = _stored_text(point["name"])
        suggested_id = _stored_text(point["suggested_id"])
        # 基线图谱的同名/同 ID 引用优先：草案里重复定义一个已有点时，edges 与
        # mappings 仍指向基线那个（已有点接受即无操作，不该被新 ID 影子覆盖）。
        refs.setdefault(name, suggested_id)
        refs.setdefault(suggested_id, suggested_id)
    return refs


def _resolve_ref(record: dict[str, object], key: str, label: str, refs: dict[str, str]) -> str:
    value = _require_text(record, key, label)
    resolved = refs.get(value)
    if resolved is None:
        raise LLMOutputError(f"{label}对不上任何知识点: {value}")
    return resolved


def _as_list(value: object, label: str) -> list[object]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise LLMOutputError(f"教材草案的 {label} 必须是列表")
    return value


def _as_object(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise LLMOutputError(f"教材草案的 {label} 条目必须是 JSON 对象")
    return value


def _require_text(record: dict[str, object], key: str, label: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LLMOutputError(f"教材草案缺少{label}（{key}）")
    return value.strip()


def _stored_text(value: object) -> str:
    """取已校验的字符串字段；给调用方一个明确类型，避免到处再写 isinstance。"""
    if not isinstance(value, str):
        raise LLMOutputError(f"教材草案字段类型不对: {value!r}")
    return value


def _load_json_object(raw: str) -> dict[str, object]:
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
            raise LLMOutputError(f"教材草案不是合法 JSON: {raw!r}") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise LLMOutputError(f"教材草案不是合法 JSON: {raw!r}") from None
    if not isinstance(data, dict):
        raise LLMOutputError(f"教材草案必须是 JSON 对象: {raw!r}")
    return data


# ---------- 确定性草案（按标题切片段） ----------


def _fallback_items(filename: str, text: str) -> list[DraftItem]:
    """模型不可用时的兜底：只按标题行切片段，不造知识点与边。"""
    sections = _split_by_headings(filename, text)
    return [DraftItem("fragment", {"title": title, "text": body}) for title, body in sections]


def _split_by_headings(filename: str, text: str) -> list[tuple[str, str]]:
    """按「第X单元 / 单元 / 课 / 章节」类标题行切片段；没有标题就整篇一段。"""
    stem = Path(filename).stem or "上传文本"
    sections: list[tuple[str, list[str]]] = []
    title = ""
    body: list[str] = []
    for line in text.splitlines():
        if _HEADING.match(line):
            _flush(sections, title or stem, body)
            title = line.strip()[:TITLE_MAX_CHARS]
            body = []
        else:
            body.append(line)
    _flush(sections, title or stem, body)
    if not sections:
        return [(stem, text.strip())]

    seen: dict[str, int] = {}
    result: list[tuple[str, str]] = []
    for name, lines in sections:
        seen[name] = seen.get(name, 0) + 1
        suffix = "" if seen[name] == 1 else f"（{seen[name]}）"
        result.append((f"{name}{suffix}", "\n".join(lines).strip()))
    return result


def _flush(sections: list[tuple[str, list[str]]], title: str, body: list[str]) -> None:
    """收一段：有标题、正文非空才成片段；标题也做小节兜底，避免丢正文。"""
    if title.strip() and any(line.strip() for line in body):
        sections.append((title.strip(), list(body)))


# ---------- 存储与审核 ----------


def create_upload(
    guide_id: int, filename: str, raw_text: str, drafts: DraftBundle
) -> tuple[int, list[Draft]]:
    """落一次上传与它的全部草案，返回上传 ID 与逐条草案。"""
    now = system_log.now_iso()
    with closing(_connect()) as connection, connection:
        cursor = connection.execute(
            "INSERT INTO corpus_uploads (guide_id, filename, raw_text, created_at) "
            "VALUES (?, ?, ?, ?)",
            (guide_id, filename, raw_text, now),
        )
        upload_id = int(cursor.lastrowid or 0)
        rows = [_insert_draft(connection, upload_id, item, now) for item in drafts.items]
    return upload_id, rows


def _insert_draft(
    connection: sqlite3.Connection, upload_id: int, item: DraftItem, now: str
) -> Draft:
    if item.kind not in DRAFT_KINDS:
        raise DraftNotApplicable(f"未知的草案类型: {item.kind}")
    cursor = connection.execute(
        "INSERT INTO corpus_drafts (upload_id, kind, payload, status, created_at) "
        "VALUES (?, ?, ?, 'pending', ?)",
        (upload_id, item.kind, json.dumps(item.payload, ensure_ascii=False), now),
    )
    return Draft(
        id=int(cursor.lastrowid or 0),
        upload_id=upload_id,
        kind=item.kind,
        payload=item.payload,
        status="pending",
        created_at=now,
        reviewed_at=None,
    )


def uploads() -> list[UploadSummary]:
    """历次上传，新在前，附草案总数与待审数。"""
    with closing(_connect()) as connection:
        rows = connection.execute(
            """
            SELECT u.id, u.filename, u.created_at,
                   COUNT(d.id) AS draft_count,
                   COALESCE(SUM(CASE WHEN d.status = 'pending' THEN 1 ELSE 0 END), 0)
                       AS pending_count
            FROM corpus_uploads u
            LEFT JOIN corpus_drafts d ON d.upload_id = u.id
            GROUP BY u.id
            ORDER BY u.id DESC
            """
        ).fetchall()
    return [
        UploadSummary(
            id=int(row["id"]),
            filename=str(row["filename"]),
            created_at=str(row["created_at"]),
            draft_count=int(row["draft_count"]),
            pending_count=int(row["pending_count"]),
        )
        for row in rows
    ]


def drafts_of(upload_id: int) -> list[Draft]:
    """某次上传抽出的全部草案，按生成顺序。"""
    with closing(_connect()) as connection:
        exists = connection.execute(
            "SELECT 1 FROM corpus_uploads WHERE id = ?", (upload_id,)
        ).fetchone()
        if exists is None:
            raise UnknownUpload(f"上传记录 {upload_id} 不存在")
        rows = connection.execute(
            "SELECT id, upload_id, kind, payload, status, created_at, reviewed_at "
            "FROM corpus_drafts WHERE upload_id = ? ORDER BY id",
            (upload_id,),
        ).fetchall()
    return [_row_to_draft(row) for row in rows]


def _load_draft(connection: sqlite3.Connection, draft_id: int) -> Draft | None:
    row = connection.execute(
        "SELECT id, upload_id, kind, payload, status, created_at, reviewed_at "
        "FROM corpus_drafts WHERE id = ?",
        (draft_id,),
    ).fetchone()
    return None if row is None else _row_to_draft(row)


def _row_to_draft(row: sqlite3.Row) -> Draft:
    payload: object = json.loads(str(row["payload"]))
    if not isinstance(payload, dict):
        payload = {}
    reviewed_at = row["reviewed_at"]
    return Draft(
        id=int(row["id"]),
        upload_id=int(row["upload_id"]),
        kind=str(row["kind"]),
        payload=payload,
        status=str(row["status"]),
        created_at=str(row["created_at"]),
        reviewed_at=None if reviewed_at is None else str(reviewed_at),
    )


def accept_draft(draft_id: int, overrides: dict[str, object] | None = None) -> AcceptResult:
    """接受一条草案并按 kind 入库；``overrides`` 覆盖 payload 里的键。"""
    overrides = {} if overrides is None else overrides
    graph = _baseline_graph()
    with closing(_connect()) as connection, connection:
        draft = _load_draft(connection, draft_id)
        if draft is None:
            raise UnknownDraft(f"草案 {draft_id} 不存在")
        if draft.status == "accepted":
            # 已接受的草案再点一次不重复入库：片段/边都靠唯一键去重，但重复提示
            # 更诚实——指导者能分清「这次真的入库了」与「早就入库了」。
            return AcceptResult(
                draft_id=draft.id,
                kind=draft.kind,
                status=draft.status,
                message="这条草案已经接受过，未重复入库",
                already_in_graph=False,
                needs_graph_refresh=False,
                reviewed_at=draft.reviewed_at or draft.created_at,
            )
        payload = _merge_overrides(draft.payload, overrides)
        outcome = _apply(connection, draft.kind, payload, draft.upload_id, graph)
        reviewed_at = system_log.now_iso()
        connection.execute(
            "UPDATE corpus_drafts SET status = 'accepted', reviewed_at = ? WHERE id = ?",
            (reviewed_at, draft.id),
        )
    return AcceptResult(
        draft_id=draft.id,
        kind=draft.kind,
        status="accepted",
        message=outcome.message,
        already_in_graph=outcome.already_in_graph,
        needs_graph_refresh=outcome.needs_graph_refresh,
        reviewed_at=reviewed_at,
    )


@dataclass(frozen=True)
class _Applied:
    message: str
    already_in_graph: bool = False
    needs_graph_refresh: bool = False


# 界面上的编辑框用短键（source / target / knowledge_point_id），草案 payload 用
# 契约里的长键；覆盖进来时统一成 payload 的键，两种写法都能改到同一个字段。
_OVERRIDE_ALIASES = {
    "source": "source_id_or_name",
    "target": "target_id_or_name",
    "knowledge_point_id": "knowledge_point_id_or_name",
}


def _merge_overrides(payload: dict[str, object], overrides: dict[str, object]) -> dict[str, object]:
    merged = dict(payload)
    for key, value in overrides.items():
        merged[_OVERRIDE_ALIASES.get(key, key)] = value
    return merged


def _apply(
    connection: sqlite3.Connection,
    kind: str,
    payload: dict[str, object],
    upload_id: int,
    graph: KnowledgeGraph,
) -> _Applied:
    if kind == "fragment":
        return _apply_fragment(connection, payload, upload_id)
    if kind == "knowledge_point":
        return _apply_knowledge_point(connection, payload, graph)
    if kind == "edge":
        return _apply_edge(connection, payload, graph)
    if kind == "mapping":
        return _apply_mapping(connection, payload, graph)
    raise DraftNotApplicable(f"未知的草案类型: {kind}")


def _apply_fragment(
    connection: sqlite3.Connection, payload: dict[str, object], upload_id: int
) -> _Applied:
    title = _payload_text(payload, "title", "片段标题")
    text = _payload_text(payload, "text", "片段正文")
    connection.execute(
        "INSERT INTO corpus_fragments (upload_id, title, text, created_at) VALUES (?, ?, ?, ?)",
        (upload_id, title, text, system_log.now_iso()),
    )
    return _Applied(message=f"片段「{title}」已入库")


def _apply_knowledge_point(
    connection: sqlite3.Connection, payload: dict[str, object], graph: KnowledgeGraph
) -> _Applied:
    name = _payload_text(payload, "name", "知识点名称")
    point_id = _payload_text(payload, "suggested_id", "知识点 ID")
    if point_id in {point.id for point in graph.knowledge_points}:
        return _Applied(
            message="该知识点已在基线图谱中，无需重复登记",
            already_in_graph=True,
        )
    connection.execute(
        """
        INSERT INTO extra_knowledge_points (id, name, created_at) VALUES (?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET name = excluded.name
        """,
        (point_id, name, system_log.now_iso()),
    )
    return _Applied(
        message=(
            f"已登记新知识点「{name}」（{point_id}）；它还没有例题与练习题，"
            "暂不进学习循环，需补例题与练习题后才能启用"
        )
    )


def _apply_edge(
    connection: sqlite3.Connection, payload: dict[str, object], graph: KnowledgeGraph
) -> _Applied:
    refs = _point_refs(connection, graph)
    source = _payload_ref(payload, "source_id_or_name", "先修边起点", refs)
    target = _payload_ref(payload, "target_id_or_name", "先修边终点", refs)
    if source == target:
        raise DraftNotApplicable("先修边的起点与终点不能是同一个知识点")
    baseline_ids = {point.id for point in graph.knowledge_points}
    both_baseline = source in baseline_ids and target in baseline_ids
    # 新点只登记在 extra_knowledge_points，不在 KnowledgeGraph 里；验环另按 id/边
    # 判定，把涉及新点的边也算进来（design §4.B）。
    _ensure_acyclic(connection, graph, source, target)
    cursor = connection.execute(
        "INSERT OR IGNORE INTO extra_graph_edges (source, target, created_at) VALUES (?, ?, ?)",
        (source, target, system_log.now_iso()),
    )
    inserted = cursor.rowcount > 0
    if not both_baseline:
        return _Applied(
            message=(
                f"已登记先修边 {source} → {target}；但它涉及尚未进入图谱的新知识点，"
                "补上例题与练习题之前不会合并进学习用的图谱"
            )
        )
    if not inserted:
        return _Applied(message=f"先修边 {source} → {target} 已经在图谱里了")
    return _Applied(
        message=f"先修边 {source} → {target} 已入库并立即生效",
        needs_graph_refresh=True,
    )


def _apply_mapping(
    connection: sqlite3.Connection, payload: dict[str, object], graph: KnowledgeGraph
) -> _Applied:
    refs = _point_refs(connection, graph)
    point_id = _payload_ref(payload, "knowledge_point_id_or_name", "映射的知识点", refs)
    fragment_title = _payload_text(payload, "fragment_title", "映射的片段标题")
    row = connection.execute(
        "SELECT id FROM corpus_fragments WHERE title = ? ORDER BY id DESC LIMIT 1",
        (fragment_title,),
    ).fetchone()
    if row is None:
        raise DraftNotApplicable(f"片段「{fragment_title}」还没入库，请先接受对应的片段草案")
    fragment_id = int(row["id"])
    cursor = connection.execute(
        "INSERT OR IGNORE INTO knowledge_fragment_links "
        "(knowledge_point_id, fragment_id, created_at) VALUES (?, ?, ?)",
        (point_id, fragment_id, system_log.now_iso()),
    )
    if cursor.rowcount <= 0:
        return _Applied(message=f"知识点 {point_id} 与片段「{fragment_title}」已经建立过映射")
    return _Applied(message=f"知识点 {point_id} 已映射到片段「{fragment_title}」")


def _payload_text(payload: dict[str, object], key: str, label: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise DraftNotApplicable(f"{label}不能为空（{key}）")
    return value.strip()


def _payload_ref(payload: dict[str, object], key: str, label: str, refs: dict[str, str]) -> str:
    value = _payload_text(payload, key, label)
    resolved = refs.get(value)
    if resolved is None:
        raise DraftNotApplicable(f"{label}对不上任何已有知识点: {value}")
    return resolved


def _point_refs(connection: sqlite3.Connection, graph: KnowledgeGraph) -> dict[str, str]:
    """可引用的知识点：基线图谱 + 已接受的新点，ID 与名称都能对上。"""
    refs = {point.id: point.id for point in graph.knowledge_points}
    refs.update({point.name: point.id for point in graph.knowledge_points})
    rows = connection.execute("SELECT id, name FROM extra_knowledge_points").fetchall()
    for row in rows:
        point_id = str(row["id"])
        refs[point_id] = point_id
        refs[str(row["name"])] = point_id
    return refs


def _ensure_acyclic(
    connection: sqlite3.Connection, graph: KnowledgeGraph, source: str, target: str
) -> None:
    """在「基线节点 ∪ 已接受新点」与「基线边 ∪ 全部已接受边 ∪ 候选边」上验环。

    只用 id 与边判定，不伪造 KnowledgePointNode、也不把新点塞进 KnowledgeGraph
    （新点没有例题与三档练习题，过不了图谱校验）；成环回 422 中文提示。
    """
    nodes = {point.id for point in graph.knowledge_points}
    edges = {(edge.source, edge.target) for edge in graph.edges}
    for row in connection.execute("SELECT id FROM extra_knowledge_points"):
        nodes.add(str(row["id"]))
    for row in connection.execute("SELECT source, target FROM extra_graph_edges"):
        edge_source, edge_target = str(row["source"]), str(row["target"])
        nodes.update((edge_source, edge_target))
        edges.add((edge_source, edge_target))
    nodes.update((source, target))
    edges.add((source, target))
    if _has_cycle(nodes, edges):
        raise DraftNotApplicable("加这条先修边会形成先修环，请改方向或取消")


def _has_cycle(nodes: set[str], edges: set[tuple[str, str]]) -> bool:
    """有向图判环：DFS 三色标记；图谱规模很小，递归足够。"""
    adjacency: dict[str, list[str]] = {node: [] for node in nodes}
    for source, target in edges:
        adjacency.setdefault(source, []).append(target)
    visiting: set[str] = set()
    done: set[str] = set()

    def walk(node: str) -> bool:
        if node in visiting:
            return True
        if node in done:
            return False
        visiting.add(node)
        for nxt in adjacency.get(node, ()):
            if walk(nxt):
                return True
        visiting.remove(node)
        done.add(node)
        return False

    return any(walk(node) for node in adjacency)


def _baseline_graph() -> KnowledgeGraph:
    """审核时的图谱视角：基线 + 已接受边（记录模型引用与验环都用它）。"""
    return load_knowledge_graph()


def reject_draft(draft_id: int) -> tuple[int, str, str]:
    """拒绝一条草案（可重复决定），返回 (draft_id, status, reviewed_at)。

    已接受的草案不能改判拒绝：片段/边/映射已经各自入库，拒绝只会让草案状态与
    库里的事实分裂（回 409）；要纠正就重新上传、接受更正后的草案。
    """
    with closing(_connect()) as connection, connection:
        draft = _load_draft(connection, draft_id)
        if draft is None:
            raise UnknownDraft(f"草案 {draft_id} 不存在")
        if draft.status == "accepted":
            raise DraftAlreadyAccepted(
                "这条草案已经接受过，不能改判拒绝；如需纠错请重新上传并接受更正后的草案"
            )
        reviewed_at = system_log.now_iso()
        connection.execute(
            "UPDATE corpus_drafts SET status = 'rejected', reviewed_at = ? WHERE id = ?",
            (reviewed_at, draft_id),
        )
    return draft_id, "rejected", reviewed_at


def fragments(point_id: str | None = None) -> list[Fragment]:
    """已入库片段，可按知识点过滤；每个片段附它映射到的全部知识点。"""
    query = (
        "SELECT f.id, f.upload_id, f.title, f.text, f.created_at, l.knowledge_point_id "
        "FROM corpus_fragments f "
        "LEFT JOIN knowledge_fragment_links l ON l.fragment_id = f.id"
    )
    params: tuple[str, ...] = ()
    if point_id is not None:
        query += " WHERE l.knowledge_point_id = ?"
        params = (point_id,)
    query += " ORDER BY f.id"
    with closing(_connect()) as connection:
        rows = connection.execute(query, params).fetchall()

    ordered: dict[int, Fragment] = {}
    links: dict[int, list[str]] = {}
    for row in rows:
        fragment_id = int(row["id"])
        if fragment_id not in ordered:
            ordered[fragment_id] = Fragment(
                id=fragment_id,
                upload_id=int(row["upload_id"]),
                title=str(row["title"]),
                text=str(row["text"]),
                created_at=str(row["created_at"]),
                knowledge_point_ids=[],
            )
            links[fragment_id] = []
        linked = row["knowledge_point_id"]
        if linked is not None:
            links[fragment_id].append(str(linked))
    return [
        Fragment(
            id=fragment.id,
            upload_id=fragment.upload_id,
            title=fragment.title,
            text=fragment.text,
            created_at=fragment.created_at,
            knowledge_point_ids=links[fragment.id],
        )
        for fragment in ordered.values()
    ]


def summary() -> dict[str, object]:
    """语料构建的计数快照（指导者总览与测试用）。"""
    with closing(_connect()) as connection:

        def count(sql: str) -> int:
            row = connection.execute(sql).fetchone()
            return 0 if row is None else int(row[0])

        return {
            "uploads": count("SELECT COUNT(*) FROM corpus_uploads"),
            "drafts": {
                "pending": count("SELECT COUNT(*) FROM corpus_drafts WHERE status = 'pending'"),
                "accepted": count("SELECT COUNT(*) FROM corpus_drafts WHERE status = 'accepted'"),
                "rejected": count("SELECT COUNT(*) FROM corpus_drafts WHERE status = 'rejected'"),
            },
            "fragments": count("SELECT COUNT(*) FROM corpus_fragments"),
            "mappings": count("SELECT COUNT(*) FROM knowledge_fragment_links"),
            "extra_knowledge_points": count("SELECT COUNT(*) FROM extra_knowledge_points"),
            "extra_graph_edges": count("SELECT COUNT(*) FROM extra_graph_edges"),
        }


def _connect() -> sqlite3.Connection:
    """语料读写用独立连接：审核与上传不占业务请求的长事务。"""
    return connect()
