"""难度档：知识点内的低/中/高三档，随学习者表现升降（spec 难度自适应）。

档位不单独落库：和掌握度一样，每次都由答题记录重新推演。于是中断后回来，
难度档自然与历史表现一致，不会出现「记录说答错过、档位却还停在高档」。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.config import AppConfig
from app.models import AnswerRecord, Difficulty


@dataclass(frozen=True)
class PracticeSlot:
    """练习阶段的出题位：当前难度档，以及这一档上已经出过几题。"""

    difficulty: Difficulty
    served: int


def practice_slot(answers: Sequence[AnswerRecord], config: AppConfig) -> PracticeSlot:
    """从某知识点的答题记录推出该出哪一档、档内第几题。"""
    difficulty = difficulty_after([answer.correct for answer in answers], config)
    served = sum(1 for answer in answers if answer.difficulty is difficulty)
    return PracticeSlot(difficulty=difficulty, served=served)


def difficulty_after(results: Sequence[bool], config: AppConfig) -> Difficulty:
    """从某个知识点的对错序列推出当前难度档。

    中档起步，连对够 ``correct_streak_to_raise_difficulty`` 题升一档、答错够
    ``wrong_streak_to_lower_difficulty`` 题降一档，档位封顶封底。升档后连对
    计数重新开始，读作「每连续答对 N 题升一档」。
    """
    difficulty = Difficulty.MEDIUM
    correct_streak = 0
    wrong_streak = 0

    for correct in results:
        if correct:
            correct_streak += 1
            wrong_streak = 0
        else:
            wrong_streak += 1
            correct_streak = 0

        if correct_streak >= config.correct_streak_to_raise_difficulty:
            difficulty = difficulty.harder()
            correct_streak = 0
        elif wrong_streak >= config.wrong_streak_to_lower_difficulty:
            difficulty = difficulty.easier()
            wrong_streak = 0

    return difficulty
