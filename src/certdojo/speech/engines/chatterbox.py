"""Chatterbox (Resemble AI) — the GPU tier.

MIT-licensed, higher fidelity than Kokoro, wants roughly 8 GB of VRAM. Optional: certdojo
does not depend on torch, so this engine reports itself unavailable unless you installed
``chatterbox-tts`` yourself.
"""

from __future__ import annotations

from certdojo.speech.engine import SpeechError, Utterance, float_to_wav, register_engine


@register_engine
class ChatterboxEngine:
    name = "chatterbox"
    license = "MIT (model and code)"
    bundled = False

    def __init__(self, *, device: str = "auto", voice_prompt: str = "", **_: object) -> None:
        self.device = device
        self.voice_prompt = voice_prompt
        self._model = None

    def _resolve_device(self) -> str:
        if self.device in {"cpu", "cuda"}:
            return self.device
        try:
            import torch

            if torch.cuda.is_available():
                return "cuda"
        except ImportError:
            pass
        return "cpu"

    def available(self) -> tuple[bool, str]:
        try:
            import chatterbox  # noqa: F401
        except ImportError:
            return False, "pip install chatterbox-tts (needs torch; GPU strongly recommended)"
        device = self._resolve_device()
        if device == "cpu":
            return True, "installed, but CPU inference is slow — prefer kokoro on CPU"
        return True, f"ready on {device}"

    def _load(self):  # type: ignore[no-untyped-def]
        if self._model is not None:
            return self._model
        try:
            from chatterbox.tts import ChatterboxTTS
        except ImportError as exc:
            raise SpeechError("chatterbox-tts is not installed") from exc
        try:
            self._model = ChatterboxTTS.from_pretrained(device=self._resolve_device())
        except Exception as exc:  # pragma: no cover - depends on local runtime
            raise SpeechError(f"cannot load Chatterbox: {exc}") from exc
        return self._model

    def voices(self) -> list[str]:
        return ["default"]

    def default_voice(self) -> str:
        return "default"

    def warmup(self) -> None:
        self.synth(Utterance(text="Ready."))

    def synth(self, utterance: Utterance) -> bytes:
        model = self._load()
        try:
            kwargs = {"audio_prompt_path": self.voice_prompt} if self.voice_prompt else {}
            wav = model.generate(utterance.text, **kwargs)
            samples = wav.squeeze().detach().cpu().numpy()
        except Exception as exc:
            raise SpeechError(f"chatterbox synthesis failed: {exc}") from exc
        return float_to_wav(samples, int(getattr(model, "sr", 24000)))
