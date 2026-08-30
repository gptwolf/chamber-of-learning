"""The façade the quiz talks to: say this, and have the next one ready.

Synthesis runs on a single background worker so the UI never blocks. While question *n* is
on screen, question *n+1* is already being rendered into the WAV cache, which is what hides
Kokoro's ~0.5 real-time factor completely.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor

from certdojo.config import Settings
from certdojo.speech.cache import AudioCache
from certdojo.speech.engine import SpeechEngine, SpeechError, Utterance
from certdojo.speech.factory import build_engine
from certdojo.speech.player import Player

log = logging.getLogger("certdojo.speech")


class Narrator:
    def __init__(self, engine: SpeechEngine, settings: Settings) -> None:
        self.engine = engine
        self.settings = settings
        self.cache = AudioCache()
        self.player = Player()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="certdojo-tts")
        self._pending: dict[str, Future[bytes]] = {}
        self._lock = threading.Lock()
        self.last_error: str | None = None
        self.voice = settings.tts_voice or engine.default_voice()

    # ------------------------------------------------------------- construction
    @classmethod
    def create(cls, settings: Settings, *, engine_name: str | None = None) -> Narrator | None:
        """Returns None when voice is off or unavailable — callers stay voice-agnostic."""
        if not settings.tts_enabled and engine_name is None:
            return None
        try:
            engine = build_engine(settings, engine_name)
        except SpeechError as exc:
            log.warning("voice disabled: %s", exc)
            return None
        return cls(engine, settings)

    # -------------------------------------------------------------- synthesis
    def _utterance(self, text: str) -> Utterance:
        return Utterance(text=text.strip(), voice=self.voice, speed=self.settings.tts_speed)

    def _synth(self, utterance: Utterance) -> bytes:
        cached = self.cache.get(self.engine.name, utterance)
        if cached is not None:
            return cached
        data = self.engine.synth(utterance)
        self.cache.put(self.engine.name, utterance, data)
        return data

    def prefetch(self, text: str) -> None:
        """Warm the cache for text we expect to speak shortly. Never raises."""
        if not text.strip():
            return
        utterance = self._utterance(text)
        key = utterance.key(self.engine.name)
        with self._lock:
            if key in self._pending or self.cache.get(self.engine.name, utterance) is not None:
                return
            self._pending[key] = self._pool.submit(self._safe_synth, utterance)

    def _safe_synth(self, utterance: Utterance) -> bytes:
        try:
            return self._synth(utterance)
        except SpeechError as exc:
            self.last_error = str(exc)
            log.warning("synthesis failed: %s", exc)
            return b""

    def say(self, text: str, *, blocking: bool = False) -> bool:
        """Speak now. Returns False if synthesis failed; the caller carries on regardless."""
        if not text.strip():
            return False
        utterance = self._utterance(text)
        key = utterance.key(self.engine.name)
        with self._lock:
            future = self._pending.pop(key, None)
        data = future.result() if future is not None else self._safe_synth(utterance)
        if not data:
            return False
        self.player.play(data, blocking=blocking)
        return True

    def stop(self) -> None:
        self.player.stop()

    def close(self) -> None:
        self.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.cache.prune()

    # ------------------------------------------------------------------ status
    @property
    def description(self) -> str:
        return f"{self.engine.name}:{self.voice or 'default'} via {self.player.backend}"

    def __enter__(self) -> Narrator:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
