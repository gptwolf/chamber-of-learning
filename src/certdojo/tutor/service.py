"""The tutor façade used by the CLI and TUI.

Optional by construction: :meth:`Tutor.create` returns ``None`` when the tutor is disabled or
no server answers, and every call degrades to the bank's own explanation on failure.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from certdojo.config import Settings
from certdojo.core.models import CertSpec
from certdojo.core.sampler import PresentedQuestion
from certdojo.core.scoring import ScoreReport, Verdict
from certdojo.tutor import prompts
from certdojo.tutor.client import ChatClient, TutorError
from certdojo.tutor.grounding import NotesIndex, Passage

log = logging.getLogger("certdojo.tutor")

DISCLAIMER = "AI-generated · verify against AWS documentation"

#: Turns kept before the middle of a conversation is dropped. The system message and the
#: grounding context are pinned and never trimmed — losing those is how a tutor starts
#: inventing services.
HISTORY_TURNS = 12


@dataclass
class Turn:
    role: str  # "user" | "assistant"
    text: str


class Conversation:
    """Multi-turn tutor state for one question or one topic.

    The transport was always capable of this — :meth:`ChatClient.stream` takes a full message
    list — there was simply nowhere to keep the history. Everything before ``_pinned`` is the
    system prompt and the grounding block, and it is never trimmed away.
    """

    def __init__(
        self,
        client: ChatClient,
        base: list[dict[str, str]],
        *,
        mode: str,
        cert: CertSpec,
        context: str,
        label: str = "",
    ) -> None:
        self.client = client
        self.cert = cert
        self.mode = mode
        self.context = context
        self.label = label
        self._pinned = list(base)
        self.turns: list[Turn] = []

    # ------------------------------------------------------------------ shape
    @property
    def messages(self) -> list[dict[str, str]]:
        kept = self.turns[-HISTORY_TURNS:]
        return self._pinned + [{"role": t.role, "content": t.text} for t in kept]

    @property
    def empty(self) -> bool:
        return not self.turns

    def switch(self, mode_id: str) -> None:
        """Change pedagogy without losing the conversation.

        The history stays: telling the model "now do it Socratically" is far more useful when
        it can see what it already explained badly.
        """
        self.mode = mode_id
        self._pinned = prompts.conversation(
            mode_id=mode_id,
            context=self.context,
            cert_name=self.cert.name,
            cert_code=self.cert.code,
        )

    # ------------------------------------------------------------------- talk
    def ask(self, text: str, *, on_reasoning: Callable[[str], None] | None = None) -> Iterator[str]:
        """Stream one reply, recording both sides of the exchange.

        ``on_reasoning`` receives a reasoning model's scratchpad as it arrives. Only the
        answer is kept in ``turns``: the thinking is not something the tutor said, and
        replaying it as history on the next turn would waste the context window on it.
        """
        message = text.strip() or prompts.mode(self.mode).opener or "Continue."
        self.turns.append(Turn("user", message))
        buffer: list[str] = []
        try:
            for chunk in self.client.stream(self.messages, on_reasoning=on_reasoning):
                buffer.append(chunk)
                yield chunk
        finally:
            self.turns.append(Turn("assistant", "".join(buffer)))

    def open(self, *, on_reasoning: Callable[[str], None] | None = None) -> Iterator[str]:
        """Start the conversation with the mode's own opening move."""
        return self.ask(prompts.mode(self.mode).opener, on_reasoning=on_reasoning)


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

    # ----------------------------------------------------------- conversation
    def converse(
        self,
        *,
        mode: str = "explain",
        pq: PresentedQuestion | None = None,
        verdict: Verdict | None = None,
        topic_title: str = "",
        topic_body: str = "",
    ) -> Conversation:
        """One entry point for every multi-turn surface: quiz pane, lesson, Ask screen.

        Grounding comes from whichever of the two contexts was given — a question carries its
        own answer key and the notes that match it; a topic carries its own note sections,
        with an FTS5 top-up so a thin section still has something to stand on.
        """
        if pq is not None:
            passages = self._passages(self._query_for(pq))
            context = f"{prompts.question_block(pq, verdict)}\n\n{prompts.context_block(passages)}"
            label = pq.stem
        else:
            body = topic_body or "\n\n".join(p.text for p in self._passages(topic_title, limit=6))
            context = prompts.topic_block(topic_title, body)
            label = topic_title
        base = prompts.conversation(
            mode_id=mode, context=context, cert_name=self.cert.name, cert_code=self.cert.code
        )
        return Conversation(self.client, base, mode=mode, cert=self.cert, context=context, label=label)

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
