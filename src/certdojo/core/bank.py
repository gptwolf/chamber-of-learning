"""Loading, merging, validating and filtering question banks."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from certdojo import paths
from certdojo.core.models import Question, Source

SCHEMA_VERSION = 1


class BankFile(BaseModel):
    """On-disk representation of a bank. One JSON file per source per certification."""

    schema_version: int = Field(default=SCHEMA_VERSION, alias="schema")
    cert: str
    name: str
    description: str | None = None
    source: Source
    questions: list[Question]

    model_config = {"populate_by_name": True}


@dataclass(frozen=True)
class LoadedBank:
    name: str
    path: Path
    cert: str
    source: Source
    questions: tuple[Question, ...]

    @property
    def count(self) -> int:
        return len(self.questions)


class BankError(RuntimeError):
    pass


def bank_search_paths() -> list[Path]:
    """Package-shipped banks first, then user-imported ones (later wins on id clash)."""
    return [paths.PACKAGE_BANKS, paths.user_banks_dir()]


def discover(cert: str | None = None) -> list[Path]:
    found: list[Path] = []
    for root in bank_search_paths():
        if not root.exists():
            continue
        globs = f"{cert}/*.json" if cert else "*/*.json"
        found.extend(sorted(root.glob(globs)))
    return found


def load_file(path: Path) -> LoadedBank:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BankError(f"{path}: cannot read bank ({exc})") from exc
    try:
        parsed = BankFile.model_validate(raw)
    except ValidationError as exc:
        raise BankError(f"{path}: invalid bank\n{exc}") from exc
    if parsed.schema_version != SCHEMA_VERSION:
        raise BankError(f"{path}: schema {parsed.schema_version}, expected {SCHEMA_VERSION}")
    return LoadedBank(
        name=parsed.name,
        path=path,
        cert=parsed.cert,
        source=parsed.source,
        questions=tuple(parsed.questions),
    )


def load_banks(cert: str, only: Sequence[str] | None = None) -> list[LoadedBank]:
    banks: list[LoadedBank] = []
    for path in discover(cert):
        bank = load_file(path)
        if bank.cert != cert:
            continue
        if only and bank.name not in only:
            continue
        banks.append(bank)
    return banks


def dedupe(questions: Iterable[Question]) -> list[Question]:
    """Drop questions whose normalized stem+options already appeared (first one wins)."""
    seen: set[str] = set()
    out: list[Question] = []
    for q in questions:
        h = q.content_hash
        if h in seen:
            continue
        seen.add(h)
        out.append(q)
    return out


@dataclass
class QuestionPool:
    """The merged, deduped set of questions available for a certification."""

    cert: str
    questions: tuple[Question, ...]
    banks: tuple[LoadedBank, ...]

    def __len__(self) -> int:
        return len(self.questions)

    def __iter__(self) -> Iterator[Question]:
        return iter(self.questions)

    @property
    def by_id(self) -> dict[str, Question]:
        return {q.id: q for q in self.questions}

    def filter(
        self,
        *,
        domains: Sequence[int] | None = None,
        tags: Sequence[str] | None = None,
        types: Sequence[str] | None = None,
        search: str | None = None,
        ids: Sequence[str] | None = None,
    ) -> QuestionPool:
        qs = list(self.questions)
        if domains:
            wanted = set(domains)
            qs = [q for q in qs if q.domain in wanted]
        if tags:
            wanted_tags = {t.lower() for t in tags}
            qs = [q for q in qs if wanted_tags & {t.lower() for t in q.tags}]
        if types:
            wanted_types = set(types)
            qs = [q for q in qs if q.type in wanted_types]
        if search:
            needle = search.lower()
            qs = [
                q for q in qs if needle in q.stem.lower() or any(needle in o.text.lower() for o in q.options)
            ]
        if ids is not None:
            wanted_ids = set(ids)
            qs = [q for q in qs if q.id in wanted_ids]
        return QuestionPool(cert=self.cert, questions=tuple(qs), banks=self.banks)

    def domain_counts(self) -> dict[int, int]:
        counts: dict[int, int] = {}
        for q in self.questions:
            counts[q.domain] = counts.get(q.domain, 0) + 1
        return dict(sorted(counts.items()))


def load_pool(cert: str, only: Sequence[str] | None = None) -> QuestionPool:
    banks = load_banks(cert, only=only)
    if not banks:
        raise BankError(
            f"no question banks found for {cert!r}. "
            f"Searched: {', '.join(str(p) for p in bank_search_paths())}"
        )
    merged = dedupe(q for b in banks for q in b.questions)
    return QuestionPool(cert=cert, questions=tuple(merged), banks=tuple(banks))


def write_bank(path: Path, bank: BankFile) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = bank.model_dump(mode="json", by_alias=True, exclude_none=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return len(bank.questions)
