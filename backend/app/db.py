"""SQLite 连接与表结构。数据库路径由 `ADAPTIVE_MATH_DB` 指定，默认在 backend/data/。"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path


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
                answer TEXT NOT NULL,
                correct INTEGER NOT NULL,
                answered_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_answer_records_learner "
            "ON answer_records (learner_id, id)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS learner_progress (
                learner_id TEXT PRIMARY KEY,
                position INTEGER NOT NULL,
                answered_count INTEGER NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS knowledge_point_mastery (
                learner_id TEXT NOT NULL,
                knowledge_point_id TEXT NOT NULL,
                mastery REAL NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (learner_id, knowledge_point_id)
            )
            """
        )
