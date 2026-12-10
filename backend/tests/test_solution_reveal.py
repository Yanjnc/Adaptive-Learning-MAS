"""解题步骤公布的 HTTP 契约（#12，spec 实现决策 19）。

答对即公布完整步骤；答错只给对错、不泄露答案，学习者主动「看步骤」才按题
取回——且只有已经作答过这道题的本人能取回。步骤与答案自洽不靠肉眼，用与
出题同一道校验门 ``validate_solution`` 断言；校验门本身的坏输入/正当代价见
``test_question_validation``，那里的期望值是写死的数字，不拿被测函数当 oracle。
全部经 HTTP 缝隙驱动，LLM 由脚本化假 provider 提供，不联网。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from independent_answers import solve_stem

from app.db import ensure_schema
from app.generated import get_generated
from app.main import create_app
from app.models import Difficulty
from app.providers import LLMTimeoutError
from app.providers.fake import ScriptedProvider
from app.question_validation import validate_solution

HEADERS = {"X-Learner-Id": "learner-a"}
OTHER_HEADERS = {"X-Learner-Id": "learner-b"}
QUESTION = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 7"}, ensure_ascii=False
)
# 答错后出题位推进，答疑定位当前题时会为新题位再出一题。
EASIER = json.dumps({"stem": "1 + 4 = ?", "answer": 5, "solution": "1 + 4 = 5"}, ensure_ascii=False)
# 题面与答案都合法，只有步骤与答案矛盾：校验门必须拒绝它，退回降级题。
CONTRADICTORY_SOLUTION = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 8"}, ensure_ascii=False
)
# 步骤只是把题面抄一遍（`?` 还在），没有任何推导：同样必须被拒。
RESTATING_SOLUTION = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = ?"}, ensure_ascii=False
)
# 推导自相矛盾：`? = 10 - 6 = 5` 算出的 5 与 answer=4 对不上。
CONTRADICTORY_DERIVATION = json.dumps(
    {"stem": "6 + ? = 10", "answer": 4, "solution": "? = 10 - 6 = 5"}, ensure_ascii=False
)
# Tutor 的引导模板：指向题目与例题、问一个小问题，既不说答案也不报步骤。
GUIDANCE = "先看看这道题 2 + 5 = ?，你觉得第一步该先算什么？"


def test_correct_answer_publishes_a_self_consistent_solution(db_path: Path) -> None:
    """答对即公布：判分响应直接带回步骤，不需要再点一次。"""
    provider = ScriptedProvider([QUESTION])

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()
        feedback = client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": "7"}
        ).json()

    assert feedback["correct"] is True
    assert feedback["solution"] == "2 + 5 = 7"
    # 用校验门重算步骤，断定它与答案自洽，而不是靠肉眼读字符串。
    validate_solution(question["stem"], 7, feedback["solution"])


def test_question_payload_never_contains_the_answer_or_solution(db_path: Path) -> None:
    """取题响应只有题面与元信息：未作答就暴露答案或步骤等于直接泄题。"""
    provider = ScriptedProvider([QUESTION])

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()

    assert set(question) == {"id", "knowledge_point", "stem", "difficulty", "degraded"}


def test_wrong_answer_hides_the_solution_until_the_learner_asks(db_path: Path) -> None:
    """答错默认只回对错；未作答时取步骤回 404，作答后才可取回，且步骤属于该题。"""
    provider = ScriptedProvider([QUESTION])

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()
        # 还没作答就想直接要步骤：拦住，防止绕过「先自己算」。
        locked = client.get(f"/api/questions/{question['id']}/solution", headers=HEADERS)
        feedback = client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": "8"}
        ).json()
        # 别的学习者即使知道题号也取不到（只有作答过这道题的本人可以）。
        other = client.get(f"/api/questions/{question['id']}/solution", headers=OTHER_HEADERS)
        revealed = client.get(f"/api/questions/{question['id']}/solution", headers=HEADERS)

    assert locked.status_code == 404
    assert feedback == {"correct": False}  # 判分响应里没有 solution/答案
    assert "solution" not in feedback
    assert other.status_code == 404
    assert revealed.status_code == 200
    assert revealed.json() == {"solution": "2 + 5 = 7"}
    validate_solution(question["stem"], 7, revealed.json()["solution"])


def test_unknown_question_solution_is_404(db_path: Path) -> None:
    """题号在库里不存在：回 404「找不到这道题」，不拿当前题凑数。"""
    provider = ScriptedProvider([QUESTION])

    with TestClient(create_app(provider=provider)) as client:
        response = client.get("/api/questions/gen:add-within-10:high:99/solution", headers=HEADERS)

    assert response.status_code == 404
    assert response.json() == {"detail": "找不到这道题"}


def test_contradictory_solution_is_rejected_and_degrades(db_path: Path) -> None:
    """步骤与答案矛盾：每次尝试都被校验门拒绝，重试耗尽后降级为带步骤的备用题。"""
    provider = ScriptedProvider([CONTRADICTORY_SOLUTION] * 3)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()
        answer = solve_stem(question["stem"])
        feedback = client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": question["id"], "answer": str(answer)},
        ).json()

    assert question["degraded"] is True  # 矛盾步骤的 LLM 题没有进入练习流
    assert len(provider.calls) == 3
    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    assert stored is not None and stored.source == "fallback"
    assert feedback["solution"] == stored.solution
    validate_solution(question["stem"], answer, feedback["solution"])


def test_old_generated_table_gains_an_empty_solution_column(db_path: Path) -> None:
    """升级前的题库没有步骤列：迁移补一列且旧缓存题仍可读，不因缺列报错。"""
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE generated_questions (
                question_id TEXT PRIMARY KEY,
                knowledge_point_id TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                slot INTEGER NOT NULL,
                stem TEXT NOT NULL,
                answer INTEGER NOT NULL,
                source TEXT NOT NULL,
                UNIQUE (knowledge_point_id, difficulty, slot)
            )
            """
        )
        connection.execute(
            "INSERT INTO generated_questions VALUES ('gen:add-within-10:medium:0', "
            "'add-within-10', 'medium', 0, '2 + 3 = ?', 5, 'llm')"
        )

    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)

    assert stored is not None
    assert stored.solution == ""  # 旧题没有可公布的步骤，不假装有一份空讲解


def test_fallback_question_also_carries_a_solution(db_path: Path) -> None:
    """无可用 LLM 时的降级题同样有确定性步骤：答对不会空着一块讲评。"""
    provider = ScriptedProvider([LLMTimeoutError("模拟超时")] * 3)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()
        answer = solve_stem(question["stem"])
        feedback = client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": question["id"], "answer": str(answer)},
        ).json()

    assert question["degraded"] is True
    assert feedback["solution"]
    validate_solution(question["stem"], answer, feedback["solution"])


def test_restating_solution_is_rejected_and_degrades(db_path: Path) -> None:
    """只复述题面的步骤被校验门拒绝：三次重试耗尽后降级为带真实步骤的备用题。"""
    provider = ScriptedProvider([RESTATING_SOLUTION] * 3)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()

    assert question["degraded"] is True  # 没有推导的步骤没有进入练习流
    assert len(provider.calls) == 3
    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    assert stored is not None and stored.source == "fallback"


def test_contradictory_derivation_is_rejected_and_degrades(db_path: Path) -> None:
    """推导与判分答案矛盾的步骤被拒（`? = 10 - 6 = 5` 对 answer=4），退回备用题。"""
    provider = ScriptedProvider([CONTRADICTORY_DERIVATION] * 3)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()

    assert question["degraded"] is True
    assert len(provider.calls) == 3
    stored = get_generated("add-within-10", Difficulty.MEDIUM, 0)
    assert stored is not None and stored.source == "fallback"


def test_tutor_never_reveals_the_solution_or_the_answer(db_path: Path) -> None:
    """答错后 Tutor 的非流式回复、流式 done.text 与历史都不含步骤与「答案是 7」。"""
    provider = ScriptedProvider([QUESTION, EASIER, GUIDANCE, GUIDANCE], chunk_size=4)

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()
        wrong = solve_stem(question["stem"]) + 1
        feedback = client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": question["id"], "answer": str(wrong)},
        ).json()
        asked = client.post("/api/tutor", headers=HEADERS, json={"question_id": question["id"]})
        streamed = client.post(
            "/api/tutor/stream",
            headers=HEADERS,
            json={"question_id": question["id"], "message": "我卡住了"},
        )
        history = client.get(
            "/api/tutor", headers=HEADERS, params={"question_id": question["id"]}
        ).json()

    assert feedback == {"correct": False}
    texts = [asked.json()["reply"], _done_text(streamed.text)]
    texts.extend(message["text"] for message in history)
    for text in texts:
        assert "2 + 5 = 7" not in text  # 步骤原文
        assert "答案是 7" not in text  # 结论句


def test_old_cached_question_answered_correctly_has_no_solution(db_path: Path) -> None:
    """升级前存下的题（solution=''）答对：只回 {"correct": true}，取步骤回 404。"""
    ensure_schema()
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO generated_questions "
            "(question_id, knowledge_point_id, difficulty, slot, stem, answer, solution, source) "
            "VALUES ('gen:add-within-10:medium:0', 'add-within-10', 'medium', 0, "
            "'2 + 3 = ?', 5, '', 'llm')"
        )

    # 旧题已在缓存里：取题不该再调 provider（脚本为空，调了就会炸）。
    provider = ScriptedProvider([])

    with TestClient(create_app(provider=provider)) as client:
        question = client.get("/api/question", headers=HEADERS).json()
        feedback = client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": "5"}
        )
        revealed = client.get(f"/api/questions/{question['id']}/solution", headers=HEADERS)

    assert question["id"] == "gen:add-within-10:medium:0"
    assert feedback.json() == {"correct": True}  # 没有 solution 字段，不假装有讲解
    assert revealed.status_code == 404
    assert revealed.json() == {"detail": "找不到这道题"}
    assert provider.calls == []


def _done_text(body: str) -> str:
    """从 SSE 响应体里取 ``done`` 事件的正文；没有收尾事件即测试失败。"""
    for block in body.split("\n\n"):
        if block.startswith("event: done\n"):
            data = block.split("data: ", 1)[1]
            payload = json.loads(data)
            return str(payload["text"])
    raise AssertionError(f"流式响应里没有 done 事件: {body!r}")
