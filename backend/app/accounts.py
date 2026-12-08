"""账号仓储：学习者可选账号、指导者账号、邀请码绑定与会话，全部落 SQLite。

身份边界（spec 决策 11）：学习者的匿名 ID 就是账号主键，注册不复制答题记录；
指导者是完全独立的账号。邀请码只回答「这个指导者要绑定哪位学习者」，不参与登录。
会话令牌存库、经 HttpOnly Cookie 传递；没有会话的旧请求继续只认 X-Learner-Id。
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from app.db import connect, ensure_schema
from app.security import new_invite_code, new_session_token, verify_password

LEARNER_COOKIE = "learner_session"
GUIDE_COOKIE = "guide_session"
SESSION_TTL_SECONDS = 30 * 24 * 60 * 60

SubjectKind = Literal["learner", "guide"]


class UsernameTaken(Exception):
    """账号名已被别人占用。"""


class LearnerAlreadyRegistered(Exception):
    """这条匿名身份已经注册过，不能重复注册。"""


class UnknownInviteCode(Exception):
    """邀请码不存在：指导者输错了，或学习者还没注册。"""


class AlreadyBound(Exception):
    """这位指导者已经绑定过该学习者。"""


@dataclass(frozen=True)
class LearnerAccount:
    """注册过的学习者：匿名 ID 沿用，额外带账号名、口令摘要与邀请码。"""

    learner_id: str
    username: str
    invite_code: str
    created_at: str


@dataclass(frozen=True)
class GuideAccount:
    """指导者账号，与学习者 ID 空间互不相通。"""

    id: int
    username: str
    created_at: str


@dataclass(frozen=True)
class BoundLearner:
    """指导者绑定关系中的学习者。"""

    learner_id: str
    username: str
    invite_code: str
    bound_at: str


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _row_to_learner(row: sqlite3.Row) -> LearnerAccount:
    return LearnerAccount(
        learner_id=str(row["learner_id"]),
        username=str(row["username"]),
        invite_code=str(row["invite_code"]),
        created_at=str(row["created_at"]),
    )


def _row_to_guide(row: sqlite3.Row) -> GuideAccount:
    return GuideAccount(
        id=int(row["id"]),
        username=str(row["username"]),
        created_at=str(row["created_at"]),
    )


def get_learner(learner_id: str) -> LearnerAccount | None:
    """按匿名 ID 找已注册的学习者；没注册返回 None。"""
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT * FROM learners WHERE learner_id = ?", (learner_id,)
        ).fetchone()
    return None if row is None else _row_to_learner(row)


def learner_by_invite_code(code: str) -> LearnerAccount | None:
    """按 6 位邀请码找学习者；绑定关系只用它，不拿它当登录凭据。"""
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute("SELECT * FROM learners WHERE invite_code = ?", (code,)).fetchone()
    return None if row is None else _row_to_learner(row)


def _fresh_invite_code(connection: sqlite3.Connection) -> str:
    """在唯一约束下重试，避免撞到别人的邀请码。"""
    for _ in range(100):
        code = new_invite_code()
        if (
            connection.execute("SELECT 1 FROM learners WHERE invite_code = ?", (code,)).fetchone()
            is None
        ):
            return code
    raise RuntimeError("6 位邀请码已分配殆尽")


def register_learner(learner_id: str, username: str, password_hash: str) -> LearnerAccount:
    """把当前匿名身份注册成账号：只给原 ID 补口令与邀请码，答题记录不动。"""
    ensure_schema()
    with closing(connect()) as connection, connection:
        if (
            connection.execute(
                "SELECT 1 FROM learners WHERE learner_id = ?", (learner_id,)
            ).fetchone()
            is not None
        ):
            raise LearnerAlreadyRegistered(learner_id)
        invite_code = _fresh_invite_code(connection)
        try:
            connection.execute(
                """
                INSERT INTO learners (learner_id, username, password_hash, invite_code, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (learner_id, username, password_hash, invite_code, _now()),
            )
        except sqlite3.IntegrityError as exc:
            raise UsernameTaken(username) from exc
    return LearnerAccount(
        learner_id=learner_id,
        username=username,
        invite_code=invite_code,
        created_at=_now(),
    )


def authenticate_learner(username: str, password: str) -> LearnerAccount | None:
    """学习者登录：口令校验失败（含账号不存在）统一返回 None。"""
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT * FROM learners WHERE username = ?", (username,)
        ).fetchone()
    if row is None or not verify_password(password, str(row["password_hash"])):
        return None
    return _row_to_learner(row)


def get_guide_by_id(guide_id: int) -> GuideAccount | None:
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT * FROM guide_accounts WHERE id = ?", (guide_id,)
        ).fetchone()
    return None if row is None else _row_to_guide(row)


def register_guide(username: str, password_hash: str) -> GuideAccount:
    ensure_schema()
    with closing(connect()) as connection, connection:
        try:
            cursor = connection.execute(
                """
                INSERT INTO guide_accounts (username, password_hash, created_at)
                VALUES (?, ?, ?)
                """,
                (username, password_hash, _now()),
            )
        except sqlite3.IntegrityError as exc:
            raise UsernameTaken(username) from exc
        if cursor.lastrowid is None:
            raise RuntimeError("指导者账号写入后拿不到 ID")
        guide_id = int(cursor.lastrowid)
    account = get_guide_by_id(guide_id)
    if account is None:  # 刚插入却读不到，只可能是库被外部改动；别返回一个半截对象。
        raise RuntimeError("指导者账号写入后读不到")
    return account


def authenticate_guide(username: str, password: str) -> GuideAccount | None:
    """指导者登录：与学习者账号表隔离，同名也不互相认证。"""
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT * FROM guide_accounts WHERE username = ?", (username,)
        ).fetchone()
    if row is None or not verify_password(password, str(row["password_hash"])):
        return None
    return _row_to_guide(row)


def bind_learner(guide_id: int, invite_code: str) -> BoundLearner:
    """凭邀请码建立「指导者 → 学习者」绑定；邀请码错误或重复绑定都拒绝。"""
    ensure_schema()
    with closing(connect()) as connection, connection:
        learner_row = connection.execute(
            "SELECT * FROM learners WHERE invite_code = ?", (invite_code,)
        ).fetchone()
        if learner_row is None:
            raise UnknownInviteCode(invite_code)
        learner = _row_to_learner(learner_row)
        exists = connection.execute(
            "SELECT 1 FROM guide_learners WHERE guide_id = ? AND learner_id = ?",
            (guide_id, learner.learner_id),
        ).fetchone()
        if exists is not None:
            raise AlreadyBound(learner.learner_id)
        bound_at = _now()
        connection.execute(
            "INSERT INTO guide_learners (guide_id, learner_id, bound_at) VALUES (?, ?, ?)",
            (guide_id, learner.learner_id, bound_at),
        )
    return BoundLearner(
        learner_id=learner.learner_id,
        username=learner.username,
        invite_code=learner.invite_code,
        bound_at=bound_at,
    )


def bound_learners(guide_id: int) -> list[BoundLearner]:
    ensure_schema()
    with closing(connect()) as connection:
        rows = connection.execute(
            """
            SELECT l.learner_id, l.username, l.invite_code, b.bound_at
            FROM guide_learners b JOIN learners l ON l.learner_id = b.learner_id
            WHERE b.guide_id = ? ORDER BY b.bound_at, b.learner_id
            """,
            (guide_id,),
        ).fetchall()
    return [
        BoundLearner(
            learner_id=str(row["learner_id"]),
            username=str(row["username"]),
            invite_code=str(row["invite_code"]),
            bound_at=str(row["bound_at"]),
        )
        for row in rows
    ]


def is_bound(guide_id: int, learner_id: str) -> bool:
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT 1 FROM guide_learners WHERE guide_id = ? AND learner_id = ?",
            (guide_id, learner_id),
        ).fetchone()
    return row is not None


def unbind_learner(guide_id: int, learner_id: str) -> bool:
    ensure_schema()
    with closing(connect()) as connection, connection:
        cursor = connection.execute(
            "DELETE FROM guide_learners WHERE guide_id = ? AND learner_id = ?",
            (guide_id, learner_id),
        )
    return cursor.rowcount > 0


def create_session(kind: SubjectKind, subject_id: str) -> str:
    """签发会话令牌；有效期固定 30 天， cookie 也按这个时长下发。"""
    ensure_schema()
    token = new_session_token()
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO sessions (token, subject_kind, subject_id, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                token,
                kind,
                subject_id,
                _now(),
                (datetime.now(UTC) + timedelta(seconds=SESSION_TTL_SECONDS)).isoformat(),
            ),
        )
    return token


def session_subject(token: str | None, kind: SubjectKind) -> str | None:
    """令牌 → 主体 ID；令牌不存在、类别不匹配或过期都视为没登录。"""
    if not token:
        return None
    ensure_schema()
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT subject_id, expires_at FROM sessions WHERE token = ? AND subject_kind = ?",
            (token, kind),
        ).fetchone()
    if row is None:
        return None
    if datetime.fromisoformat(str(row["expires_at"])) <= datetime.now(UTC):
        return None
    return str(row["subject_id"])


def delete_session(token: str | None, kind: SubjectKind) -> None:
    if not token:
        return
    ensure_schema()
    with closing(connect()) as connection, connection:
        connection.execute(
            "DELETE FROM sessions WHERE token = ? AND subject_kind = ?", (token, kind)
        )


def prune_sessions() -> None:
    """启动时清掉过期会话，免得 sessions 表无限增长。"""
    ensure_schema()
    with closing(connect()) as connection, connection:
        connection.execute("DELETE FROM sessions WHERE expires_at < ?", (_now(),))
