"""Kokoro-82M via the ``kokoro-onnx`` package — the default when voice is enabled.

Apache-2.0 weights, 54 voices, roughly 2x realtime on a desktop CPU. Runs on the CUDA
execution provider when ``onnxruntime-gpu`` is installed and ``CERTDOJO_TTS_DEVICE`` allows it.
"""

from __future__ import annotations

import logging
from pathlib import Path

from certdojo.modelhub import ensure_model, get_model, model_status
from certdojo.speech.engine import SpeechError, Utterance, float_to_wav, register_engine

# phonemizer logs a warning for every sentence whose word count shifts during phonemization,
# which is normal for question text full of acronyms. It is noise, not a problem.
logging.getLogger("phonemizer").setLevel(logging.ERROR)


@register_engine
class KokoroEngine:
    name = "kokoro"
    license = "Apache-2.0 (weights and code)"
    bundled = False

    def __init__(
        self,
        *,
        model_id: str = "kokoro-v1.0",
        device: str = "auto",
        threads: int | None = None,
        **_: object,
    ) -> None:
        self.model_id = model_id
        self.device = device
        self.threads = threads
        self._kokoro = None

    # ------------------------------------------------------------------ checks
    def available(self) -> tuple[bool, str]:
        try:
            import kokoro_onnx  # noqa: F401
        except ImportError:
            return False, "pip install 'certdojo[voice]' (needs kokoro-onnx)"
        status = model_status(get_model(self.model_id))
        if not status["installed"]:
            return False, f"model not downloaded — run: certdojo models pull {self.model_id}"
        return True, "ready"

    def providers(self) -> list[str]:
        try:
            import onnxruntime as ort
        except ImportError:
            return []
        have = ort.get_available_providers()
        if self.device == "cpu":
            return ["CPUExecutionProvider"]
        preferred = ["CUDAExecutionProvider", "ROCMExecutionProvider", "CoreMLExecutionProvider"]
        if self.device == "cuda" and "CUDAExecutionProvider" not in have:
            raise SpeechError(
                "CERTDOJO_TTS_DEVICE=cuda but onnxruntime has no CUDA provider; "
                "install onnxruntime-gpu (and do not keep the CPU wheel alongside it)"
            )
        chosen = [p for p in preferred if p in have]
        return [*chosen, "CPUExecutionProvider"]

    # ------------------------------------------------------------------- setup
    def _load(self):  # type: ignore[no-untyped-def]
        if self._kokoro is not None:
            return self._kokoro
        try:
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise SpeechError("kokoro-onnx is not installed (pip install 'certdojo[voice]')") from exc

        spec = get_model(self.model_id)
        directory: Path = ensure_model(self.model_id)
        onnx = next((directory / a.filename for a in spec.assets if a.filename.endswith(".onnx")), None)
        voices = next((directory / a.filename for a in spec.assets if a.filename.endswith(".bin")), None)
        if onnx is None or voices is None or not onnx.is_file() or not voices.is_file():
            raise SpeechError(f"kokoro model files missing under {directory}")

        session = self._session(onnx)
        try:
            self._kokoro = (
                Kokoro.from_session(session, str(voices)) if session else Kokoro(str(onnx), str(voices))
            )
        except Exception as exc:  # pragma: no cover - depends on local runtime
            raise SpeechError(f"cannot initialise Kokoro: {exc}") from exc
        return self._kokoro

    def _session(self, onnx: Path):  # type: ignore[no-untyped-def]
        try:
            import onnxruntime as ort
        except ImportError:
            return None
        options = ort.SessionOptions()
        if self.threads:
            options.intra_op_num_threads = self.threads
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        return ort.InferenceSession(str(onnx), sess_options=options, providers=self.providers())

    # ------------------------------------------------------------------- speak
    def voices(self) -> list[str]:
        try:
            return sorted(self._load().get_voices())
        except Exception:
            return []

    def default_voice(self) -> str:
        return get_model(self.model_id).default_voice or "af_heart"

    def warmup(self) -> None:
        self.synth(Utterance(text="Ready.", voice=self.default_voice()))

    def synth(self, utterance: Utterance) -> bytes:
        kokoro = self._load()
        voice = utterance.voice or self.default_voice()
        try:
            samples, sample_rate = kokoro.create(
                utterance.text, voice=voice, speed=utterance.speed, lang="en-us"
            )
        except Exception as exc:
            raise SpeechError(f"kokoro synthesis failed: {exc}") from exc
        return float_to_wav(samples, sample_rate)
