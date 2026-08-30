"""Grading. Deterministic, key-based, and never delegated to a language model."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from certdojo.core.models import CertSpec
from certdojo.core.sampler import PresentedQuestion


@dataclass(frozen=True)
class Verdict:
    """The outcome of one answered question."""

    question_id: str
    domain: int
    selected: frozenset[str]
    correct: frozenset[str]
    correct_count: int
    total_count: int
    #: All-or-nothing correctness — how AWS scores multiple-response items.
    is_correct: bool
    #: 0.0 to 1.0, used only where partial credit is explicitly enabled (practice/drill stats).
    partial: float
    skipped: bool

    @property
    def missed(self) -> frozenset[str]:
        return self.correct - self.selected

    @property
    def wrong(self) -> frozenset[str]:
        return self.selected - self.correct


def grade(question: PresentedQuestion, selected: Iterable[str]) -> Verdict:
    chosen = frozenset(s.strip().upper() for s in selected if s and s.strip())
    correct = question.correct_keys
    hits = len(chosen & correct)
    misses = len(chosen - correct)
    # Partial credit: credit for right picks, penalty for wrong ones, floored at zero.
    partial = max(0.0, (hits - misses) / len(correct)) if correct else 0.0
    return Verdict(
        question_id=question.id,
        domain=question.question.domain,
        selected=chosen,
        correct=correct,
        correct_count=hits,
        total_count=len(correct),
        is_correct=chosen == correct,
        partial=min(1.0, partial),
        skipped=not chosen,
    )


@dataclass
class ScoreReport:
    cert: CertSpec
    verdicts: list[Verdict] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.verdicts)

    @property
    def correct(self) -> int:
        return sum(1 for v in self.verdicts if v.is_correct)

    @property
    def skipped(self) -> int:
        return sum(1 for v in self.verdicts if v.skipped)

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0

    @property
    def partial_accuracy(self) -> float:
        return sum(v.partial for v in self.verdicts) / self.total if self.total else 0.0

    @property
    def scaled(self) -> int:
        return self.cert.scaled_score(self.correct, self.total)

    @property
    def passed(self) -> bool:
        return self.scaled >= self.cert.pass_scaled

    def by_domain(self) -> dict[int, tuple[int, int]]:
        """domain -> (correct, asked)."""
        out: dict[int, tuple[int, int]] = {}
        for v in self.verdicts:
            c, t = out.get(v.domain, (0, 0))
            out[v.domain] = (c + int(v.is_correct), t + 1)
        return dict(sorted(out.items()))

    def weak_domains(self, threshold: float = 0.7) -> list[int]:
        return [d for d, (c, t) in self.by_domain().items() if t and (c / t) < threshold]

    def weak_tags(self, limit: int = 8, questions_by_id: dict[str, object] | None = None) -> list[str]:
        """Tags that appear most often among wrong answers. Requires the source questions."""
        if not questions_by_id:
            return []
        counts: dict[str, int] = {}
        for v in self.verdicts:
            if v.is_correct:
                continue
            q = questions_by_id.get(v.question_id)
            for tag in getattr(q, "tags", []) or []:
                counts[tag] = counts.get(tag, 0) + 1
        return [t for t, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def report(cert: CertSpec, verdicts: Sequence[Verdict]) -> ScoreReport:
    return ScoreReport(cert=cert, verdicts=list(verdicts))
