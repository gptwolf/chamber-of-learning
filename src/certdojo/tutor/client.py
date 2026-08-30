"""A small OpenAI-compatible chat client.

Deliberately not the ``openai`` SDK: the whole surface we need is one POST, and this keeps
certdojo pointing at Ollama, llama.cpp's ``llama-server``, vLLM, LM Studio or anything else
that speaks the same shape, with no vendor package in the dependency tree.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import httpx


class TutorError(RuntimeError):
    pass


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
            return str(data["choices"][0]["message"]["content"]).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise TutorError(f"unexpected response shape: {data}") from exc

    def stream(self, messages: list[dict[str, str]]) -> Iterator[str]:
        import json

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
                        delta = json.loads(chunk)["choices"][0]["delta"].get("content")
                    except (ValueError, KeyError, IndexError):
                        continue
                    if delta:
                        yield delta
        except httpx.HTTPError as exc:
            raise TutorError(f"tutor stream failed: {exc}") from exc
