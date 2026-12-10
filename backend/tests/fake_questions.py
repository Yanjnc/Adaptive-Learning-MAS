"""测试用假 provider：出题按档位返回参考题变式，答疑按引导模板回复。

它不联网、结果确定，并且**一定返回能过校验门的题**（否则测试会因 503 失败）。
每次响应都把「题面 → 正确答案」记进 ``answers``，供 ``Learner`` 在 HTTP 缝隙
上作答：答案只来自假 provider 的响应，不再读硬编码题库。

答疑请求按 ``角色: Tutor`` 标记分流：返回一句引导语，绝不直接说答案，于是
``conftest`` 的通用夹具也能覆盖 Tutor 端点。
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
_STEM = re.compile(r"^题目: (.+)$", re.MULTILINE)
_TUTOR = "角色: Tutor"

_SIMPLE_ADDITION = re.compile(r"^(\d+) \+ (\d+) = \?$")
_UNKNOWN_ON_LEFT = re.compile(r"^\? \+ (\d+) = (\d+)$")
_UNKNOWN_ON_RIGHT = re.compile(r"^(\d+) \+ \? = (\d+)$")
_FULL_WIDTH = str.maketrans(
    {"＋": "+", "－": "-", "−": "-", "＝": "=", "？": "?", "，": ",", "　": " "}
)
_TOKEN = re.compile(r"\d+|[+\-?]")


class ReferenceVariantProvider(LLMProvider):
    """按出题提示返回参考题的变式，并记下每次调用与题面答案。"""

    def __init__(self, graph: KnowledgeGraph | None = None) -> None:
        self._graph = graph if graph is not None else load_knowledge_graph()
        self._points = {point.id: point for point in self._graph.knowledge_points}
        self.calls: list[LLMRequest] = []
        self.answers: dict[str, int] = {}

    @property
    def provider_name(self) -> str:
        """轨迹埋点的 provider 字段（#13）：测试替身如实叫 scripted。"""
        return "scripted"

    def complete(self, request: LLMRequest) -> str:
        self.calls.append(request)
        if _TUTOR in request.user:
            return self._tutor_reply(request.user)
        point = self._point_from(request.user)
        difficulty = self._difficulty_from(request.user)
        reference = point.question_at(difficulty, 0)
        stem = _variant(reference.stem)
        self.answers[stem] = reference.answer
        return json.dumps(
            {"stem": stem, "answer": reference.answer, "solution": _solution_for(stem)},
            ensure_ascii=False,
        )

    def _tutor_reply(self, prompt: str) -> str:
        """引导模板：只指向题目与例题、问一个小问题，不说答案。"""
        stem = _STEM.search(prompt)
        assert stem is not None, f"答疑提示里缺少题目标记: {prompt!r}"
        return f"我们一步一步来：先看看这道题 {stem.group(1)}，你觉得第一步该先算什么？"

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


def _solution_for(stem: str) -> str:
    """给假 provider 出的题生成一段能过校验门的确定性解题步骤。

    与生产无关的一小段算术：把每道等式左式逐步写成「累计值 运算 项 = 新值」，
    于是「答对即公布」在测试里也有真实步骤可断言，而不是拿一句占位文字蒙混。
    """
    steps: list[str] = []
    for part in _normalise(stem).split(","):
        steps.extend(_part_steps(part.strip()))
    return "，".join(steps)


def _part_steps(part: str) -> list[str]:
    left, right = part.split("=")
    left, right = left.strip(), right.strip()
    if "?" in left and right.isdigit():
        return _unknown_steps(left, int(right))
    return _chain_steps(left)


def _chain_steps(left: str) -> list[str]:
    tokens = _tokens(left)
    steps: list[str] = []
    value = int(tokens[0])
    index = 1
    while index < len(tokens):
        operator = tokens[index]
        operand = int(tokens[index + 1])
        result = value + operand if operator == "+" else value - operand
        steps.append(f"{value} {operator} {operand} = {result}")
        value = result
        index += 2
    return steps


def _unknown_steps(left: str, total: int) -> list[str]:
    known = next(int(token) for token in _tokens(left) if token.isdigit())
    return [f"{total} - {known} = {total - known}"]


def _tokens(expression: str) -> list[str]:
    compact = "".join(expression.split())
    tokens = _TOKEN.findall(compact)
    assert "".join(tokens) == compact, f"表达式无法解析: {expression!r}"
    return tokens


def _normalise(text: str) -> str:
    return text.translate(_FULL_WIDTH)
