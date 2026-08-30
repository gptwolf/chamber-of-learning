"""The study plan: what to learn next, and in what order.

Two layers, and the split matters. :func:`build_plan` is arithmetic over your own attempt
history — it always produces a plan, with no model, in milliseconds. :func:`refine_plan` lets
the tutor *reorder* that plan from a session it just watched; it can never invent a topic,
drop one, or change the arithmetic. A hallucinating model can make the order sillier. It
cannot make the plan wrong.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from certdojo.core.bank import QuestionPool
from certdojo.core.models import CertSpec, get_cert
from certdojo.learn.topics import Topic, load_map

if TYPE_CHECKING:
    from certdojo.store import Repo

#: Weight given to "you have barely seen this" versus "you get this wrong".
UNSEEN_FLOOR = 0.4
#: Priority added per question already due for review inside a topic, capped.
DUE_BONUS = 0.03
DUE_BONUS_CAP = 0.3
#: How urgent a topic you have never attempted is, on the same 0-1 scale as ``1 - accuracy``.
#: Below 1.0 on purpose: unknown material is urgent, but material you have *demonstrably*
#: failed is more urgent still.
UNKNOWN_GAP = 0.6
#: Domain weight is a tilt, not a verdict. Used raw it spans 0.12-0.34, so a domain-4 topic
#: you get every question wrong would still rank below an untouched domain-3 topic — which
#: makes the plan ignore the very evidence it exists to act on. Shifted, it spans 0.62-0.84.
WEIGHT_FLOOR = 0.5


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class PlanItem:
    topic_id: str
    title: str
    domain: int
    position: int
    status: str = "pending"  # pending | done
    priority: float = 0.0
    reason: str = ""
    question_count: int = 0
    completed_at: str | None = None

    @property
    def done(self) -> bool:
        return self.status == "done"


@dataclass
class Plan:
    cert: str
    items: list[PlanItem] = field(default_factory=list)
    generated_at: str = ""

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self.items)

    @property
    def pending(self) -> list[PlanItem]:
        return [i for i in self.items if not i.done]

    @property
    def done(self) -> list[PlanItem]:
        return [i for i in self.items if i.done]

    @property
    def next_up(self) -> PlanItem | None:
        return self.pending[0] if self.pending else None

    @property
    def progress(self) -> float:
        return len(self.done) / len(self.items) if self.items else 0.0

    def item(self, topic_id: str) -> PlanItem | None:
        return next((i for i in self.items if i.topic_id == topic_id), None)

    def renumber(self) -> Plan:
        for position, item in enumerate(self.items, 1):
            item.position = position
        return self

    def promote(self, topic_ids: list[str]) -> Plan:
        """Move the named pending topics to the front, keeping their relative order."""
        wanted = [t for t in topic_ids if (i := self.item(t)) is not None and not i.done]
        if not wanted:
            return self
        moved = [i for t in wanted if (i := self.item(t)) is not None]
        rest = [i for i in self.items if i not in moved]
        # Completed work stays where it is; only the pending tail is re-ordered.
        finished = [i for i in rest if i.done]
        self.items = finished + moved + [i for i in rest if not i.done]
        return self.renumber()


# --------------------------------------------------------------------------- build


@dataclass(frozen=True)
class TopicStanding:
    """What we know about a learner's grip on one topic."""

    topic: Topic
    total: int
    seen: int
    correct: int
    attempts: int
    due: int

    @property
    def accuracy(self) -> float:
        return self.correct / self.attempts if self.attempts else 0.0

    @property
    def coverage(self) -> float:
        return self.seen / self.total if self.total else 1.0

    def priority(self, cert: CertSpec) -> float:
        try:
            weight = cert.domain(self.topic.domain).weight
        except KeyError:
            weight = 0.1
        # Never practised reads as mostly-unknown, not as perfect — the whole point of a plan
        # is to send you at the material you have been avoiding.
        gap = 1.0 - self.accuracy if self.attempts else UNKNOWN_GAP
        unseen = UNSEEN_FLOOR + (1 - UNSEEN_FLOOR) * (1.0 - self.coverage)
        bonus = min(DUE_BONUS * self.due, DUE_BONUS_CAP)
        return (WEIGHT_FLOOR + weight) * gap * unseen + bonus

    def reason(self) -> str:
        if not self.attempts:
            return "not practised yet"
        if self.due:
            return f"{self.accuracy:.0%} correct · {self.due} due for review"
        return f"{self.accuracy:.0%} correct over {self.attempts} attempts"


def standings(cert: str, repo: Repo | None, pool: QuestionPool) -> list[TopicStanding]:
    topics = load_map(cert).topics
    stats = repo.attempt_stats(cert) if repo else {}
    due = set(repo.due_card_ids(cert, limit=5000)) if repo else set()

    out: list[TopicStanding] = []
    for topic in topics:
        ids = topic.question_ids(pool)
        seen = correct = attempts = 0
        for question_id in ids:
            hit = stats.get(question_id)
            if not hit:
                continue
            seen += 1
            correct += hit[0]
            attempts += hit[1]
        out.append(
            TopicStanding(
                topic=topic,
                total=len(ids),
                seen=seen,
                correct=correct,
                attempts=attempts,
                due=sum(1 for qid in ids if qid in due),
            )
        )
    return out


def build_plan(cert: str, repo: Repo | None, pool: QuestionPool, *, limit: int | None = None) -> Plan:
    """Order every topic by how much studying it would move your score.

    With no history there is nothing to be weak *at*, so the plan is simply the curriculum:
    the order the topics are written in, foundations first. Sending someone who has never
    opened the app straight into Databases because domain 3 carries the most marks would be
    arithmetically defensible and pedagogically useless.

    Once attempts exist, weakness leads and the curriculum is only the tiebreak, so the same
    history always produces the same plan.
    """
    spec = get_cert(cert)
    marks = standings(cert, repo, pool)
    cold = not any(s.attempts for s in marks)

    if cold:
        ordered = sorted(marks, key=lambda s: s.topic.order)
    else:
        scored = sorted(marks, key=lambda s: (-s.priority(spec), s.topic.order))
        ordered = _interleave(scored)

    items = [
        PlanItem(
            topic_id=s.topic.id,
            title=s.topic.title,
            domain=s.topic.domain,
            position=position,
            priority=round(s.priority(spec), 6),
            reason=s.reason(),
            question_count=s.total,
        )
        for position, s in enumerate(ordered[:limit] if limit else ordered, 1)
    ]
    return Plan(cert=cert, items=items, generated_at=_now())


def _interleave(items: list[TopicStanding]) -> list[TopicStanding]:
    """Avoid three topics from the same domain in a row.

    Blocked practice feels more organised and retains worse than interleaved practice, so the
    plan spreads domains out — but only by *local* swaps, so a genuinely urgent topic never
    drops far down the list.
    """
    remaining = list(items)
    out: list[TopicStanding] = []
    while remaining:
        recent = [s.topic.domain for s in out[-2:]]
        pick = 0
        if len(recent) == 2 and recent[0] == recent[1]:
            for index, candidate in enumerate(remaining[:3]):
                if candidate.topic.domain != recent[-1]:
                    pick = index
                    break
        out.append(remaining.pop(pick))
    return out


# -------------------------------------------------------------------------- refine


def refine_plan(plan: Plan, advice: str, *, cert: str | None = None) -> tuple[Plan, list[str]]:
    """Promote the topics an advice paragraph actually names. Returns (plan, promoted ids).

    The tutor writes prose, not JSON, and asking a small local model for structured output is
    a reliable way to get neither. So we read its prose for topic titles and keywords we
    already know, and ignore everything else it says about ordering.
    """
    text = advice.lower()
    if not text.strip():
        return plan, []

    topic_map = load_map(cert or plan.cert)
    hits: list[tuple[int, str]] = []
    for item in plan.pending:
        topic = topic_map.get(item.topic_id)
        if topic is None:
            continue
        needles = [topic.title.lower(), *(k.lower() for k in topic.keywords[:12])]
        position = min((text.find(n) for n in needles if n and n in text), default=-1)
        if position >= 0:
            hits.append((position, item.topic_id))

    hits.sort()
    promoted = [topic_id for _pos, topic_id in hits]
    return plan.promote(promoted), promoted


# ---------------------------------------------------------------------- persistence


def save(plan: Plan, repo: Repo) -> Plan:
    repo.save_plan(
        plan.cert,
        [
            {
                "topic_id": i.topic_id,
                "title": i.title,
                "domain": i.domain,
                "position": i.position,
                "status": i.status,
                "priority": i.priority,
                "reason": i.reason,
                "question_count": i.question_count,
                "completed_at": i.completed_at,
            }
            for i in plan.items
        ],
        plan.generated_at or _now(),
    )
    return load(plan.cert, repo) or plan


def load(cert: str, repo: Repo | None) -> Plan | None:
    if repo is None:
        return None
    stored = repo.get_plan(cert)
    if stored is None:
        return None
    generated_at, rows = stored
    return Plan(
        cert=cert,
        generated_at=generated_at,
        items=[
            PlanItem(
                topic_id=r["topic_id"],
                title=r["title"],
                domain=r["domain"],
                position=r["position"],
                status=r["status"],
                priority=r["priority"],
                reason=r["reason"],
                question_count=r["question_count"],
                completed_at=r["completed_at"],
            )
            for r in rows
        ],
    )


def current(cert: str, repo: Repo | None, pool: QuestionPool, *, rebuild: bool = False) -> Plan:
    """The learner's plan: the stored one, or a fresh one built and stored on first use."""
    if not rebuild:
        existing = load(cert, repo)
        if existing is not None and existing.items:
            return existing
    plan = build_plan(cert, repo, pool)
    if repo is not None:
        plan = save(plan, repo)
    return plan


def advise(tutor: Any, score: Any, session: Any) -> str:
    """Ask the tutor what to study next. Returns '' when there is no tutor or it fails."""
    if tutor is None:
        return ""
    misses = [
        (pq.stem, ", ".join(sorted(v.correct)))
        for pq in session.questions
        if (v := session.verdict_for(pq)) and not v.is_correct
    ]
    try:
        return tutor.weak_spots(score, misses)
    except Exception:  # the tutor is never on the critical path
        return ""
