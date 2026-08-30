"""Read/write helpers over the progress database."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from certdojo.core.scoring import Verdict
from certdojo.store.db import connect


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class SessionRow:
    id: str
    cert: str
    mode: str
    seed: int | None
    started_at: str
    finished_at: str | None
    question_count: int
    correct: int
    scaled: int | None
    passed: bool | None
    duration_ms: int | None


class Repo:
    def __init__(self, conn: sqlite3.Connection | None = None, path: Path | None = None) -> None:
        self.conn = conn or connect(path)

    # ---------------------------------------------------------------- sessions
    def start_session(self, *, cert: str, mode: str, seed: int | None, meta: dict | None = None) -> str:
        sid = uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO sessions (id, cert, mode, seed, started_at, meta) VALUES (?,?,?,?,?,?)",
            (sid, cert, mode, seed, _now(), json.dumps(meta or {})),
        )
        return sid

    def finish_session(
        self,
        session_id: str,
        *,
        question_count: int,
        correct: int,
        scaled: int | None,
        passed: bool | None,
        duration_ms: int,
    ) -> None:
        self.conn.execute(
            """UPDATE sessions SET finished_at=?, question_count=?, correct=?, scaled=?,
                   passed=?, duration_ms=? WHERE id=?""",
            (
                _now(),
                question_count,
                correct,
                scaled,
                None if passed is None else int(passed),
                duration_ms,
                session_id,
            ),
        )

    def recent_sessions(self, cert: str | None = None, limit: int = 20) -> list[SessionRow]:
        sql = "SELECT * FROM sessions WHERE finished_at IS NOT NULL"
        args: list[object] = []
        if cert:
            sql += " AND cert=?"
            args.append(cert)
        sql += " ORDER BY started_at DESC LIMIT ?"
        args.append(limit)
        return [
            SessionRow(
                id=r["id"],
                cert=r["cert"],
                mode=r["mode"],
                seed=r["seed"],
                started_at=r["started_at"],
                finished_at=r["finished_at"],
                question_count=r["question_count"],
                correct=r["correct"],
                scaled=r["scaled"],
                passed=None if r["passed"] is None else bool(r["passed"]),
                duration_ms=r["duration_ms"],
            )
            for r in self.conn.execute(sql, args)
        ]

    # ---------------------------------------------------------------- attempts
    def record(
        self,
        session_id: str,
        cert: str,
        verdict: Verdict,
        *,
        elapsed_ms: int | None = None,
        flagged: bool = False,
    ) -> None:
        self.conn.execute(
            """INSERT INTO attempts (session_id, question_id, cert, domain, selected, correct,
                   is_correct, partial, skipped, elapsed_ms, flagged, answered_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                session_id,
                verdict.question_id,
                cert,
                verdict.domain,
                ",".join(sorted(verdict.selected)),
                ",".join(sorted(verdict.correct)),
                int(verdict.is_correct),
                verdict.partial,
                int(verdict.skipped),
                elapsed_ms,
                int(flagged),
                _now(),
            ),
        )

    def record_many(
        self, session_id: str, cert: str, verdicts: Iterable[Verdict], timings: Sequence[int] | None = None
    ) -> None:
        for i, v in enumerate(verdicts):
            self.record(session_id, cert, v, elapsed_ms=timings[i] if timings else None)

    def attempt_stats(self, cert: str) -> dict[str, tuple[int, int]]:
        """question_id -> (correct_attempts, total_attempts)."""
        rows = self.conn.execute(
            "SELECT question_id, SUM(is_correct) c, COUNT(*) n FROM attempts "
            "WHERE cert=? GROUP BY question_id",
            (cert,),
        )
        return {r["question_id"]: (r["c"] or 0, r["n"]) for r in rows}

    def domain_stats(self, cert: str, limit_days: int | None = None) -> dict[int, tuple[int, int]]:
        sql = "SELECT domain, SUM(is_correct) c, COUNT(*) n FROM attempts WHERE cert=?"
        args: list[object] = [cert]
        if limit_days:
            sql += " AND answered_at >= datetime('now', ?)"
            args.append(f"-{limit_days} days")
        sql += " GROUP BY domain ORDER BY domain"
        return {r["domain"]: (r["c"] or 0, r["n"]) for r in self.conn.execute(sql, args)}

    def missed_question_ids(self, cert: str, limit: int = 500) -> list[str]:
        """Questions whose most recent attempt was wrong, worst-first."""
        rows = self.conn.execute(
            """
            SELECT question_id,
                   SUM(CASE WHEN is_correct=0 THEN 1 ELSE 0 END) misses,
                   MAX(answered_at) last_seen
            FROM attempts WHERE cert=?
            GROUP BY question_id
            HAVING misses > 0
            ORDER BY misses DESC, last_seen ASC
            LIMIT ?
            """,
            (cert, limit),
        )
        return [r["question_id"] for r in rows]

    def total_attempts(self, cert: str) -> int:
        return self.conn.execute("SELECT COUNT(*) n FROM attempts WHERE cert=?", (cert,)).fetchone()["n"]

    # ------------------------------------------------------------------- flags
    def set_flag(self, question_id: str, cert: str, note: str | None = None) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO flags (question_id, cert, note, created_at) VALUES (?,?,?,?)",
            (question_id, cert, note, _now()),
        )

    def clear_flag(self, question_id: str) -> None:
        self.conn.execute("DELETE FROM flags WHERE question_id=?", (question_id,))

    def flagged_ids(self, cert: str) -> list[str]:
        return [
            r["question_id"]
            for r in self.conn.execute(
                "SELECT question_id FROM flags WHERE cert=? ORDER BY created_at", (cert,)
            )
        ]

    # ------------------------------------------------------------------- cards
    def upsert_card(self, question_id: str, cert: str, payload: dict) -> None:
        self.conn.execute(
            """INSERT INTO cards (question_id, cert, due, state, step, stability, difficulty,
                                  reps, lapses, last_review, payload)
               VALUES (:question_id,:cert,:due,:state,:step,:stability,:difficulty,:reps,
                       :lapses,:last_review,:payload)
               ON CONFLICT(question_id) DO UPDATE SET
                   due=excluded.due, state=excluded.state, step=excluded.step,
                   stability=excluded.stability, difficulty=excluded.difficulty,
                   reps=excluded.reps, lapses=excluded.lapses,
                   last_review=excluded.last_review, payload=excluded.payload""",
            {"question_id": question_id, "cert": cert, **payload},
        )

    def get_card(self, question_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM cards WHERE question_id=?", (question_id,)).fetchone()
        return dict(row) if row else None

    def due_card_ids(self, cert: str, now: str | None = None, limit: int = 500) -> list[str]:
        return [
            r["question_id"]
            for r in self.conn.execute(
                "SELECT question_id FROM cards WHERE cert=? AND due <= ? ORDER BY due LIMIT ?",
                (cert, now or _now(), limit),
            )
        ]

    def card_counts(self, cert: str) -> dict[str, int]:
        due = self.conn.execute(
            "SELECT COUNT(*) n FROM cards WHERE cert=? AND due <= ?", (cert, _now())
        ).fetchone()["n"]
        total = self.conn.execute("SELECT COUNT(*) n FROM cards WHERE cert=?", (cert,)).fetchone()["n"]
        return {"due": due, "total": total}

    def close(self) -> None:
        self.conn.close()
