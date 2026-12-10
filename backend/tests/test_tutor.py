"""Tutor 答疑阶段的 HTTP 行为：答错进入引导、主动提问、历史回看与故障兜底。

LLM 全部由脚本化假 provider 驱动：在 provider 缝隙断言提示标记，在 HTTP
缝隙断言学习者看到的回复、降级标记与会话历史。答案只由测试自带的独立算术
算出，不复用后端内部实现。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from conftest import Learner
from fake_questions import ReferenceVariantProvider
from fastapi.testclient import TestClient
from independent_answers import solve_stem

from app.main import create_app
from app.providers import LLMTimeoutError
from app.providers.fake import ScriptedProvider

HEADERS = {"X-Learner-Id": "learner-a"}
QUESTION = json.dumps(
    {"stem": "2 + 5 = ?", "answer": 7, "solution": "2 + 5 = 7"}, ensure_ascii=False
)
EASIER = json.dumps({"stem": "1 + 4 = ?", "answer": 5, "solution": "1 + 4 = 5"}, ensure_ascii=False)
GUIDANCE = "先看看 2 + 5 是什么意思：从 2 开始往后数 5 个，你数到了几呀？"
REVEALING = "这道题很简单，答案是 7。"
# 兜底提示是确定性文案：引用例题与当前题面，绝不包含答案。
FALLBACK_HINT = (
    "先别急着算完。看看例题：2 + 3 = ?。再读一遍这道题：2 + 5 = ?。你觉得第一步该先算什么？"
)


def _submit_wrongly(client: TestClient, headers: dict[str, str]) -> None:
    """把当前这道题答错（正确答案加一），练习循环推进到下一题。"""
    question = client.get("/api/question", headers=headers).json()
    wrong = solve_stem(question["stem"]) + 1
    feedback = client.post(
        "/api/answers", headers=headers, json={"question_id": question["id"], "answer": str(wrong)}
    )
    assert feedback.json() == {"correct": False}


def test_wrong_answer_opens_a_guiding_reply(db_path: Path) -> None:
    """答错后进入答疑：Tutor 回引导语而非直接答案，并落库为 tutor 消息。"""
    provider = ScriptedProvider([QUESTION, EASIER, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        _submit_wrongly(client, HEADERS)
        question = client.get("/api/question", headers=HEADERS).json()
        response = client.post("/api/tutor", headers=HEADERS, json={"message": ""})
        history = client.get("/api/tutor", headers=HEADERS).json()

    assert response.status_code == 200
    assert response.json() == {"reply": GUIDANCE, "degraded": False}
    assert "答案是 7" not in response.json()["reply"]
    assert len(history) == 1
    assert history[0]["role"] == "tutor"
    assert history[0]["text"] == GUIDANCE
    assert history[0]["degraded"] is False

    # provider 缝隙：Tutor 提示带稳定标记与当前题、例题。
    request = provider.calls[-1]
    assert "引导优先" in request.system
    assert "不要说出最终答案" in request.system
    assert "角色: Tutor" in request.user
    assert "知识点: add-within-10" in request.user
    assert f"题目: {question['stem']}" in request.user
    assert "例题: 2 + 3 = ?" in request.user
    assert "例题讲解: 先记住 2" in request.user


def test_learner_question_gets_guidance_that_survives_a_restart(db_path: Path) -> None:
    """学习者主动提问收到引导回复；换一个 TestClient 重开仍能回看这段对话。"""
    provider = ScriptedProvider([QUESTION, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        first = client.post(
            "/api/tutor", headers=HEADERS, json={"message": "我不知道 2 + 5 怎么算"}
        )

    with TestClient(create_app(provider=provider)) as reopened:
        history = reopened.get("/api/tutor", headers=HEADERS).json()

    assert first.status_code == 200
    assert first.json() == {"reply": GUIDANCE, "degraded": False}
    assert [(entry["role"], entry["text"]) for entry in history] == [
        ("learner", "我不知道 2 + 5 怎么算"),
        ("tutor", GUIDANCE),
    ]
    assert all(entry["degraded"] is False for entry in history)


def test_opening_hint_is_not_duplicated(db_path: Path) -> None:
    """答错后空消息进来的自动提示只生成一次：再点一次不会追加重问模型。"""
    provider = ScriptedProvider([QUESTION, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        first = client.post("/api/tutor", headers=HEADERS, json={"message": ""})
        second = client.post("/api/tutor", headers=HEADERS, json={})
        history = client.get("/api/tutor", headers=HEADERS).json()

    assert first.json() == second.json() == {"reply": GUIDANCE, "degraded": False}
    assert len(provider.calls) == 2  # 一次出题 + 一次 Tutor
    assert len(history) == 1


def test_revealing_reply_is_replaced_by_the_fallback_hint(db_path: Path) -> None:
    """模型直接说出答案：换成内置兜底提示并标 degraded，学习者仍能作答。"""
    provider = ScriptedProvider([QUESTION, REVEALING])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post("/api/tutor", headers=HEADERS, json={"message": "答案是什么"})
        reply = response.json()
        history = client.get("/api/tutor", headers=HEADERS).json()
        question = client.get("/api/question", headers=HEADERS).json()
        answer = str(solve_stem(question["stem"]))
        feedback = client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": answer}
        )

    assert response.status_code == 200
    assert reply["degraded"] is True
    assert "答案是 7" not in reply["reply"]
    assert reply["reply"] == FALLBACK_HINT
    assert [entry["role"] for entry in history] == ["learner", "tutor"]
    assert history[-1]["degraded"] is True
    assert feedback.json() == {"correct": True, "solution": "2 + 5 = 7"}


def test_provider_failure_falls_back_and_the_loop_continues(db_path: Path) -> None:
    """Tutor 调用超时：200 + 兜底提示，随后照常交卷、进入下一题。"""
    provider = ScriptedProvider([QUESTION, LLMTimeoutError("模拟超时"), EASIER])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post("/api/tutor", headers=HEADERS, json={"message": "帮帮我"})
        reply = response.json()
        question = client.get("/api/question", headers=HEADERS).json()
        answer = str(solve_stem(question["stem"]))
        feedback = client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": answer}
        )
        next_question = client.get("/api/question", headers=HEADERS).json()

    assert response.status_code == 200
    assert reply == {"reply": FALLBACK_HINT, "degraded": True}
    assert feedback.json() == {"correct": True, "solution": "2 + 5 = 7"}
    assert next_question["stem"] == "1 + 4 = ?"


def test_empty_reply_is_treated_as_a_failure(db_path: Path) -> None:
    """模型只回了空白：不算可用引导，同样换兜底提示。"""
    provider = ScriptedProvider([QUESTION, "   \n  "])

    with TestClient(create_app(provider=provider)) as client:
        response = client.post("/api/tutor", headers=HEADERS, json={"message": "我卡住了"})

    assert response.status_code == 200
    assert response.json() == {"reply": FALLBACK_HINT, "degraded": True}


def test_history_is_isolated_per_learner_and_per_question(db_path: Path) -> None:
    """对话按学习者与题目隔离：换人、换题都从空白开始。"""
    provider = ScriptedProvider([QUESTION, GUIDANCE, EASIER, GUIDANCE])
    other = {"X-Learner-Id": "learner-b"}

    with TestClient(create_app(provider=provider)) as client:
        client.post("/api/tutor", headers=HEADERS, json={"message": "先教教我"})
        other_history = client.get("/api/tutor", headers=other).json()

        # 答对推进到新题：同一学习者的对话从空白重新开始。
        question = client.get("/api/question", headers=HEADERS).json()
        answer = str(solve_stem(question["stem"]))
        client.post(
            "/api/answers", headers=HEADERS, json={"question_id": question["id"], "answer": answer}
        )
        fresh_history = client.get("/api/tutor", headers=HEADERS).json()
        client.post("/api/tutor", headers=HEADERS, json={"message": "新题怎么做"})
        new_history = client.get("/api/tutor", headers=HEADERS).json()

    assert other_history == []
    assert fresh_history == []
    assert [entry["role"] for entry in new_history] == ["learner", "tutor"]


def test_guidance_targets_the_question_just_answered(db_path: Path) -> None:
    """答错后的自动引导讲刚答错的那道题，而不是出题位推进后换出来的新题。

    这是本工单的核心现象：不带题目标识时 Tutor 永远对「当前题」答疑，而答错
    即降档推进出题位，学习者听到的是自己还没做过的新题。
    """
    provider = ScriptedProvider([QUESTION, EASIER, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        answered = client.get("/api/question", headers=HEADERS).json()
        wrong = solve_stem(answered["stem"]) + 1
        client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": answered["id"], "answer": str(wrong)},
        )
        advanced = client.get("/api/question", headers=HEADERS).json()
        reply = client.post(
            "/api/tutor",
            headers=HEADERS,
            json={"question_id": answered["id"], "message": ""},
        )
        history = client.get(
            "/api/tutor", headers=HEADERS, params={"question_id": answered["id"]}
        ).json()
        current_history = client.get("/api/tutor", headers=HEADERS).json()

    assert advanced["stem"] == "1 + 4 = ?"  # 答错降档，出题位确实推进了
    assert reply.status_code == 200
    assert reply.json() == {"reply": GUIDANCE, "degraded": False}
    request = provider.calls[-1]
    assert f"题目: {answered['stem']}" in request.user
    assert f"题目: {advanced['stem']}" not in request.user
    # 历史按题归属：答错那道题上有一段对话，新题上还是空白。
    assert [entry["text"] for entry in history] == [GUIDANCE]
    assert current_history == []


def test_guidance_without_question_id_targets_the_current_question(db_path: Path) -> None:
    """不传题目标识时仍按当前题答疑：正在做题时的主动提问行为不变。"""
    provider = ScriptedProvider([QUESTION, EASIER, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        answered = client.get("/api/question", headers=HEADERS).json()
        wrong = solve_stem(answered["stem"]) + 1
        client.post(
            "/api/answers",
            headers=HEADERS,
            json={"question_id": answered["id"], "answer": str(wrong)},
        )
        advanced = client.get("/api/question", headers=HEADERS).json()
        response = client.post("/api/tutor", headers=HEADERS, json={"message": ""})

    assert response.status_code == 200
    assert f"题目: {advanced['stem']}" in provider.calls[-1].user


def test_unknown_question_id_is_rejected(db_path: Path) -> None:
    """指到一道库里没有的题：答疑与历史都回 404，而不是拿当前题凑数。"""
    provider = ScriptedProvider([QUESTION])

    with TestClient(create_app(provider=provider)) as client:
        reply = client.post(
            "/api/tutor",
            headers=HEADERS,
            json={"question_id": "gen:add-within-10:high:99", "message": "在吗"},
        )
        history = client.get(
            "/api/tutor", headers=HEADERS, params={"question_id": "gen:add-within-10:high:99"}
        )

    assert reply.status_code == 404
    assert history.status_code == 404


def test_learner_header_is_required(client: TestClient) -> None:
    """缺匿名学习者 ID 时与其他端点一样回 422。"""
    assert client.post("/api/tutor", json={"message": "在吗"}).status_code == 422
    assert client.get("/api/tutor").status_code == 422


def test_generic_fake_provider_also_answers_tutor_requests(
    client: TestClient, learner: Learner, provider: ReferenceVariantProvider
) -> None:
    """通用假 provider 按 ``角色: Tutor`` 分流：答错后走闭环夹具也能得到引导。"""
    learner.answer_wrongly(HEADERS)

    response = client.post("/api/tutor", headers=HEADERS, json={})

    assert response.status_code == 200
    reply = response.json()
    assert reply["degraded"] is False
    assert "第一步该先算什么" in reply["reply"]

    # 换到 Tutor 请求时，假 provider 不再当作任务出题。
    assert "角色: Tutor" in provider.calls[-1].user


def test_history_timestamps_are_iso(db_path: Path) -> None:
    """历史消息带可解析的 ISO 时间戳。"""
    provider = ScriptedProvider([QUESTION, GUIDANCE])

    with TestClient(create_app(provider=provider)) as client:
        client.post("/api/tutor", headers=HEADERS, json={"message": "帮帮我"})
        history = client.get("/api/tutor", headers=HEADERS).json()

    for entry in history:
        datetime.fromisoformat(entry["created_at"])
