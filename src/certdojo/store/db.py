"""SQLite progress store. Plain stdlib, no ORM, migrations by user_version."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from certdojo import paths

MIGRATIONS: list[str] = [
    # v1 — sessions, attempts, FSRS cards, flags
    """
    CREATE TABLE sessions (
        id            TEXT PRIMARY KEY,
        cert          TEXT NOT NULL,
        mode          TEXT NOT NULL,
        seed          INTEGER,
        started_at    TEXT NOT NULL,
        finished_at   TEXT,
        question_count INTEGER NOT NULL DEFAULT 0,
        correct       INTEGER NOT NULL DEFAULT 0,
        scaled        INTEGER,
        passed        INTEGER,
        duration_ms   INTEGER,
        meta          TEXT
    );
    CREATE INDEX idx_sessions_cert ON sessions(cert, started_at DESC);

    CREATE TABLE attempts (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id  TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        question_id TEXT NOT NULL,
        cert        TEXT NOT NULL,
        domain      INTEGER NOT NULL,
        selected    TEXT NOT NULL DEFAULT '',
        correct     TEXT NOT NULL DEFAULT '',
        is_correct  INTEGER NOT NULL,
        partial     REAL NOT NULL DEFAULT 0,
        skipped     INTEGER NOT NULL DEFAULT 0,
        elapsed_ms  INTEGER,
        flagged     INTEGER NOT NULL DEFAULT 0,
        answered_at TEXT NOT NULL
    );
    CREATE INDEX idx_attempts_question ON attempts(question_id, answered_at DESC);
    CREATE INDEX idx_attempts_session ON attempts(session_id);
    CREATE INDEX idx_attempts_cert ON attempts(cert, answered_at DESC);

    CREATE TABLE cards (
        question_id TEXT PRIMARY KEY,
        cert        TEXT NOT NULL,
        due         TEXT NOT NULL,
        state       INTEGER NOT NULL DEFAULT 0,
        step        INTEGER,
        stability   REAL,
        difficulty  REAL,
        reps        INTEGER NOT NULL DEFAULT 0,
        lapses      INTEGER NOT NULL DEFAULT 0,
        last_review TEXT,
        payload     TEXT
    );
    CREATE INDEX idx_cards_due ON cards(cert, due);

    CREATE TABLE flags (
        question_id TEXT NOT NULL,
        cert        TEXT NOT NULL,
        note        TEXT,
        created_at  TEXT NOT NULL,
        PRIMARY KEY (question_id)
    );
    """,
    # v2 — the study plan, and per-topic lesson progress
    """
    CREATE TABLE plans (
        cert         TEXT PRIMARY KEY,
        generated_at TEXT NOT NULL
    );

    CREATE TABLE plan_items (
        cert           TEXT NOT NULL REFERENCES plans(cert) ON DELETE CASCADE,
        topic_id       TEXT NOT NULL,
        title          TEXT NOT NULL,
        domain         INTEGER NOT NULL,
        position       INTEGER NOT NULL,
        status         TEXT NOT NULL DEFAULT 'pending',
        priority       REAL NOT NULL DEFAULT 0,
        reason         TEXT NOT NULL DEFAULT '',
        question_count INTEGER NOT NULL DEFAULT 0,
        completed_at   TEXT,
        PRIMARY KEY (cert, topic_id)
    );
    CREATE INDEX idx_plan_items_order ON plan_items(cert, position);

    CREATE TABLE lessons (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        cert        TEXT NOT NULL,
        topic_id    TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        checks      INTEGER NOT NULL DEFAULT 0,
        correct     INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX idx_lessons_topic ON lessons(cert, topic_id, started_at DESC);
    """,
]


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = path or paths.db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version in range(current, len(MIGRATIONS)):
        conn.executescript(MIGRATIONS[version])
        conn.execute(f"PRAGMA user_version={version + 1}")
    return len(MIGRATIONS)
