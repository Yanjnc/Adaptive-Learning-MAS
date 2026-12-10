"""SQLite 连接与表结构。数据库路径由 `ADAPTIVE_MATH_DB` 指定，默认在 backend/data/。"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from app.models import Difficulty


def database_path() -> Path:
    configured = os.environ.get("ADAPTIVE_MATH_DB")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[1] / "data" / "learning.sqlite3"


def connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def ensure_schema() -> None:
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS answer_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                learner_id TEXT NOT NULL,
                question_id TEXT NOT NULL,
                question_stem TEXT NOT NULL,
                knowledge_point_id TEXT NOT NULL,
                knowledge_point_name TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                answer TEXT NOT NULL,
                correct INTEGER NOT NULL,
                answered_at TEXT NOT NULL
            )
            """
        )
        _add_difficulty_column_to_old_table(connection)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_answer_records_learner "
            "ON answer_records (learner_id, id)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS generated_questions (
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
            """
            CREATE TABLE IF NOT EXISTS tutor_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                learner_id TEXT NOT NULL,
                question_id TEXT NOT NULL,
                knowledge_point_id TEXT NOT NULL,
                role TEXT NOT NULL,
                text TEXT NOT NULL,
                degraded INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_tutor_messages_lookup "
            "ON tutor_messages (learner_id, question_id, id)"
        )
        # 账号体系（#5）：learners 以匿名 ID 为主键。注册只是给这条已有身份加上
        # 可选口令与邀请码，答题记录一行都不用搬——学习循环本来就全靠记录推演。
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS learners (
                learner_id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                invite_code TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS guide_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS guide_learners (
                guide_id INTEGER NOT NULL,
                learner_id TEXT NOT NULL,
                bound_at TEXT NOT NULL,
                PRIMARY KEY (guide_id, learner_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                subject_kind TEXT NOT NULL,
                subject_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_sessions_subject ON sessions (subject_kind, subject_id)"
        )
        # Agent 轨迹（#13）：provider 调用边界的埋点行。agent 用字符串而非库枚举，
        # 4 个月周期加 mastery_analysis/path_planning 时不用改表（issue #13 锁定契约）。
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                learner_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                question_id TEXT NOT NULL,
                knowledge_point TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                outcome TEXT NOT NULL,
                degraded_reason TEXT,
                provider TEXT NOT NULL,
                latency_ms INTEGER NOT NULL,
                input_kind TEXT NOT NULL,
                output_summary TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_traces_learner ON agent_traces (learner_id, id)"
        )


def _add_difficulty_column_to_old_table(connection: sqlite3.Connection) -> None:
    """03 及以前的库没有难度列：补上并给历史记录中档默认值，老学习者的记录不丢。

    ALTER TABLE 的 DEFAULT 只收字面量，不能绑参数，所以这里把枚举值插进 DDL。
    """
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(answer_records)")}
    if "difficulty" not in columns:
        connection.execute(
            "ALTER TABLE answer_records ADD COLUMN difficulty TEXT NOT NULL "
            f"DEFAULT '{Difficulty.MEDIUM.value}'"
        )
