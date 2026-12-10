"""领域模型，用语见 GLOSSARY.md。"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel


class Difficulty(StrEnum):
    """难度档：知识点内的低/中/高三档，档位越高题越难。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    def harder(self) -> Difficulty:
        """升一档；已是最难就封顶。"""
        return Difficulty.MEDIUM if self is Difficulty.LOW else Difficulty.HIGH

    def easier(self) -> Difficulty:
        """降一档；已是最易就封底。"""
        return Difficulty.MEDIUM if self is Difficulty.HIGH else Difficulty.LOW


class KnowledgePoint(BaseModel):
    """知识点：可教学、可测验的最小知识单元。"""

    id: str
    name: str


class Question(BaseModel):
    """练习题（含答案，只在后端流转）。

    ``degraded`` 表示这道题出自降级路径（例题程序化变形），不是 LLM 生成；
    它跟着出题位的缓存一起走，界面据此说明「这是备用题」，而非假装一切正常。
    """

    id: str
    knowledge_point: KnowledgePoint
    stem: str
    answer: int
    difficulty: Difficulty
    degraded: bool = False
    solution: str = ""

    def is_correct(self, submitted: str) -> bool:
        """程序判分：作答是整数且与答案相等才算对；填不了的输入算错，不算服务器错误。"""
        try:
            return int(submitted) == self.answer
        except ValueError:
            return False


class AnswerRecord(BaseModel):
    """答题记录：题目快照、作答、对错、难度、时间，按匿名学习者 ID 归属。"""

    learner_id: str
    question_id: str
    question_stem: str
    knowledge_point: KnowledgePoint
    difficulty: Difficulty
    answer: str
    correct: bool
    answered_at: str
