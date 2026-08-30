"""A small OpenAI-compatible chat client.

Deliberately not the ``openai`` SDK: the whole surface we need is one POST, and this keeps
certdojo pointing at Ollama, llama.cpp's ``llama-server``, vLLM, LM Studio or anything else
that speaks the same shape, with no vendor package in the dependency tree.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import httpx


class TutorError(RuntimeError):
    pass


_OPEN, _CLOSE = "<think>", "</think>"


class _ThinkFilter:
    """Separates a reasoning model's private thinking from the answer it is streaming.

    Reasoning models emit their scratchpad two different ways and we see both: Ollama puts it
    in a sibling ``reasoning_content`` field, while llama.cpp and vLLM inline it into the
    content as ``<think>…</think>``. Left alone the first shows up as a long silence (the
    field we never read) and the second as the model appearing to mumble to itself before
    answering. Neither belongs in the transcript, but both are useful as a liveness signal.

    Tags can straddle chunk boundaries, so a partial tag is held back rather than emitted.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._inside = False

    def feed(self, text: str) -> tuple[str, str]:
        """Return ``(answer_text, reasoning_text)`` for one delta."""
        self._buffer += text
        answer: list[str] = []
        reasoning: list[str] = []
        while self._buffer:
            if self._inside:
                end = self._buffer.find(_CLOSE)
                if end == -1:
                    reasoning.append(self._hold(_CLOSE))
                    break
                reasoning.append(self._buffer[:end])
                self._buffer = self._buffer[end + len(_CLOSE) :]
                self._inside = False
                continue
            start = self._buffer.find(_OPEN)
            if start == -1:
                answer.append(self._hold(_OPEN))
                break
            answer.append(self._buffer[:start])
            self._buffer = self._buffer[start + len(_OPEN) :]
            self._inside = True
        return "".join(answer), "".join(reasoning)

    def _hold(self, tag: str) -> str:
        """Emit everything that cannot be the start of ``tag``, keeping the rest buffered."""
        keep = 0
        for size in range(min(len(tag) - 1, len(self._buffer)), 0, -1):
            if self._buffer.endswith(tag[:size]):
                keep = size
                break
        out, self._buffer = self._buffer[: len(self._buffer) - keep], self._buffer[len(self._buffer) - keep :]
        return out

    def flush(self) -> str:
        """Whatever is left once the stream ends — a partial tag was never a tag."""
        out = "" if self._inside else self._buffer
        self._buffer = ""
        return out


def strip_thinking(text: str) -> str:
    """Drop a complete ``<think>…</think>`` block from a non-streamed reply."""
    flt = _ThinkFilter()
    answer, _ = flt.feed(text)
    return (answer + flt.flush()).strip()


@dataclass
class ChatClient:
    base_url: str = "http://localhost:11434/v1"
    model: str = "qwen3:8b"
    api_key: str = ""
    temperature: float = 0.2
    max_tokens: int = 700
    timeout_s: int = 120

    # ------------------------------------------------------------------ health
    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def available(self) -> tuple[bool, str]:
        try:
            response = httpx.get(f"{self.base_url.rstrip('/')}/models", headers=self._headers(), timeout=5.0)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            return False, f"no LLM server at {self.base_url} ({exc.__class__.__name__})"
        return True, f"{self.base_url}"

    def models(self) -> list[str]:
        try:
            response = httpx.get(f"{self.base_url.rstrip('/')}/models", headers=self._headers(), timeout=10.0)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return []
        # "data" is null on a server with no models pulled; that is an empty list, not an error.
        entries = payload.get("data") or []
        return sorted(
            str(item.get("id", "")) for item in entries if isinstance(item, dict) and item.get("id")
        )

    # -------------------------------------------------------------------- chat
    def _payload(self, messages: list[dict[str, str]], stream: bool) -> dict:
        return {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": stream,
        }

    def complete(self, messages: list[dict[str, str]]) -> str:
        try:
            response = httpx.post(
                f"{self.base_url.rstrip('/')}/chat/completions",
                json=self._payload(messages, stream=False),
                headers=self._headers(),
                timeout=float(self.timeout_s),
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise TutorError(f"tutor request failed: {exc}") from exc
        except ValueError as exc:
            raise TutorError("tutor returned a non-JSON response") from exc
        try:
            return strip_thinking(str(data["choices"][0]["message"]["content"]))
        except (KeyError, IndexError, TypeError) as exc:
            raise TutorError(f"unexpected response shape: {data}") from exc

    def stream(
        self,
        messages: list[dict[str, str]],
        *,
        on_reasoning: Callable[[str], None] | None = None,
    ) -> Iterator[str]:
        """Stream the answer, keeping the model's private reasoning out of it.

        ``on_reasoning`` is called with the scratchpad as it arrives, so the UI can show that
        the model is working instead of a frozen pane. Reasoning is never yielded: it is not
        the answer, and letting it into the transcript would feed it back as conversation
        history on the next turn.
        """
        import json

        flt = _ThinkFilter()
        try:
            with httpx.stream(
                "POST",
                f"{self.base_url.rstrip('/')}/chat/completions",
                json=self._payload(messages, stream=True),
                headers=self._headers(),
                timeout=float(self.timeout_s),
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        delta = json.loads(chunk)["choices"][0]["delta"]
                    except (ValueError, KeyError, IndexError):
                        continue
                    # Ollama's own field, and the name vLLM/llama.cpp use for it.
                    thought = delta.get("reasoning_content") or delta.get("reasoning")
                    if thought and on_reasoning is not None:
                        on_reasoning(str(thought))
                    content = delta.get("content")
                    if not content:
                        continue
                    answer, inline = flt.feed(str(content))
                    if inline and on_reasoning is not None:
                        on_reasoning(inline)
                    if answer:
                        yield answer
        except httpx.HTTPError as exc:
            raise TutorError(f"tutor stream failed: {exc}") from exc
        tail = flt.flush()
        if tail:
            yield tail
