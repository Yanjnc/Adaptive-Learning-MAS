"""内容骨架：从 JSON 加载人工整理的“20以内加减法”知识图谱与例题。

每个知识点按低/中/高三档各配一道硬编码练习题：本票只用它们验证升降档机制跑得通，
题面难度尚未逐档校准——按难度档生成变式题是工单 06 的事，那时档位才真正对应题面难度。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.graph import KnowledgeGraph, parse_graph

GRAPH_PATH = Path(__file__).resolve().parent / "data" / "knowledge_graph.json"


@lru_cache(maxsize=1)
def load_knowledge_graph() -> KnowledgeGraph:
    """加载时即做结构校验；坏数据让应用启动失败，不把不可信内容交给学习者。"""
    return parse_graph(json.loads(GRAPH_PATH.read_text(encoding="utf-8")))
