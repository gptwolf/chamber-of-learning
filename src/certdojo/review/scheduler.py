"""Spaced repetition on top of FSRS-6.

Multiple-choice questions are not flashcards, so the mapping from an answer to an FSRS rating
is where the judgement lives:

* wrong or skipped        → Again
* right, but slowly       → Hard
* right                   → Good
* right and fast          → Easy

"Slow" is measured against a fixed budget derived from the real exam (90 minutes for 65
questions ≈ 83 s per question), not against the learner's own average, so the rating does not
drift as they speed up.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fsrs import Card, Rating, State
from fsrs import Scheduler as FsrsScheduler

from certdojo.core.bank import QuestionPool
from certdojo.core.scoring import Verdict
from certdojo.core.session import QuizSession
from certdojo.store import Repo

#: Seconds; roughly the per-question budget in the real exam.
PACE_BUDGET_S = 83.0
FAST_S = 25.0


def rating_for(verdict: Verdict, elapsed_ms: int | None) -> Rating:
    if verdict.skipped or not verdict.is_correct:
        return Rating.Again
    seconds = (elapsed_ms or 0) / 1000
    if seconds and seconds > PACE_BUDGET_S:
        return Rating.Hard
    if seconds and seconds <= FAST_S:
        return Rating.Easy
    return Rating.Good


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Scheduler:
    """Persists FSRS card state per question in the progress database."""

    def __init__(self, repo: Repo, cert: str, *, desired_retention: float = 0.9) -> None:
        self.repo = repo
        self.cert = cert
        self.fsrs = FsrsScheduler(desired_retention=desired_retention)

    # ------------------------------------------------------------------ cards
    def _load_card(self, question_id: str) -> tuple[Card, int, int]:
        row = self.repo.get_card(question_id)
        if not row or not row.get("payload"):
            return Card(), 0, 0
        try:
            card = Card.from_dict(json.loads(row["payload"]))
        except Exception:
            card = Card()
        return card, int(row.get("reps") or 0), int(row.get("lapses") or 0)

    def _save_card(self, question_id: str, card: Card, reps: int, lapses: int) -> None:
        payload = card.to_dict()
        self.repo.upsert_card(
            question_id,
            self.cert,
            {
                "due": card.due.astimezone(timezone.utc).isoformat(timespec="seconds"),
                "state": int(card.state),
                "step": card.step,
                "stability": card.stability,
                "difficulty": card.difficulty,
                "reps": reps,
                "lapses": lapses,
                "last_review": (
                    card.last_review.astimezone(timezone.utc).isoformat(timespec="seconds")
                    if card.last_review
                    else None
                ),
                "payload": json.dumps(payload, default=str),
            },
        )

    # ----------------------------------------------------------------- review
    def grade(self, question_id: str, verdict: Verdict, elapsed_ms: int | None = None) -> Card:
        card, reps, lapses = self._load_card(question_id)
        rating = rating_for(verdict, elapsed_ms)
        card, _log = self.fsrs.review_card(card, rating, review_datetime=_now())
        reps += 1
        if rating is Rating.Again:
            lapses += 1
        self._save_card(question_id, card, reps, lapses)
        return card

    def grade_session(self, session: QuizSession) -> int:
        graded = 0
        for pq in session.questions:
            verdict = session.verdict_for(pq)
            if verdict is None:
                continue
            self.grade(pq.id, verdict, session.timings.get(pq.id))
            graded += 1
        return graded

    # ------------------------------------------------------------------ queue
    def due(self, *, limit: int = 20, pool_ids: set[str] | None = None) -> list[str]:
        ids = self.repo.due_card_ids(self.cert, limit=limit * 3)
        if pool_ids is not None:
            ids = [qid for qid in ids if qid in pool_ids]
        return ids[:limit]

    def introduce(self, pool: QuestionPool, *, limit: int = 20) -> list[str]:
        """Start tracking questions that have no card yet, weakest domains first."""
        tracked = {
            row["question_id"]
            for row in self.repo.conn.execute("SELECT question_id FROM cards WHERE cert=?", (self.cert,))
        }
        stats = self.repo.domain_stats(self.cert)
        accuracy = {d: (c / n if n else 1.0) for d, (c, n) in stats.items()}
        fresh = [q for q in pool if q.id not in tracked]
        fresh.sort(key=lambda q: (accuracy.get(q.domain, 0.0), q.id))
        chosen = [q.id for q in fresh[:limit]]
        for question_id in chosen:
            card = Card()
            self._save_card(question_id, card, 0, 0)
        return chosen

    def forecast(self, days: int = 7) -> dict[str, int]:
        rows = self.repo.conn.execute(
            "SELECT date(due) d, COUNT(*) n FROM cards WHERE cert=? "
            "AND due <= datetime('now', ?) GROUP BY d ORDER BY d",
            (self.cert, f"+{days} days"),
        )
        return {r["d"]: r["n"] for r in rows}

    def summary(self) -> dict[str, int]:
        counts = self.repo.card_counts(self.cert)
        learning = self.repo.conn.execute(
            "SELECT COUNT(*) n FROM cards WHERE cert=? AND state=?",
            (self.cert, int(State.Learning)),
        ).fetchone()["n"]
        return {**counts, "learning": learning}
