"""The tutor façade used by the CLI and TUI.

Optional by construction: :meth:`Tutor.create` returns ``None`` when the tutor is disabled or
no server answers, and every call degrades to the bank's own explanation on failure.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

from certdojo.config import Settings
from certdojo.core.models import CertSpec
from certdojo.core.sampler import PresentedQuestion
from certdojo.core.scoring import ScoreReport, Verdict
from certdojo.tutor import prompts
from certdojo.tutor.client import ChatClient, TutorError
from certdojo.tutor.grounding import NotesIndex, Passage

log = logging.getLogger("certdojo.tutor")

DISCLAIMER = "AI-generated · verify against AWS documentation"


class Tutor:
    def __init__(self, client: ChatClient, cert: CertSpec, notes: NotesIndex | None) -> None:
        self.client = client
        self.cert = cert
        self.notes = notes

    @classmethod
    def create(cls, settings: Settings, cert: CertSpec, *, required: bool = False) -> Tutor | None:
        if not settings.tutor_enabled and not required:
            return None
        model = settings.tutor_model
        client = ChatClient(
            base_url=settings.tutor_base_url,
            model=model,
            api_key=settings.tutor_api_key,
            temperature=settings.tutor_temperature,
            max_tokens=settings.tutor_max_tokens,
            timeout_s=settings.tutor_timeout_s,
        )
        ok, reason = client.available()
        if not ok:
            log.warning("tutor disabled: %s", reason)
            if required:
                raise TutorError(reason)
            return None
        if model in {"", "auto"}:
            candidates = client.models()
            if not candidates:
                if required:
                    raise TutorError(f"{settings.tutor_base_url} lists no models")
                return None
            client.model = _pick_model(candidates)
        try:
            notes = NotesIndex(cert.code)
            notes.build()
        except Exception as exc:  # pragma: no cover - index is a nicety, not a requirement
            log.warning("notes index unavailable: %s", exc)
            notes = None
        return cls(client, cert, notes)

    # ------------------------------------------------------------------ lookup
    def _passages(self, query: str, limit: int = 4) -> list[Passage]:
        if self.notes is None:
            return []
        try:
            return self.notes.search(query, limit=limit)
        except Exception:
            return []

    def _query_for(self, pq: PresentedQuestion) -> str:
        return " ".join([pq.stem, *(o.text for o in pq.options if o.key in pq.correct_keys)])

    # ------------------------------------------------------------------- roles
    def explain(self, pq: PresentedQuestion, verdict: Verdict | None = None) -> str:
        messages = prompts.explain(
            pq, verdict, self._passages(self._query_for(pq)), self.cert.name, self.cert.code
        )
        return self.client.complete(messages)

    def explain_stream(self, pq: PresentedQuestion, verdict: Verdict | None = None) -> Iterator[str]:
        messages = prompts.explain(
            pq, verdict, self._passages(self._query_for(pq)), self.cert.name, self.cert.code
        )
        return self.client.stream(messages)

    def hint(self, pq: PresentedQuestion) -> str:
        messages = prompts.hint(pq, self._passages(pq.stem), self.cert.name, self.cert.code)
        return self.client.complete(messages)

    def deep_dive(self, topic: str) -> str:
        messages = prompts.deep_dive(topic, self._passages(topic, limit=6), self.cert.name, self.cert.code)
        return self.client.complete(messages)

    def weak_spots(self, score: ScoreReport, misses: list[tuple[str, str]]) -> str:
        messages = prompts.weak_spots(score, misses, self.cert.name, self.cert.code)
        return self.client.complete(messages)

    @property
    def description(self) -> str:
        notes = f"{self.notes.count()} note passages" if self.notes else "no notes index"
        return f"{self.client.model} @ {self.client.base_url} · {notes}"


#: Ordered preferences when the model is "auto". Names are matched as substrings, so this
#: keeps working as tags change (qwen3:8b, qwen3.5:4b-instruct-q4_K_M, ...).
_PREFERRED = (
    "qwen3",
    "qwen2.5",
    "gemma4",
    "gemma-4",
    "gemma3",
    "gpt-oss",
    "llama3.2",
    "llama3.1",
    "phi-4",
    "phi4",
    "mistral",
)


def _pick_model(candidates: list[str]) -> str:
    lowered = {c.lower(): c for c in candidates}
    for token in _PREFERRED:
        for lower, original in lowered.items():
            if token in lower and "embed" not in lower:
                return original
    return candidates[0]
