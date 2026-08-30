"""The topic map: the link between a study note, an exam domain and the questions on it.

Nothing else in certdojo connects those three. The map is data (``data/topics/<cert>.toml``,
overridable from the config directory) for the same reason ``profiles.toml`` is: nothing
should branch on a topic id.

Question selection is deliberately *not* tag-driven. The vendored banks carry almost no usable
tags — 1,142 of the 1,561 questions are tagged only ``exam-<n>`` by their upstream numbering —
so a topic finds its questions by scoring keyword hits inside its own exam domain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

try:  # py311+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - py310
    import tomli as tomllib  # type: ignore[no-redef]

from certdojo import paths
from certdojo.core.bank import QuestionPool
from certdojo.core.models import Question
from certdojo.learn.notes import NoteDoc, Section

PACKAGE_TOPICS = paths.PACKAGE_DATA / "topics"

#: A question needs at least this much keyword evidence before a topic claims it. One hit is
#: enough because the keyword lists are already domain-scoped and deliberately specific;
#: ranking, not the threshold, is what keeps a lesson's questions on topic.
MIN_SCORE = 1.0
#: The bar for a question filed under a *different* domain (see :attr:`Topic.claims`). Higher,
#: because one generic hit — "Region", "latency", "cost" — should not let a topic reach across
#: the blueprint and drag in half of another domain. Borrowing needs corroboration.
BORROWED_MIN_SCORE = 2.0


class TopicError(RuntimeError):
    pass


@dataclass(frozen=True)
class Topic:
    id: str
    title: str
    domain: int
    notes: tuple[str, ...]
    sections: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    #: Extra domains this topic may take questions from, on top of its own.
    #:
    #: The banks' domain labels are heuristic — most come from ``banks/classify.py`` matching
    #: keywords, not from the exam blueprint — so a CloudFront pricing question can be filed
    #: under Security and a migration service under Cloud Concepts. Refusing to teach those
    #: questions would mean mirroring the classifier's mistakes in the curriculum. ``domain``
    #: still decides where the topic is grouped and how the plan weights it.
    claims: tuple[int, ...] = ()
    cert: str = ""
    #: Position in the file, which *is* the teaching order: foundations before the services
    #: that assume them. The study plan follows it until your attempt history says otherwise.
    order: int = 0

    @property
    def claim_domains(self) -> tuple[int, ...]:
        """Every domain this topic may draw from, its own first."""
        return (self.domain, *(d for d in self.claims if d != self.domain))

    # ------------------------------------------------------------------- notes
    def docs(self) -> list[NoteDoc]:
        out = []
        for filename in self.notes:
            try:
                out.append(NoteDoc.load(self.cert, filename))
            except FileNotFoundError:
                continue
        return out

    def read(self) -> list[tuple[NoteDoc, tuple[Section, ...]]]:
        """The sections this topic teaches, grouped by source document."""
        pairs = []
        for doc in self.docs():
            chosen = doc.select(self.sections)
            if chosen:
                pairs.append((doc, chosen))
        return pairs

    def section_count(self) -> int:
        return sum(len(sections) for _doc, sections in self.read())

    def study_text(self, limit: int = 6000) -> str:
        """Flattened prose, for grounding a lesson without a round trip through FTS5."""
        parts: list[str] = []
        budget = limit
        for _doc, sections in self.read():
            for section in sections:
                if section.is_empty:
                    continue
                block = f"{section.heading}\n{section.body}"
                if len(block) > budget:
                    parts.append(block[:budget])
                    return "\n\n".join(parts)
                parts.append(block)
                budget -= len(block)
        return "\n\n".join(parts)

    # --------------------------------------------------------------- questions
    def score(self, question: Question) -> float:
        """How strongly this topic owns a question. 0 means not ours."""
        if question.domain not in self.claim_domains:
            return 0.0
        total = 0.0
        if self.tags:
            wanted = {t.lower() for t in self.tags}
            total += 3.0 * len(wanted & {t.lower() for t in question.tags})
        haystack = _haystack(question)
        for prefilter, pattern in _patterns(self.keywords):
            if prefilter and prefilter not in haystack:
                continue
            if pattern.search(haystack):
                total += 1.0
        return total

    def question_ids(self, pool: QuestionPool, *, limit: int | None = None) -> list[str]:
        return [q.id for q in self.questions(pool, limit=limit)]

    def questions(self, pool: QuestionPool, *, limit: int | None = None) -> list[Question]:
        """Questions this topic teaches, strongest match first, then by id for determinism.

        Questions filed under the topic's own domain sort ahead of equally-scoring ones
        borrowed from another, so a lesson's first five stay squarely on the blueprint.

        Cached per pool: the Learn screen asks all 27 topics on every open and on every
        return from a lesson, and scoring the whole bank each time is a visible pause.
        """
        key = (self.cert, self.id, _fingerprint(pool))
        chosen = _MATCHES.get(key)
        if chosen is None:
            keep = [
                (score, q)
                for q in pool.filter(domains=list(self.claim_domains))
                if (score := self.score(q)) >= self.threshold_for(q)
            ]
            keep.sort(key=lambda pair: (-pair[0], pair[1].domain != self.domain, pair[1].id))
            chosen = tuple(q for _s, q in keep)
            if len(_MATCHES) > 512:  # one entry per topic per pool; only banks change the key
                _MATCHES.clear()
            _MATCHES[key] = chosen
        return list(chosen[:limit] if limit else chosen)

    def threshold_for(self, question: Question) -> float:
        return MIN_SCORE if question.domain == self.domain else BORROWED_MIN_SCORE

    def owns(self, question: Question) -> bool:
        return self.score(question) >= self.threshold_for(question)


@dataclass(frozen=True)
class TopicMap:
    cert: str
    topics: tuple[Topic, ...]
    path: Path | None = None
    #: topic id -> Topic, built once.
    _index: dict[str, Topic] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._index.update({t.id: t for t in self.topics})

    def __len__(self) -> int:
        return len(self.topics)

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self.topics)

    def get(self, topic_id: str) -> Topic | None:
        return self._index.get(topic_id.strip().lower())

    def for_domain(self, number: int) -> list[Topic]:
        return [t for t in self.topics if t.domain == number]

    def by_domain(self) -> dict[int, list[Topic]]:
        out: dict[int, list[Topic]] = {}
        for topic in self.topics:
            out.setdefault(topic.domain, []).append(topic)
        return dict(sorted(out.items()))

    def unclaimed(self, pool: QuestionPool) -> list[Question]:
        """Questions no topic teaches. Learn mode is only honest when this is empty.

        A question here is reachable from every quiz mode but from no lesson, which is exactly
        the material someone who "doesn't know any of this" would never be taught.
        """
        owned = {qid for topic in self.topics for qid in topic.question_ids(pool)}
        return [q for q in pool if q.id not in owned]

    def for_question(self, question: Question) -> Topic | None:
        """The single best topic for a question, or None when nothing claims it.

        A topic that owns the question's own domain wins a tie against one that merely
        borrows from it.
        """
        best: Topic | None = None
        best_key = (0.0, False)
        for topic in self.topics:
            if not topic.owns(question):
                continue
            key = (topic.score(question), question.domain == topic.domain)
            if key > best_key:
                best, best_key = topic, key
        return best


def topic_search_paths(cert: str) -> list[Path]:
    """User overrides win, exactly like profiles.toml."""
    return [paths.config_dir() / "topics" / f"{cert}.toml", PACKAGE_TOPICS / f"{cert}.toml"]


@lru_cache(maxsize=8)
def load_map(cert: str) -> TopicMap:
    for path in topic_search_paths(cert):
        if path.is_file():
            return _parse(cert, path)
    raise TopicError(
        f"no topic map for {cert!r}. Searched: " + ", ".join(str(p) for p in topic_search_paths(cert))
    )


def load_topics(cert: str) -> list[Topic]:
    return list(load_map(cert).topics)


def topics_for_domain(cert: str, number: int) -> list[Topic]:
    return load_map(cert).for_domain(number)


def topic_by_id(cert: str, topic_id: str) -> Topic | None:
    return load_map(cert).get(topic_id)


def _parse(cert: str, path: Path) -> TopicMap:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise TopicError(f"{path}: cannot read topic map ({exc})") from exc

    entries = raw.get("topics")
    if not isinstance(entries, list) or not entries:
        raise TopicError(f"{path}: no [[topics]] entries")

    topics: list[Topic] = []
    seen: set[str] = set()
    for order, entry in enumerate(entries, 1):
        topic_id = str(entry.get("id", "")).strip().lower()
        if not topic_id:
            raise TopicError(f"{path}: a topic is missing its id")
        if topic_id in seen:
            raise TopicError(f"{path}: duplicate topic id {topic_id!r}")
        seen.add(topic_id)
        notes = tuple(str(n) for n in entry.get("notes", ()))
        if not notes:
            raise TopicError(f"{path}: topic {topic_id!r} references no study notes")
        topics.append(
            Topic(
                id=topic_id,
                title=str(entry.get("title") or topic_id),
                domain=int(entry.get("domain", 0)),
                notes=notes,
                sections=tuple(str(s) for s in entry.get("sections", ())),
                tags=tuple(str(t) for t in entry.get("tags", ())),
                keywords=tuple(str(k) for k in entry.get("keywords", ())),
                claims=tuple(int(d) for d in entry.get("claims", ())),
                cert=cert,
                order=order,
            )
        )
    return TopicMap(cert=cert, topics=tuple(topics), path=path)


#: Lowercased stem+options+explanation per question id. Every topic scans every question in
#: the domains it claims, so without this the same ~1 KB string is rebuilt 27 times per
#: question — which is most of the cost of drawing the Learn screen.
_HAYSTACKS: dict[str, str] = {}

#: (cert, topic id, pool fingerprint) -> the topic's ranked questions.
_MATCHES: dict[tuple[str, str, str], tuple[Question, ...]] = {}


def _fingerprint(pool: QuestionPool) -> str:
    """Cheap identity for a pool. Banks are immutable once loaded, so size plus the first and
    last ids is enough to tell two different pools apart without hashing 1,500 questions."""
    if not pool.questions:
        return f"{pool.cert}:0"
    return f"{pool.cert}:{len(pool.questions)}:{pool.questions[0].id}:{pool.questions[-1].id}"


def _haystack(question: Question) -> str:
    cached = _HAYSTACKS.get(question.id)
    if cached is not None:
        return cached
    parts = [question.stem, *(o.text for o in question.options)]
    if question.explanation:
        parts.append(question.explanation)
    text = " ".join(parts).lower()
    if len(_HAYSTACKS) > 20_000:  # a runaway guard, not a real bound — banks are ~1.5k
        _HAYSTACKS.clear()
    _HAYSTACKS[question.id] = text
    return text


@lru_cache(maxsize=256)
def _patterns(keywords: tuple[str, ...]) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Word-boundary matchers, cached per keyword tuple, each with a cheap prefilter.

    Bare ``re.escape`` would let "S3" match "S3x" and "IAM" match "MIAMI"; the boundaries are
    relaxed at the edges so hyphenated and possessive forms still hit.

    The prefilter is the keyword's longest space-free run — a *necessary* condition for the
    pattern to match, testable with a plain substring search. Nearly every keyword is absent
    from nearly every question, and ``in`` is an order of magnitude cheaper than ``search``,
    so this skips almost all of the regex work without changing a single score.
    """
    out = []
    for keyword in keywords:
        lowered = keyword.lower()
        escaped = re.escape(lowered).replace(r"\ ", r"[\s\-]+")
        left = r"\b" if keyword[:1].isalnum() else ""
        right = r"\b" if keyword[-1:].isalnum() else ""
        # Split on space only: the pattern allows space-or-hyphen there, so a run containing
        # no space is literal text the haystack must contain verbatim.
        runs = [run for run in lowered.split(" ") if run]
        prefilter = max(runs, key=len) if runs else ""
        out.append((prefilter, re.compile(f"{left}{escaped}{right}")))
    return tuple(out)
