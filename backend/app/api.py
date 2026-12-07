"""学习循环端点。工单 01 只有取题、提交作答与记录查询；后续工单在此收敛 Tutor 提问等端点。"""

from fastapi import APIRouter, Header

from app.content import PRACTICE_QUESTION
from app.records import records_for_learner, save_answer
from app.schemas import AnswerIn, AnswerRecordOut, FeedbackOut, QuestionOut

router = APIRouter(prefix="/api")


@router.get("/question", response_model=QuestionOut)
def get_question(learner_id: str = Header(alias="X-Learner-Id")) -> QuestionOut:
    """当前练习题。"""
    return QuestionOut.from_question(PRACTICE_QUESTION)


@router.post("/answers", response_model=FeedbackOut)
def submit_answer(
    submission: AnswerIn,
    learner_id: str = Header(alias="X-Learner-Id"),
) -> FeedbackOut:
    """提交作答，立即返回对错，并把答题记录落到 SQLite。"""
    correct = PRACTICE_QUESTION.is_correct(submission.answer)
    save_answer(learner_id, PRACTICE_QUESTION, submission.answer, correct)
    return FeedbackOut(correct=correct)


@router.get("/answers", response_model=list[AnswerRecordOut])
def get_answers(
    learner_id: str = Header(alias="X-Learner-Id"),
) -> list[AnswerRecordOut]:
    """当前匿名学习者的答题记录，按提交顺序。"""
    return [AnswerRecordOut.from_record(record) for record in records_for_learner(learner_id)]
