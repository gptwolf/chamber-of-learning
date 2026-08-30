"""The contract every TTS backend implements.

Engines are deliberately thin: give them text, get 16-bit PCM WAV bytes back. Caching,
prefetching, playback and voice selection all live outside, so adding a backend means
implementing three methods and registering it.
"""

from __future__ import annotations

import io
import wave
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class SpeechError(RuntimeError):
    """Raised when an engine cannot be used (missing dependency, model, or device)."""


@dataclass(frozen=True)
class Utterance:
    text: str
    voice: str = ""
    speed: float = 1.0

    def key(self, engine: str) -> str:
        import hashlib

        raw = f"{engine}|{self.voice}|{self.speed:.3f}|{self.text}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


@runtime_checkable
class SpeechEngine(Protocol):
    name: str
    #: Human-readable licence summary shown by ``certdojo models list``.
    license: str
    #: True when the engine can run without downloading anything.
    bundled: bool

    def available(self) -> tuple[bool, str]: ...
    def voices(self) -> list[str]: ...
    def default_voice(self) -> str: ...
    def synth(self, utterance: Utterance) -> bytes: ...
    def warmup(self) -> None: ...


ENGINES: dict[str, type] = {}


def register_engine(cls: type) -> type:
    ENGINES[cls.name] = cls  # type: ignore[attr-defined]
    return cls


def pcm_to_wav(samples: bytes, *, sample_rate: int, channels: int = 1, width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(sample_rate)
        wav.writeframes(samples)
    return buf.getvalue()


def float_to_wav(samples, sample_rate: int) -> bytes:  # type: ignore[no-untyped-def]
    """Convert a float32 numpy array in [-1, 1] to a 16-bit PCM WAV."""
    import numpy as np

    array = np.asarray(samples, dtype="float32").flatten()
    peak = float(np.max(np.abs(array))) if array.size else 0.0
    if peak > 1.0:
        array = array / peak
    pcm = (array * 32767.0).astype("<i2").tobytes()
    return pcm_to_wav(pcm, sample_rate=sample_rate)
