"""学习循环端点：图谱内容、例题、取题、作答、进度与答题记录。

作答后由学情分析按滑动窗口正确率更新掌握度（03 纯增量接入），
推进仍按图谱固定顺序，自适应选点留待 04。
"""

from fastapi import APIRouter, Header

from app.content import load_knowledge_graph
from app.graph import (
    KnowledgeGraph,
    KnowledgePointNode,
    knowledge_point_order,
    select_knowledge_point,
)
from app.mastery import mastery_for_learner, update_mastery
from app.progress import Progress, get_progress, save_progress
from app.records import records_for_learner, save_answer
from app.schemas import (
    AnswerIn,
    AnswerRecordOut,
    CurrentExampleOut,
    FeedbackOut,
    GraphEdgeOut,
    GraphExampleOut,
    GraphKnowledgePointOut,
    KnowledgeGraphOut,
    KnowledgePointOut,
    MasteryOut,
    ProgressOut,
    QuestionOut,
)

router = APIRouter(prefix="/api")

QUESTIONS_PER_POINT = 2


def _current_point(graph: KnowledgeGraph, progress: Progress) -> KnowledgePointNode:
    """按固定顺序取学习者当前知识点；全部练完后停在最后一个。"""
    order = knowledge_point_order(graph)
    index = min(progress.position, len(order) - 1)
    completed = frozenset(order[:index])
    point = select_knowledge_point(graph, completed)
    assert point is not None  # index 始终小于 order 长度
    return point


@router.get("/knowledge-graph", response_model=KnowledgeGraphOut)
def get_knowledge_graph() -> KnowledgeGraphOut:
    """公共内容：人工整理的知识图谱（知识点、先修边、例题）。"""
    graph = load_knowledge_graph()
    return KnowledgeGraphOut(
        knowledge_points=[
            GraphKnowledgePointOut(
                id=point.id,
                name=point.name,
                example=GraphExampleOut(
                    stem=point.example.stem,
                    explanation=point.example.explanation,
                ),
            )
            for point in graph.knowledge_points
        ],
        edges=[GraphEdgeOut(source=edge.source, target=edge.target) for edge in graph.edges],
    )


@router.get("/example", response_model=CurrentExampleOut)
def get_example(learner_id: str = Header(alias="X-Learner-Id")) -> CurrentExampleOut:
    """练习前先看当前知识点的例题讲解。"""
    point = _current_point(load_knowledge_graph(), get_progress(learner_id))
    return CurrentExampleOut(
        knowledge_point=KnowledgePointOut(id=point.id, name=point.name),
        stem=point.example.stem,
        explanation=point.example.explanation,
    )


@router.get("/question", response_model=QuestionOut)
def get_question(learner_id: str = Header(alias="X-Learner-Id")) -> QuestionOut:
    """当前知识点的练习题。"""
    graph = load_knowledge_graph()
    progress = get_progress(learner_id)
    question = _current_point(graph, progress).question_at(progress.answered_count)
    return QuestionOut.from_question(question)


@router.post("/answers", response_model=FeedbackOut)
def submit_answer(
    submission: AnswerIn,
    learner_id: str = Header(alias="X-Learner-Id"),
) -> FeedbackOut:
    """提交作答，立即返回对错；练满 N 题后沿图谱推进到下一个知识点。"""
    graph = load_knowledge_graph()
    progress = get_progress(learner_id)
    question = _current_point(graph, progress).question_at(progress.answered_count)
    correct = question.is_correct(submission.answer)
    save_answer(learner_id, question, submission.answer, correct)
    update_mastery(learner_id, question.knowledge_point.id)

    answered = progress.answered_count + 1
    if answered >= QUESTIONS_PER_POINT:
        save_progress(
            Progress(learner_id=learner_id, position=progress.position + 1, answered_count=0)
        )
    else:
        save_progress(
            Progress(learner_id=learner_id, position=progress.position, answered_count=answered)
        )
    return FeedbackOut(correct=correct)


@router.get("/progress", response_model=ProgressOut)
def get_current_progress(
    learner_id: str = Header(alias="X-Learner-Id"),
) -> ProgressOut:
    """当前在图谱上的位置与各知识点掌握度；凭匿名 ID 重开即可回到这里。"""
    graph = load_knowledge_graph()
    progress = get_progress(learner_id)
    order = knowledge_point_order(graph)
    point = _current_point(graph, progress)
    mastery = mastery_for_learner(learner_id)
    return ProgressOut(
        knowledge_point=KnowledgePointOut(id=point.id, name=point.name),
        position=min(progress.position, len(order)),
        total_points=len(order),
        answered_at_current=progress.answered_count,
        questions_per_point=QUESTIONS_PER_POINT,
        completed=progress.position >= len(order),
        mastery=[
            MasteryOut(
                knowledge_point=KnowledgePointOut(id=point.id, name=point.name),
                mastery=mastery.get(point.id),
            )
            for point in graph.knowledge_points
        ],
    )


@router.get("/answers", response_model=list[AnswerRecordOut])
def get_answers(
    learner_id: str = Header(alias="X-Learner-Id"),
) -> list[AnswerRecordOut]:
    """当前匿名学习者的答题记录，按提交顺序。"""
    return [AnswerRecordOut.from_record(record) for record in records_for_learner(learner_id)]
