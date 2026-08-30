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

    # -------------------------------------------------------------- study plan
    def save_plan(self, cert: str, items: Iterable[dict], generated_at: str | None = None) -> None:
        """Replace the stored plan wholesale, but keep what has already been completed.

        A plan is rebuilt whenever your stats move, and losing your ticks every time would
        make the checklist worthless. Completion is a fact about you; ordering is a suggestion.
        """
        done = self.completed_topics(cert)
        self.conn.execute(
            "INSERT INTO plans (cert, generated_at) VALUES (?,?) "
            "ON CONFLICT(cert) DO UPDATE SET generated_at=excluded.generated_at",
            (cert, generated_at or _now()),
        )
        self.conn.execute("DELETE FROM plan_items WHERE cert=?", (cert,))
        for item in items:
            topic_id = item["topic_id"]
            completed_at = done.get(topic_id) or item.get("completed_at")
            self.conn.execute(
                """INSERT INTO plan_items (cert, topic_id, title, domain, position, status,
                       priority, reason, question_count, completed_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    cert,
                    topic_id,
                    item["title"],
                    item["domain"],
                    item["position"],
                    "done" if completed_at else item.get("status", "pending"),
                    item.get("priority", 0.0),
                    item.get("reason", ""),
                    item.get("question_count", 0),
                    completed_at,
                ),
            )

    def get_plan(self, cert: str) -> tuple[str, list[dict]] | None:
        row = self.conn.execute("SELECT generated_at FROM plans WHERE cert=?", (cert,)).fetchone()
        if row is None:
            return None
        items = [
            dict(r)
            for r in self.conn.execute("SELECT * FROM plan_items WHERE cert=? ORDER BY position", (cert,))
        ]
        return row["generated_at"], items

    def completed_topics(self, cert: str) -> dict[str, str]:
        return {
            r["topic_id"]: r["completed_at"]
            for r in self.conn.execute(
                "SELECT topic_id, completed_at FROM plan_items WHERE cert=? AND status='done'",
                (cert,),
            )
        }

    def mark_topic_done(self, cert: str, topic_id: str, *, done: bool = True) -> None:
        self.conn.execute(
            "UPDATE plan_items SET status=?, completed_at=? WHERE cert=? AND topic_id=?",
            ("done" if done else "pending", _now() if done else None, cert, topic_id),
        )

    def clear_plan(self, cert: str) -> None:
        self.conn.execute("DELETE FROM plan_items WHERE cert=?", (cert,))
        self.conn.execute("DELETE FROM plans WHERE cert=?", (cert,))

    # ----------------------------------------------------------------- lessons
    def start_lesson(self, cert: str, topic_id: str) -> int:
        cursor = self.conn.execute(
            "INSERT INTO lessons (cert, topic_id, started_at) VALUES (?,?,?)",
            (cert, topic_id, _now()),
        )
        return int(cursor.lastrowid or 0)

    def finish_lesson(self, lesson_id: int, *, checks: int, correct: int) -> None:
        self.conn.execute(
            "UPDATE lessons SET finished_at=?, checks=?, correct=? WHERE id=?",
            (_now(), checks, correct, lesson_id),
        )

    def lesson_stats(self, cert: str) -> dict[str, tuple[int, int]]:
        """topic_id -> (correct checks, total checks) across every finished lesson."""
        rows = self.conn.execute(
            "SELECT topic_id, SUM(correct) c, SUM(checks) n FROM lessons "
            "WHERE cert=? AND finished_at IS NOT NULL GROUP BY topic_id",
            (cert,),
        )
        return {r["topic_id"]: (r["c"] or 0, r["n"] or 0) for r in rows}

    def card_counts(self, cert: str) -> dict[str, int]:
        due = self.conn.execute(
            "SELECT COUNT(*) n FROM cards WHERE cert=? AND due <= ?", (cert, _now())
        ).fetchone()["n"]
        total = self.conn.execute("SELECT COUNT(*) n FROM cards WHERE cert=?", (cert,)).fetchone()["n"]
        return {"due": due, "total": total}

    def close(self) -> None:
        self.conn.close()
