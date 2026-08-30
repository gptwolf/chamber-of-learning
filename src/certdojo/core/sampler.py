"""Question selection and presentation.

Two independent shuffles happen here:

* **order** — which questions appear, and in what sequence;
* **options** — the letter each option is shown under, with the answer key remapped so
  grading stays correct.

Both are driven by a single seeded ``random.Random`` so ``--seed`` reproduces a session
exactly, which is what makes bug reports and "give me that exam again" possible.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from certdojo.core.bank import QuestionPool
from certdojo.core.models import CertSpec, Question

DISPLAY_KEYS = "ABCDEFGH"


@dataclass(frozen=True)
class PresentedOption:
    """An option as the learner sees it, remembering where it came from."""

    key: str  # display letter, always sequential from A
    text: str
    source_key: str  # the key inside the Question


@dataclass(frozen=True)
class PresentedQuestion:
    question: Question
    options: tuple[PresentedOption, ...]

    @property
    def id(self) -> str:
        return self.question.id

    @property
    def stem(self) -> str:
        return self.question.stem

    @property
    def is_multi(self) -> bool:
        return self.question.type == "multi"

    @property
    def required_choices(self) -> int:
        return len(self.question.answer_keys)

    @property
    def correct_keys(self) -> frozenset[str]:
        """Correct answers expressed in *display* letters."""
        source = set(self.question.answer_keys)
        return frozenset(o.key for o in self.options if o.source_key in source)

    def option(self, key: str) -> PresentedOption:
        for opt in self.options:
            if opt.key == key.upper():
                return opt
        raise KeyError(key)


def present(question: Question, rng: random.Random, *, shuffle_options: bool = True) -> PresentedQuestion:
    """Render a question for display, optionally shuffling its options."""
    order = list(question.options)
    if shuffle_options and question.shuffle_options:
        rng.shuffle(order)
    options = tuple(
        PresentedOption(key=DISPLAY_KEYS[i], text=opt.text, source_key=opt.key) for i, opt in enumerate(order)
    )
    return PresentedQuestion(question=question, options=options)


def _largest_remainder(total: int, weights: dict[int, float]) -> dict[int, int]:
    """Apportion ``total`` items across weighted buckets without drift.

    Plain rounding of 65 questions across 24/30/34/12 % loses or gains an item; the largest
    remainder method hands the leftovers to the buckets with the biggest fractional parts.
    """
    if total <= 0 or not weights:
        return dict.fromkeys(weights, 0)
    scale = sum(weights.values())
    exact = {k: total * (w / scale) for k, w in weights.items()}
    base = {k: int(v) for k, v in exact.items()}
    remaining = total - sum(base.values())
    order = sorted(exact, key=lambda k: (-(exact[k] - base[k]), k))
    for k in order[:remaining]:
        base[k] += 1
    return base


def domain_quota(cert: CertSpec, count: int, available: dict[int, int]) -> dict[int, int]:
    """How many questions to draw per domain, capped by what the pool actually holds.

    Any shortfall in one domain is redistributed to the domains that still have questions,
    so a thin bank still yields a full-length exam.
    """
    weights = {d.number: d.weight for d in cert.domains}
    quota = _largest_remainder(count, weights)
    shortfall = 0
    for domain, want in quota.items():
        have = available.get(domain, 0)
        if want > have:
            shortfall += want - have
            quota[domain] = have
    while shortfall > 0:
        spare = {d: available.get(d, 0) - quota.get(d, 0) for d in quota}
        candidates = [d for d, s in spare.items() if s > 0]
        if not candidates:
            break
        # Give leftovers to the heaviest domains first, deterministically.
        candidates.sort(key=lambda d: (-weights[d], d))
        for domain in candidates:
            if shortfall == 0:
                break
            quota[domain] += 1
            shortfall -= 1
    return quota


def sample_exam(
    pool: QuestionPool,
    cert: CertSpec,
    rng: random.Random,
    *,
    count: int | None = None,
    shuffle_options: bool = True,
) -> list[PresentedQuestion]:
    """Build a domain-weighted paper matching the certification blueprint."""
    count = count or cert.exam_questions
    by_domain: dict[int, list[Question]] = {}
    for q in pool:
        by_domain.setdefault(q.domain, []).append(q)
    for questions in by_domain.values():
        questions.sort(key=lambda q: q.id)  # stable input order -> reproducible sampling

    quota = domain_quota(cert, count, {d: len(v) for d, v in by_domain.items()})
    chosen: list[Question] = []
    for domain in sorted(quota):
        take = quota[domain]
        if take:
            chosen.extend(rng.sample(by_domain[domain], take))
    rng.shuffle(chosen)
    return [present(q, rng, shuffle_options=shuffle_options) for q in chosen]


def sample_practice(
    pool: QuestionPool,
    rng: random.Random,
    *,
    count: int,
    shuffle_options: bool = True,
    order: Sequence[Question] | None = None,
) -> list[PresentedQuestion]:
    """Draw ``count`` questions in random order from whatever the pool already holds.

    ``order`` lets a caller supply a pre-ranked list (e.g. the FSRS due queue) whose sequence
    must be preserved; only the options are then shuffled.
    """
    if order is not None:
        chosen = list(order)[:count]
    else:
        questions = sorted(pool.questions, key=lambda q: q.id)
        chosen = rng.sample(questions, min(count, len(questions)))
        rng.shuffle(chosen)
    return [present(q, rng, shuffle_options=shuffle_options) for q in chosen]
