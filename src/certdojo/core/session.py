"""UI-agnostic quiz engine shared by the CLI and the TUI."""

from __future__ import annotations

import random
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from certdojo.core.bank import QuestionPool, load_pool
from certdojo.core.models import CertSpec, Question, get_cert
from certdojo.core.sampler import PresentedQuestion, present, sample_exam, sample_practice
from certdojo.core.scoring import ScoreReport, Verdict, grade, report
from certdojo.store import Repo

Mode = Literal["practice", "exam", "review", "drill", "listen"]

DEFAULT_COUNT = 20


@dataclass
class SessionConfig:
    cert: str = "clf-c02"
    mode: Mode = "practice"
    #: None means "use the mode's natural length" — the full paper for exams, 20 otherwise.
    count: int | None = None
    seed: int | None = None
    domains: Sequence[int] | None = None
    tags: Sequence[str] | None = None
    search: str | None = None
    banks: Sequence[str] | None = None
    shuffle_options: bool = True
    #: Practice/drill show the answer as you go; exam withholds until the end.
    immediate_feedback: bool = True
    time_limit_s: int | None = None
    #: Restrict to previously missed questions (review mode).
    missed_only: bool = False
    flagged_only: bool = False
    question_ids: Sequence[str] | None = None


@dataclass
class QuizSession:
    """Holds the questions, the learner's answers, and the clock."""

    cert: CertSpec
    config: SessionConfig
    questions: list[PresentedQuestion]
    seed: int
    pool: QuestionPool
    answers: dict[str, frozenset[str]] = field(default_factory=dict)
    flags: set[str] = field(default_factory=set)
    timings: dict[str, int] = field(default_factory=dict)
    index: int = 0
    started_at: float = field(default_factory=time.monotonic)
    _question_start: float = field(default_factory=time.monotonic)
    finished: bool = False

    # ------------------------------------------------------------------ cursor
    def __len__(self) -> int:
        return len(self.questions)

    @property
    def current(self) -> PresentedQuestion:
        return self.questions[self.index]

    @property
    def position(self) -> tuple[int, int]:
        return self.index + 1, len(self.questions)

    @property
    def answered_count(self) -> int:
        return len(self.answers)

    def goto(self, index: int) -> None:
        self.index = max(0, min(index, len(self.questions) - 1))
        self._question_start = time.monotonic()

    def next(self) -> bool:
        if self.index + 1 >= len(self.questions):
            return False
        self.goto(self.index + 1)
        return True

    def prev(self) -> bool:
        if self.index == 0:
            return False
        self.goto(self.index - 1)
        return True

    def next_unanswered(self) -> int | None:
        for i, q in enumerate(self.questions):
            if q.id not in self.answers:
                return i
        return None

    # ------------------------------------------------------------------ answer
    def answer(self, keys: Sequence[str] | frozenset[str]) -> Verdict:
        """Record an answer for the current question and return its verdict."""
        q = self.current
        chosen = frozenset(k.strip().upper() for k in keys if k and k.strip())
        self.answers[q.id] = chosen
        self.timings[q.id] = int((time.monotonic() - self._question_start) * 1000)
        return grade(q, chosen)

    def verdict_for(self, question: PresentedQuestion) -> Verdict | None:
        if question.id not in self.answers:
            return None
        return grade(question, self.answers[question.id])

    def toggle_flag(self, question_id: str | None = None) -> bool:
        qid = question_id or self.current.id
        if qid in self.flags:
            self.flags.discard(qid)
            return False
        self.flags.add(qid)
        return True

    # ------------------------------------------------------------------- clock
    @property
    def elapsed_s(self) -> float:
        return time.monotonic() - self.started_at

    @property
    def remaining_s(self) -> float | None:
        if self.config.time_limit_s is None:
            return None
        return max(0.0, self.config.time_limit_s - self.elapsed_s)

    @property
    def expired(self) -> bool:
        remaining = self.remaining_s
        return remaining is not None and remaining <= 0

    # ------------------------------------------------------------------ finish
    def verdicts(self) -> list[Verdict]:
        return [grade(q, self.answers.get(q.id, frozenset())) for q in self.questions]

    def finish(self) -> ScoreReport:
        self.finished = True
        return report(self.cert, self.verdicts())

    def persist(self, repo: Repo, session_id: str, score: ScoreReport) -> None:
        for q in self.questions:
            verdict = grade(q, self.answers.get(q.id, frozenset()))
            repo.record(
                session_id,
                self.cert.code,
                verdict,
                elapsed_ms=self.timings.get(q.id),
                flagged=q.id in self.flags,
            )
        for qid in self.flags:
            repo.set_flag(qid, self.cert.code)
        repo.finish_session(
            session_id,
            question_count=len(self.questions),
            correct=score.correct,
            scaled=score.scaled if self.config.mode == "exam" else None,
            passed=score.passed if self.config.mode == "exam" else None,
            duration_ms=int(self.elapsed_s * 1000),
        )


def build_session(config: SessionConfig, repo: Repo | None = None) -> QuizSession:
    """Resolve config into a concrete, seeded session."""
    cert = get_cert(config.cert)
    seed = config.seed if config.seed is not None else random.SystemRandom().randrange(2**31)
    rng = random.Random(seed)

    pool = load_pool(cert.code, only=config.banks)
    filtered = pool.filter(
        domains=config.domains,
        tags=config.tags,
        search=config.search,
        ids=config.question_ids,
    )

    ordered: list[Question] | None = None
    if config.missed_only or config.flagged_only:
        if repo is None:
            raise ValueError("missed_only/flagged_only require a Repo")
        wanted = repo.missed_question_ids(cert.code) if config.missed_only else repo.flagged_ids(cert.code)
        by_id = filtered.by_id
        ordered = [by_id[qid] for qid in wanted if qid in by_id]
        if not ordered:
            raise ValueError(
                "nothing to review yet — answer some questions first"
                if config.missed_only
                else "no flagged questions yet"
            )

    count = config.count or (cert.exam_questions if config.mode == "exam" else DEFAULT_COUNT)

    if config.mode == "exam":
        questions = sample_exam(
            filtered,
            cert,
            rng,
            count=count,
            shuffle_options=config.shuffle_options,
        )
    elif ordered is not None:
        questions = [present(q, rng, shuffle_options=config.shuffle_options) for q in ordered[:count]]
    else:
        questions = sample_practice(filtered, rng, count=count, shuffle_options=config.shuffle_options)

    if not questions:
        raise ValueError("no questions matched those filters")

    return QuizSession(cert=cert, config=config, questions=questions, seed=seed, pool=filtered)
