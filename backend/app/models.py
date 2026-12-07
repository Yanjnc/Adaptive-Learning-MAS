"""领域模型，用语见 GLOSSARY.md。"""

from pydantic import BaseModel


class KnowledgePoint(BaseModel):
    """知识点：可教学、可测验的最小知识单元。"""

    id: str
    name: str


class Question(BaseModel):
    """练习题（含答案，只在后端流转）。"""

    id: str
    knowledge_point: KnowledgePoint
    stem: str
    answer: int

    def is_correct(self, submitted: str) -> bool:
        """程序判分：作答是整数且与答案相等才算对；填不了的输入算错，不算服务器错误。"""
        try:
            return int(submitted) == self.answer
        except ValueError:
            return False


class AnswerRecord(BaseModel):
    """答题记录：题目快照、作答、对错、时间，按匿名学习者 ID 归属。"""

    id: int
    learner_id: str
    question_id: str
    question_stem: str
    knowledge_point: KnowledgePoint
    answer: str
    correct: bool
    answered_at: str
