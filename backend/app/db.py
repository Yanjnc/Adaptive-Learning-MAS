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
                solution TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL,
                UNIQUE (knowledge_point_id, difficulty, slot)
            )
            """
        )
        _add_solution_column_to_old_table(connection)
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
        # 学习任务（#7）：只存「布置了什么」——给谁、哪个知识点、多少题、何时截止。
        # ``start_record_id`` 是布置那一刻该学习者最后一条答题记录的 ID：之后的
        # 同知识点作答才算任务进度（见 tasks.py），布置前练过的不算。
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS learning_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guide_id INTEGER NOT NULL,
                learner_id TEXT NOT NULL,
                knowledge_point_id TEXT NOT NULL,
                knowledge_point_name TEXT NOT NULL,
                target_count INTEGER NOT NULL,
                due_at TEXT,
                start_record_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                cancelled_at TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_learning_tasks_learner "
            "ON learning_tasks (learner_id, id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_learning_tasks_guide ON learning_tasks (guide_id, id)"
        )
        # 留言（#7）：指导者给学习者的单向留言，学习者只读。与 Tutor 对话分开存——
        # 那一张是练习中按题的一问一答，这张是大人对孩子说的话，两者不共用一个历史。
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS guide_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guide_id INTEGER NOT NULL,
                learner_id TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_guide_messages_learner "
            "ON guide_messages (learner_id, id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_guide_messages_guide ON guide_messages (guide_id, id)"
        )
        # Token 统计（#8 C）：每次 provider 调用一行（含失败）。tokens 三列可空——
        # 上游没给 usage 时记 NULL，不伪造 0，免得「没上报」被算成「零消耗」。
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS llm_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                agent TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL DEFAULT '',
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                total_tokens INTEGER,
                outcome TEXT NOT NULL,
                error_kind TEXT,
                latency_ms INTEGER NOT NULL
            )
            """
        )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_llm_calls_ts ON llm_calls (ts)")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_llm_calls_agent ON llm_calls (agent, ts)"
        )
        # 结构化系统日志（#8 D）：降级事件、provider 错误、5xx 等都由这里落一行，
        # 查询与筛选在 log_query 里做，表只管写。
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS system_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                level TEXT NOT NULL,
                event TEXT NOT NULL,
                message TEXT NOT NULL,
                detail TEXT,
                source TEXT NOT NULL
            )
            """
        )
        # 分页按 id 倒序（新在前），走主键即可；索引名沿用契约里的叫法。
        connection.execute("CREATE INDEX IF NOT EXISTS idx_system_logs_ts ON system_logs (id)")
        # 变式题审核（#8 A）：给已生成的题加审核状态。待审核照常出给学习者，
        # 只有 blocked 不再出——新库否则永远无题可做。
        _add_review_columns_to_generated_questions(connection)
        # 教材语料与图谱构建（#8 B）：上传原文、AI 草案、审核后的片段与映射，
        # 以及只登记、待补题的新知识点与只加边的图谱扩展。不使用向量库：
        # 片段按「知识点 → 片段」的映射表查取（spec 实现决策 10）。
        _create_corpus_tables(connection)


def _create_corpus_tables(connection: sqlite3.Connection) -> None:
    """#8 B 的六张表：上传、草案、片段、映射、新知识点、额外先修边。

    两张「扩展」表都只登记、不进学习循环：``extra_knowledge_points`` 的新知识点
    没有例题与三档练习题，图谱校验不认；``extra_graph_edges`` 只添加基线图谱
    两端都存在的边（见 content.py），图谱扩展只加边，不加没有练习题的点。
    ``extra_point_packages`` 存新知识点的待审/已接受题包；只有已接受的题包才会
    由 content.py 合并进图谱，进入学习循环。
    """
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS corpus_uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guide_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_corpus_uploads_guide ON corpus_uploads (guide_id, id)"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS corpus_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            upload_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_corpus_drafts_upload ON corpus_drafts (upload_id, id)"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS corpus_fragments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            upload_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_fragment_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            knowledge_point_id TEXT NOT NULL,
            fragment_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (knowledge_point_id, fragment_id)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_fragment_links_point "
        "ON knowledge_fragment_links (knowledge_point_id)"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS extra_knowledge_points (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS extra_graph_edges (
            source TEXT NOT NULL,
            target TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (source, target)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS extra_point_packages (
            knowledge_point_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        )
        """
    )


def _add_difficulty_column_to_old_table(connection: sqlite3.Connection) -> None:
    """03 及以前的库没有难度列：补上并给历史记录中档默认值，老学习者的记录不丢。

    ALTER TABLE 的 DEFAULT 只收字面量，不能绑参数，所以这里把枚举值插进 DDL。
    """
    _add_column_if_missing(
        connection,
        table="answer_records",
        column="difficulty",
        ddl=(
            "ALTER TABLE answer_records ADD COLUMN difficulty TEXT NOT NULL "
            f"DEFAULT '{Difficulty.MEDIUM.value}'"
        ),
    )


def _add_review_columns_to_generated_questions(connection: sqlite3.Connection) -> None:
    """#8 A：给老库的 generated_questions 补审核状态，已有题按 pending 起算。

    幂等：用 ``PRAGMA table_info`` 判断列是否存在，重复启动不会重复 ALTER；
    老库里的题保持照常出给学习者（pending），不会被误判成已屏蔽。
    """
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(generated_questions)")}
    if "review_status" not in columns:
        connection.execute(
            "ALTER TABLE generated_questions ADD COLUMN review_status TEXT NOT NULL "
            "DEFAULT 'pending'"
        )
    if "reviewed_at" not in columns:
        connection.execute("ALTER TABLE generated_questions ADD COLUMN reviewed_at TEXT")


def _add_solution_column_to_old_table(connection: sqlite3.Connection) -> None:
    """#12 之前的库没有解题步骤列：补一列，旧缓存题保持可读。

    SQLite 的 ``ALTER TABLE ADD COLUMN`` 若声明 NOT NULL 就必须给字面量默认值，
    所以用 ``DEFAULT ''``。它表示「这道旧缓存题没有存步骤」——只有当年那些
    没有解题字段时生成的题会是空串，新落库的题一律写入非空步骤；读取侧把
    空串当作「没有可公布的步骤」，不假装有一份空讲解。这个默认只服务升级，
    不参与新题的业务语义。
    """
    _add_column_if_missing(
        connection,
        table="generated_questions",
        column="solution",
        ddl="ALTER TABLE generated_questions ADD COLUMN solution TEXT NOT NULL DEFAULT ''",
    )


def _add_column_if_missing(
    connection: sqlite3.Connection, *, table: str, column: str, ddl: str
) -> None:
    """老库升级：表里没有这一列才执行 ``ALTER TABLE``。

    三处升级（答题记录的难度列、变式题的解题步骤列、变式题的审核状态列）中前两处
    走这一份判断，列名与具体 DDL 由调用方给——DDL 必须自带默认值，因为 SQLite 的
    ADD COLUMN 在声明 NOT NULL 时要求字面量默认值。审核状态列因要补两列，仍各自
    用 ``PRAGMA table_info`` 判断，语义等价。
    """
    columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        connection.execute(ddl)
