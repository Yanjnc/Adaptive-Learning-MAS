"""离线评估用假 provider：不出网，按提示标记确定性扮演出题与模拟学生。

只供离线模拟学生评估与测试使用，不进入生产运行时装配。两个角色靠
``LLMRequest.agent`` 分流：

- ``question_gen``：按知识点/难度从图谱取例题，用降级出题同款程序化变形
  生成一道过校验门的题；不同调用轮次换题，保证评估中不只反复做同一道。
- ``simulated_student``：读取提示里的水平、错误模式、作答序号、种子与题目，
  按 ``SimulatedStudent`` 的同一套语义给出整数作答（含故意答错）。
"""

from __future__ import annotations

import json
import random
import re

from app.content import load_knowledge_graph
from app.graph import KnowledgeGraph, KnowledgePointNode
from app.models import Difficulty
from app.providers import LLMProvider, LLMProviderError, LLMRequest
from app.question_fallback import fallback_draft
from app.question_validation import QuestionInvalid, solve_stem
from app.simulated_student import ErrorPattern

_POINT = re.compile(r"^知识点: (.+)$", re.MULTILINE)
_DIFFICULTY = re.compile(r"^难度: (.+)$", re.MULTILINE)
_LEVEL = re.compile(r"^水平: (.+)$", re.MULTILINE)
_PATTERN = re.compile(r"^错误模式: (.+)$", re.MULTILINE)
_ATTEMPT = re.compile(r"^作答序号: (.+)$", re.MULTILINE)
_SEED = re.compile(r"^随机种子: (.+)$", re.MULTILINE)
_STEM = re.compile(r"^题目: (.+)$", re.MULTILINE)

_DIFFICULTY_OFFSET = {
    Difficulty.LOW: 0.1,
    Difficulty.MEDIUM: 0.0,
    Difficulty.HIGH: -0.1,
}


class OfflineProvider(LLMProvider):
    """离线评估 provider：实现出题与模拟学生两类请求，结果可复现。"""

    def __init__(self, graph: KnowledgeGraph | None = None) -> None:
        self._graph = graph
        self._points: dict[str, KnowledgePointNode] | None = None
        self._question_slots: dict[tuple[str, Difficulty], int] = {}

    @property
    def provider_name(self) -> str:
        return "offline"

    def complete(self, request: LLMRequest) -> str:
        if request.agent == "simulated_student":
            return self._student_answer(request.user)
        if request.agent == "question_gen":
            return self._question_draft(request.user)
        raise LLMProviderError(f"离线 provider 不支持该智能体: {request.agent}")

    def _question_draft(self, prompt: str) -> str:
        point = self._point_from(prompt)
        difficulty = self._difficulty_from(prompt)
        key = (point.id, difficulty)
        slot = self._question_slots.get(key, 0)
        self._question_slots[key] = slot + 1
        draft = fallback_draft(point, difficulty, slot)
        return json.dumps(
            {"stem": draft.stem, "answer": draft.answer, "solution": draft.solution},
            ensure_ascii=False,
        )

    def _student_answer(self, prompt: str) -> str:
        stem = _marker(_STEM, prompt, "题目")
        difficulty = Difficulty(_marker(_DIFFICULTY, prompt, "难度"))
        level = float(_marker(_LEVEL, prompt, "水平"))
        pattern = ErrorPattern(_marker(_PATTERN, prompt, "错误模式"))
        attempt = int(_marker(_ATTEMPT, prompt, "作答序号"))
        seed = _marker(_SEED, prompt, "随机种子")

        try:
            correct_answer = solve_stem(stem)
        except QuestionInvalid:
            return "0"

        correct = self._is_correct(level, pattern, attempt, seed, difficulty)
        return str(correct_answer if correct else correct_answer + 1)

    def _is_correct(
        self,
        level: float,
        pattern: ErrorPattern,
        attempt: int,
        seed: str,
        difficulty: Difficulty,
    ) -> bool:
        if pattern is ErrorPattern.NONE:
            return True
        if pattern is ErrorPattern.ALWAYS_WRONG:
            return False
        if pattern is ErrorPattern.PERIODIC:
            if level >= 1.0:
                return True
            interval = max(1, round(1 / max(1.0 - level, 0.05)))
            return (attempt + 1) % interval != 0
        probability = min(1.0, max(0.0, level + _DIFFICULTY_OFFSET[difficulty]))
        rng = random.Random(f"{seed}:{attempt}")
        return rng.random() < probability

    def _point_from(self, prompt: str) -> KnowledgePointNode:
        point_id = _marker(_POINT, prompt, "知识点")
        points = self._knowledge_points()
        point = points.get(point_id)
        if point is None:
            raise LLMProviderError(f"离线 provider 找不到知识点: {point_id}")
        return point

    def _knowledge_points(self) -> dict[str, KnowledgePointNode]:
        if self._points is None:
            graph = self._graph if self._graph is not None else load_knowledge_graph()
            self._points = {point.id: point for point in graph.knowledge_points}
        return self._points

    def _difficulty_from(self, prompt: str) -> Difficulty:
        return Difficulty(_marker(_DIFFICULTY, prompt, "难度"))


def _marker(pattern: re.Pattern[str], prompt: str, label: str) -> str:
    match = pattern.search(prompt)
    if match is None:
        raise LLMProviderError(f"离线 provider 的提示缺少标记: {label}")
    return match.group(1).strip()
