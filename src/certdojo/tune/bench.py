"""Micro-benchmarks used to confirm (or demote) the suggested tier.

Optional — ``certdojo tune`` works without it. When run, it measures the thing that actually
matters for this app: how long it takes to speak one exam question, and how fast the tutor
produces its first tokens.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from certdojo.config import Settings
from certdojo.speech.engine import SpeechError, Utterance
from certdojo.speech.factory import build_engine
from certdojo.speech.player import Player

SAMPLE = (
    "A company needs a managed service that provides DDoS protection for its web "
    "applications. Which AWS service should it use? Option A. AWS Shield. "
    "Option B. Amazon GuardDuty. Option C. AWS Config. Option D. Amazon Macie."
)


@dataclass
class TtsBenchmark:
    engine: str
    ok: bool
    detail: str = ""
    synth_s: float = 0.0
    audio_s: float = 0.0

    @property
    def rtf(self) -> float:
        """Real-time factor: seconds of compute per second of audio. Lower is better."""
        return self.synth_s / self.audio_s if self.audio_s else 0.0

    @property
    def realtime_x(self) -> float:
        return 1 / self.rtf if self.rtf else 0.0

    def to_dict(self) -> dict:
        return {
            "engine": self.engine,
            "ok": self.ok,
            "detail": self.detail,
            "synth_s": round(self.synth_s, 3),
            "audio_s": round(self.audio_s, 3),
            "rtf": round(self.rtf, 3),
        }


def bench_tts(settings: Settings, engine_name: str | None = None, *, warmup: bool = True) -> TtsBenchmark:
    name = engine_name or settings.tts_engine
    try:
        engine = build_engine(settings, engine_name)
    except SpeechError as exc:
        return TtsBenchmark(engine=name, ok=False, detail=str(exc))

    utterance = Utterance(
        text=SAMPLE,
        voice=settings.tts_voice or engine.default_voice(),
        speed=settings.tts_speed,
    )
    try:
        if warmup:
            engine.synth(Utterance(text="Ready.", voice=utterance.voice))
        start = time.perf_counter()
        audio = engine.synth(utterance)
        elapsed = time.perf_counter() - start
    except SpeechError as exc:
        return TtsBenchmark(engine=engine.name, ok=False, detail=str(exc))

    return TtsBenchmark(
        engine=engine.name,
        ok=True,
        synth_s=elapsed,
        audio_s=Player.duration_s(audio),
        detail=f"{len(audio) / 1024:.0f} KiB",
    )


@dataclass
class LlmBenchmark:
    model: str
    ok: bool
    detail: str = ""
    first_token_s: float = 0.0
    tokens_per_s: float = 0.0

    def to_dict(self) -> dict:
        return {
            "model": self.model,
            "ok": self.ok,
            "detail": self.detail,
            "first_token_s": round(self.first_token_s, 2),
            "tokens_per_s": round(self.tokens_per_s, 1),
        }


def bench_llm(settings: Settings, model: str | None = None) -> LlmBenchmark:
    from certdojo.tutor.client import ChatClient, TutorError

    client = ChatClient(
        base_url=settings.tutor_base_url,
        model=model or settings.tutor_model,
        api_key=settings.tutor_api_key,
        max_tokens=96,
        timeout_s=90,
    )
    ok, reason = client.available()
    if not ok:
        return LlmBenchmark(model=client.model, ok=False, detail=reason)
    if client.model in {"", "auto"}:
        models = client.models()
        if not models:
            return LlmBenchmark(model="auto", ok=False, detail="server lists no models")
        client.model = models[0]

    messages = [{"role": "user", "content": "In two sentences, what does Amazon S3 do?"}]
    start = time.perf_counter()
    first = 0.0
    chunks = 0
    try:
        for chunk in client.stream(messages):
            if not first:
                first = time.perf_counter() - start
            chunks += len(chunk.split())
    except TutorError as exc:
        return LlmBenchmark(model=client.model, ok=False, detail=str(exc))
    total = time.perf_counter() - start
    return LlmBenchmark(
        model=client.model,
        ok=True,
        first_token_s=first,
        tokens_per_s=(chunks / total) if total else 0.0,
        detail=f"{chunks} words in {total:.1f}s",
    )
