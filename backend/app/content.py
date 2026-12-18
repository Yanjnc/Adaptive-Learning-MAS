"""内容骨架：从 JSON 加载人工整理的基线知识图谱，再合并已接受的新知识点与扩展边。

每个知识点按低/中/高三档配练习题；基线 JSON 仍是人工整理的内容骨架，不在运行时改写。
#8 B 起，加载时在基线 JSON 上合并 ``extra_graph_edges``；课本导入闭环起，还会合并
``extra_point_packages`` 里已接受的新知识点题包（含例题、三档题与数值档），再走
同一套 ``parse_graph`` 校验：坏数据让应用启动失败，扩展合并失败则记一行系统日志并
回退到基线图谱。新知识点未补齐并接受题包前只登记在 ``extra_knowledge_points``，
不会进入图谱与学习循环。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, cast

from app import system_log
from app.db import connect
from app.graph import ContentError, KnowledgeGraph, parse_graph

GRAPH_PATH = Path(__file__).resolve().parent / "data" / "knowledge_graph.json"


def load_knowledge_graph() -> KnowledgeGraph:
    """加载基线图谱并合并已接受的扩展题包与扩展边；坏基线让调用方拿到明确错误。"""
    payload: Any = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
    baseline = parse_graph(payload)
    packages = _accepted_packages()
    edges = _extra_edge_rows()
    if not packages and not edges:
        return baseline

    merged = _merge_payload(payload, packages, edges)
    try:
        return parse_graph(merged)
    except ContentError as exc:
        system_log.log_event(
            "warning",
            "graph_merged_failed",
            "图谱扩展合并失败，已回退到基线图谱",
            detail=str(exc)[:500],
            source="content",
        )
        return baseline


def validate_extra_package(point_id: str, name: str, package: dict[str, Any]) -> None:
    """校验「加入这个已接受题包后」的整张图谱仍合法；不合法抛 ``ContentError``。"""
    payload: Any = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
    others = [item for item in _accepted_packages() if item[0] != point_id]
    merged = _merge_payload(payload, [*others, (point_id, name, package)], _extra_edge_rows())
    parse_graph(merged)


def invalidate_graph_cache() -> None:
    """图谱缓存失效入口（契约 design §4.B 要求提供）。

    本实现刻意不缓存：``load_knowledge_graph`` 每次重读基线 JSON 与扩展数据，
    接受边或题包后 ``coordinator.reload_graph`` 重建自己的快照即可立即生效。
    因而这里没有缓存可失效，保留空操作只为契约接口完整——将来若加缓存，
    只需在这里清掉它，调用方无需改动。
    """


def _merge_payload(
    payload: Any,
    packages: list[tuple[str, str, dict[str, Any]]],
    edges: list[tuple[str, str]],
) -> dict[str, Any]:
    """把基线 JSON、已接受题包与扩展边合并成一份待校验的图谱载荷。"""
    if not isinstance(payload, dict):
        raise ContentError("知识图谱基线不是 JSON 对象")
    base = cast(dict[str, Any], payload)
    raw_points = base.get("knowledge_points")
    raw_edges = base.get("edges")
    points: list[Any] = list(raw_points) if isinstance(raw_points, list) else []
    merged_edges: list[Any] = list(raw_edges) if isinstance(raw_edges, list) else []

    known: set[str] = {
        str(point.get("id")) for point in points if isinstance(point, dict) and "id" in point
    }
    for point_id, name, package in packages:
        if point_id in known:
            continue
        points.append(
            {
                "id": point_id,
                "name": name,
                "example": package.get("example"),
                "questions": package.get("questions"),
                "difficulty_bands": package.get("difficulty_bands"),
            }
        )
        known.add(point_id)

    existing: set[tuple[str, str]] = set()
    for edge in merged_edges:
        if isinstance(edge, dict) and "source" in edge and "target" in edge:
            existing.add((str(edge["source"]), str(edge["target"])))
    for source, target in edges:
        if source not in known or target not in known or source == target:
            continue
        if (source, target) in existing:
            continue
        merged_edges.append({"source": source, "target": target})
        existing.add((source, target))

    return {**base, "knowledge_points": points, "edges": merged_edges}


def _accepted_packages() -> list[tuple[str, str, dict[str, Any]]]:
    """读出已接受的新知识点题包；表还没建或库打不开时当作没有扩展。"""
    try:
        with closing(connect()) as connection:
            rows = connection.execute(
                "SELECT p.knowledge_point_id, k.name, p.payload "
                "FROM extra_point_packages p "
                "JOIN extra_knowledge_points k ON k.id = p.knowledge_point_id "
                "WHERE p.status = 'accepted' "
                "ORDER BY k.created_at, k.id"
            ).fetchall()
    except sqlite3.Error:
        return []

    packages: list[tuple[str, str, dict[str, Any]]] = []
    for row in rows:
        try:
            payload: Any = json.loads(str(row["payload"]))
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            packages.append(
                (
                    str(row["knowledge_point_id"]),
                    str(row["name"]),
                    cast(dict[str, Any], payload),
                )
            )
    return packages


def _extra_edge_rows() -> list[tuple[str, str]]:
    """读扩展边表；表还没建或库打不开时当作没有扩展（内容加载不能因此起不来）。"""
    try:
        with closing(connect()) as connection:
            rows = connection.execute("SELECT source, target FROM extra_graph_edges").fetchall()
    except sqlite3.Error:
        return []
    return [(str(row["source"]), str(row["target"])) for row in rows]
