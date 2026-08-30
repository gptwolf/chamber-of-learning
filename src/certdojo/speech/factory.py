"""Turning settings into a working engine, including the ``auto`` decision."""

from __future__ import annotations

import os

from certdojo.config import Settings
from certdojo.speech.engine import ENGINES, SpeechEngine, SpeechError
from certdojo.speech.engines import *

#: Tried in order when the engine is ``auto``. Quality first, then portability.
AUTO_ORDER = ("kokoro", "sherpa", "http", "system")


def engine_kwargs(settings: Settings, name: str) -> dict[str, object]:
    common: dict[str, object] = {
        "device": settings.tts_device,
        "threads": settings.tts_threads,
    }
    if name == "kokoro":
        common["model_id"] = os.environ.get("CERTDOJO_TTS_MODEL", "kokoro-v1.0")
    elif name == "sherpa":
        common["model_id"] = os.environ.get("CERTDOJO_TTS_MODEL", "sherpa-kokoro-multi-v1.0")
    elif name == "http":
        common["url"] = settings.tts_http_url
        common["api_key"] = os.environ.get("CERTDOJO_TTS_HTTP_KEY", "")
        common["model"] = os.environ.get("CERTDOJO_TTS_MODEL", "kokoro")
    elif name == "chatterbox":
        common["voice_prompt"] = os.environ.get("CERTDOJO_TTS_VOICE_PROMPT", "")
    elif name == "piper":
        common["voice_model"] = os.environ.get("CERTDOJO_PIPER_VOICE", "")
    return common


def build_engine(settings: Settings, name: str | None = None) -> SpeechEngine:
    """Construct the requested engine, or the best available one for ``auto``."""
    requested = (name or settings.tts_engine or "auto").lower()
    if requested != "auto":
        if requested not in ENGINES:
            raise SpeechError(f"unknown TTS engine {requested!r}; available: {', '.join(sorted(ENGINES))}")
        engine = ENGINES[requested](**engine_kwargs(settings, requested))
        ok, reason = engine.available()
        if not ok:
            raise SpeechError(f"{requested}: {reason}")
        return engine

    problems: list[str] = []
    for candidate in AUTO_ORDER:
        cls = ENGINES.get(candidate)
        if cls is None:
            continue
        engine = cls(**engine_kwargs(settings, candidate))
        ok, reason = engine.available()
        if ok:
            return engine
        problems.append(f"{candidate}: {reason}")
    raise SpeechError("no usable TTS engine.\n  " + "\n  ".join(problems))


def probe_engines(settings: Settings) -> list[tuple[str, bool, str]]:
    """(name, available, reason) for every registered engine — used by `certdojo models list`."""
    out: list[tuple[str, bool, str]] = []
    for name, cls in sorted(ENGINES.items()):
        try:
            engine = cls(**engine_kwargs(settings, name))
            ok, reason = engine.available()
        except Exception as exc:  # pragma: no cover - defensive
            ok, reason = False, str(exc)
        out.append((name, ok, reason))
    return out
