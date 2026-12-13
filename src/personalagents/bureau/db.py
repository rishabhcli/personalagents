"""SQLite plumbing for the org kernel: one WAL database shared by the gateway, scheduler and UI."""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_READONLY_RE = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_DENIED_COLUMNS = {("approvals", "code"), ("approvals", "batch_hash"), ("agents", "token_hash")}


def _authorizer(action, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_READ and (arg1 == "requests" or (arg1, arg2) in _DENIED_COLUMNS):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, kind)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_parent ON tasks(parent_id)",
    "CREATE INDEX IF NOT EXISTS idx_commits_status ON commits(status)",
    "CREATE INDEX IF NOT EXISTS idx_events_type ON events(type)",
    "CREATE INDEX IF NOT EXISTS idx_world_writes ON world_writes(site, path, accepted)",
)


def connect(path: str | Path) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init(conn: sqlite3.Connection) -> None:
    """Create the schema (idempotent: a database that already has it is left alone)."""
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agents'").fetchone()
    schema = SCHEMA_PATH.read_text()
    if not exists:
        conn.executescript(schema)
    elif conn.execute("PRAGMA user_version").fetchone()[0] < 2:
        # Use SQLite to inspect the canonical definitions. Migration must not depend on
        # line wrapping in the schema file. New columns have literal defaults or allow NULL.
        template = sqlite3.connect(":memory:")
        template.executescript(schema)
        migration = ["BEGIN IMMEDIATE"]
        for table in ("tasks", "agents", "commits", "llm_usage"):
            pragma = f"PRAGMA table_info({table})"
            existing = {r[1] for r in conn.execute(pragma)}
            for _, name, kind, _, default, _ in template.execute(pragma):
                if name not in existing:
                    suffix = f" DEFAULT {default}" if default is not None else ""
                    migration.append(f"ALTER TABLE {table} ADD COLUMN {name} {kind}{suffix}")
        template.close()
        migration.extend([schema.split("-- Adaptive swarm tables")[1], "COMMIT"])
        with conn:
            conn.executescript(";\n".join(migration))
    with conn:
        for stmt in _INDEXES:
            conn.execute(stmt)


def database_file(conn: sqlite3.Connection) -> str:
    """The file behind a connection. Call it on the thread that owns the connection."""
    row = conn.execute("PRAGMA database_list").fetchone()
    db_file = row["file"] if row is not None else ""
    if not db_file:
        raise ValueError("readonly_rows needs a file-backed database")
    return db_file


def readonly_rows(
    conn: sqlite3.Connection | str, sql: str, params=(), max_rows: int = 200, timeout_s: float = 5.0
) -> list[dict]:
    """Run an agent-supplied SELECT/WITH on a separate read-only connection, capped in rows and time.

    Pass the database path (from `database_file`) to run it on a worker thread: it never touches `conn`."""
    stripped = sql.strip().rstrip(";").strip()
    if not _READONLY_RE.match(stripped):
        raise ValueError("only SELECT or WITH queries are allowed")
    if ";" in stripped:
        raise ValueError("a single statement only")
    db_file = conn if isinstance(conn, str) else database_file(conn)
    ro = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, check_same_thread=False, timeout=timeout_s)
    ro.row_factory = sqlite3.Row
    try:
        ro.execute("PRAGMA query_only=ON")
        ro.set_authorizer(_authorizer)
        deadline = time.monotonic() + timeout_s
        ro.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
        cur = ro.execute(stripped, params)
        return [dict(r) for r in cur.fetchmany(max_rows)]
    finally:
        ro.close()
