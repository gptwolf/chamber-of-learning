"""Any OpenAI-compatible ``/v1/audio/speech`` server (Kokoro-FastAPI, speaches, openedai-speech).

For people who already run a TTS server — certdojo just posts text to it.
"""

from __future__ import annotations

import httpx

from certdojo.speech.engine import SpeechError, Utterance, register_engine


@register_engine
class HttpEngine:
    name = "http"
    license = "depends on the server you point it at"
    bundled = True

    def __init__(
        self,
        *,
        url: str = "http://localhost:8880/v1/audio/speech",
        model: str = "kokoro",
        api_key: str = "",
        **_: object,
    ) -> None:
        self.url = url
        self.model = model
        self.api_key = api_key

    def available(self) -> tuple[bool, str]:
        base = self.url.rsplit("/audio/speech", 1)[0]
        try:
            httpx.get(f"{base}/models", timeout=3.0)
        except httpx.HTTPError:
            try:
                httpx.head(self.url, timeout=3.0)
            except httpx.HTTPError as exc:
                return False, f"no TTS server at {self.url} ({exc.__class__.__name__})"
        return True, f"server at {self.url}"

    def voices(self) -> list[str]:
        return []

    def default_voice(self) -> str:
        return "af_heart"

    def warmup(self) -> None:
        return None

    def synth(self, utterance: Utterance) -> bytes:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "input": utterance.text,
            "voice": utterance.voice or self.default_voice(),
            "response_format": "wav",
            "speed": utterance.speed,
        }
        try:
            response = httpx.post(self.url, json=payload, headers=headers, timeout=120.0)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise SpeechError(f"TTS server error: {exc}") from exc
        return response.content
