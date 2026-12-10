"""内容骨架：从 JSON 加载人工整理的“20以内加减法”知识图谱与例题。

每个知识点按低/中/高三档各配一道硬编码练习题：本票只用它们验证升降档机制跑得通，
题面难度尚未逐档校准——按难度档生成变式题是工单 06 的事，那时档位才真正对应题面难度。

#8 B 起，加载时在基线 JSON 上合并 ``extra_graph_edges``（两端都在基线里才合），
再走同一套 ``parse_graph`` 校验：坏边让应用启动失败，成环等合并失败则记一行
系统日志并回退到基线图。图谱扩展只加边，不加没有练习题的点——新知识点只登记
在 ``extra_knowledge_points``，等补齐例题与三档练习题后再进图谱。

不做缓存：图谱只有十几个点，每次重读 JSON 与几行边代价可忽略；审核接受一条
边后 ``GET /api/knowledge-graph`` 立刻就能看到它，无需重启。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from app import system_log
from app.db import connect
from app.graph import ContentError, KnowledgeGraph, parse_graph

GRAPH_PATH = Path(__file__).resolve().parent / "data" / "knowledge_graph.json"


def load_knowledge_graph() -> KnowledgeGraph:
    """加载基线图谱并合并已接受的扩展边；坏数据让调用方拿到明确错误。"""
    payload: Any = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
    baseline = parse_graph(payload)
    added = _extra_edges(baseline)
    if not added:
        return baseline

    raw_edges = payload.get("edges") if isinstance(payload, dict) else None
    if not isinstance(raw_edges, list):
        raw_edges = []
    merged = {**payload, "edges": [*raw_edges, *added]}
    try:
        return parse_graph(merged)
    except ContentError as exc:
        system_log.log_event(
            "warning",
            "graph_merged_failed",
            "图谱扩展边合并失败，已回退到基线图谱",
            detail=str(exc)[:500],
            source="content",
        )
        return baseline


def invalidate_graph_cache() -> None:
    """图谱缓存失效入口（契约 design §4.B 要求提供）。

    本实现刻意不缓存：``load_knowledge_graph`` 每次重读基线 JSON 与扩展边，
    接受边后 ``coordinator.reload_graph`` 重建自己的快照即可立即生效。
    因而这里没有缓存可失效，保留空操作只为契约接口完整——将来若加缓存，
    只需在这里清掉它，调用方无需改动。
    """


def _extra_edges(baseline: KnowledgeGraph) -> list[dict[str, str]]:
    """读出可合并的扩展边：两端都在基线图谱里、不是自环、不与基线重复。"""
    known = {point.id for point in baseline.knowledge_points}
    existing = {(edge.source, edge.target) for edge in baseline.edges}
    rows = _extra_edge_rows()
    added: list[dict[str, str]] = []
    for source, target in rows:
        if source not in known or target not in known or source == target:
            continue
        if (source, target) in existing:
            continue
        added.append({"source": source, "target": target})
    return added


def _extra_edge_rows() -> list[tuple[str, str]]:
    """读扩展边表；表还没建或库打不开时当作没有扩展（内容加载不能因此起不来）。"""
    try:
        with closing(connect()) as connection:
            rows = connection.execute("SELECT source, target FROM extra_graph_edges").fetchall()
    except sqlite3.Error:
        return []
    return [(str(row["source"]), str(row["target"])) for row in rows]
