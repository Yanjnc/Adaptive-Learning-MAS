"""测试用假出题 provider：按提示里的知识点与档位返回该档参考题的保守变式。

它不联网、结果确定，并且**一定返回能过校验门的题**（否则测试会因 503 失败）。
每次响应都把「题面 → 正确答案」记进 ``answers``，供 ``Learner`` 在 HTTP 缝隙
上作答：答案只来自假 provider 的响应，不再读硬编码题库。
"""

from __future__ import annotations

import json
import re

from app.content import load_knowledge_graph
from app.graph import KnowledgeGraph, KnowledgePointNode
from app.models import Difficulty
from app.providers import LLMProvider, LLMRequest

_POINT = re.compile(r"^知识点: (.+)$", re.MULTILINE)
_DIFFICULTY = re.compile(r"^难度: (.+)$", re.MULTILINE)

_SIMPLE_ADDITION = re.compile(r"^(\d+) \+ (\d+) = \?$")
_UNKNOWN_ON_LEFT = re.compile(r"^\? \+ (\d+) = (\d+)$")
_UNKNOWN_ON_RIGHT = re.compile(r"^(\d+) \+ \? = (\d+)$")


class ReferenceVariantProvider(LLMProvider):
    """按出题提示返回参考题的变式，并记下每次调用与题面答案。"""

    def __init__(self, graph: KnowledgeGraph | None = None) -> None:
        self._graph = graph if graph is not None else load_knowledge_graph()
        self._points = {point.id: point for point in self._graph.knowledge_points}
        self.calls: list[LLMRequest] = []
        self.answers: dict[str, int] = {}

    def complete(self, request: LLMRequest) -> str:
        self.calls.append(request)
        point = self._point_from(request.user)
        difficulty = self._difficulty_from(request.user)
        reference = point.question_at(difficulty, 0)
        stem = _variant(reference.stem)
        self.answers[stem] = reference.answer
        return json.dumps({"stem": stem, "answer": reference.answer}, ensure_ascii=False)

    def answer_for(self, stem: str) -> int:
        """某道已呈现题面的正确答案；题面必须来自本 provider 的响应。"""
        return self.answers[stem]

    def _point_from(self, prompt: str) -> KnowledgePointNode:
        match = _POINT.search(prompt)
        assert match is not None, f"提示里缺少知识点标记: {prompt!r}"
        return self._points[match.group(1).strip()]

    def _difficulty_from(self, prompt: str) -> Difficulty:
        match = _DIFFICULTY.search(prompt)
        assert match is not None, f"提示里缺少难度标记: {prompt!r}"
        return Difficulty(match.group(1).strip())


def _variant(stem: str) -> str:
    """在不改变答案的前提下做保守变形：交换加法项，或交换未知数位置。

    关系题、减法、三项混合题原样返回——参考题本身已通过该档校验门。
    """
    match = _SIMPLE_ADDITION.fullmatch(stem)
    if match is not None:
        left, right = match.groups()
        return f"{right} + {left} = ?"

    match = _UNKNOWN_ON_LEFT.fullmatch(stem)
    if match is not None:
        known, total = match.groups()
        return f"{known} + ? = {total}"

    match = _UNKNOWN_ON_RIGHT.fullmatch(stem)
    if match is not None:
        known, total = match.groups()
        return f"? + {known} = {total}"

    return stem
