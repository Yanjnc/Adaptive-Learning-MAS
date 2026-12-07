"""内容骨架。工单 01 只有一个硬编码知识点和一道硬编码练习题，02 起替换为知识图谱 JSON。"""

from app.models import KnowledgePoint, Question

PRACTICE_QUESTION = Question(
    id="add-within-10-1",
    knowledge_point=KnowledgePoint(id="add-within-10", name="10以内加法"),
    stem="3 + 4 = ?",
    answer=7,
)
