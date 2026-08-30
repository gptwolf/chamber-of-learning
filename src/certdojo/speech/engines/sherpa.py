"""sherpa-onnx backend — one runtime, many model bundles, no espeak-ng install required.

This is the engine that hosts the Kokoro multi-language bundle, Piper voices and Supertonic.
The bundles ship their own lexicons and tokens, which makes this the most portable path on
machines where installing espeak-ng is awkward (notably Windows).
"""

from __future__ import annotations

from pathlib import Path

from certdojo.modelhub import ensure_model, get_model, model_status
from certdojo.speech.engine import SpeechError, Utterance, float_to_wav, register_engine


@register_engine
class SherpaEngine:
    name = "sherpa"
    license = "Apache-2.0 runtime; per-model weights vary (see `certdojo models list`)"
    bundled = False

    def __init__(
        self,
        *,
        model_id: str = "sherpa-kokoro-multi-v1.0",
        threads: int | None = None,
        **_: object,
    ) -> None:
        self.model_id = model_id
        self.threads = threads or 2
        self._tts = None

    def available(self) -> tuple[bool, str]:
        try:
            import sherpa_onnx  # noqa: F401
        except ImportError:
            return False, "pip install sherpa-onnx"
        if not model_status(get_model(self.model_id))["installed"]:
            return False, f"model not downloaded — run: certdojo models pull {self.model_id}"
        return True, "ready"

    def _bundle_root(self, directory: Path) -> Path:
        """Bundles untar into a single subdirectory; use it when that is the case."""
        entries = [p for p in directory.iterdir() if p.is_dir() and not p.name.startswith(".")]
        if len(entries) == 1 and not any(p.suffix == ".onnx" for p in directory.iterdir()):
            return entries[0]
        return directory

    def _load(self):  # type: ignore[no-untyped-def]
        if self._tts is not None:
            return self._tts
        try:
            import sherpa_onnx
        except ImportError as exc:
            raise SpeechError("sherpa-onnx is not installed (pip install sherpa-onnx)") from exc

        root = self._bundle_root(ensure_model(self.model_id))
        config = self._build_config(sherpa_onnx, root)
        try:
            self._tts = sherpa_onnx.OfflineTts(config)
        except Exception as exc:  # pragma: no cover - runtime dependent
            raise SpeechError(f"cannot initialise sherpa-onnx TTS from {root}: {exc}") from exc
        return self._tts

    def _build_config(self, sherpa_onnx, root: Path):  # type: ignore[no-untyped-def]
        """Detect which model family landed in ``root`` and configure accordingly."""
        model_cfg = sherpa_onnx.OfflineTtsModelConfig(num_threads=self.threads, provider="cpu")
        kokoro_onnx = next(iter(sorted(root.glob("model.onnx"))), None)
        voices_bin = root / "voices.bin"
        vits_onnx = next(iter(sorted(root.glob("*.onnx"))), None)

        if kokoro_onnx and voices_bin.is_file():
            model_cfg.kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(
                model=str(kokoro_onnx),
                voices=str(voices_bin),
                tokens=str(root / "tokens.txt"),
                data_dir=str(root / "espeak-ng-data"),
                dict_dir=str(root / "dict") if (root / "dict").is_dir() else "",
                lexicon=",".join(str(p) for p in sorted(root.glob("lexicon*.txt"))),
            )
        elif (root / "tts.json").is_file():  # Supertonic-style multi-file bundle
            raise SpeechError(
                "this bundle needs a sherpa-onnx build with Supertonic support; "
                "upgrade sherpa-onnx or pick another model"
            )
        elif vits_onnx is not None:
            model_cfg.vits = sherpa_onnx.OfflineTtsVitsModelConfig(
                model=str(vits_onnx),
                tokens=str(root / "tokens.txt"),
                data_dir=str(root / "espeak-ng-data") if (root / "espeak-ng-data").is_dir() else "",
                lexicon=str(root / "lexicon.txt") if (root / "lexicon.txt").is_file() else "",
            )
        else:
            raise SpeechError(f"no recognisable TTS model files under {root}")
        return sherpa_onnx.OfflineTtsConfig(model=model_cfg, max_num_sentences=2)

    def voices(self) -> list[str]:
        try:
            return [str(i) for i in range(self._load().num_speakers)]
        except Exception:
            return ["0"]

    def default_voice(self) -> str:
        return get_model(self.model_id).default_voice or "0"

    def warmup(self) -> None:
        self.synth(Utterance(text="Ready."))

    def synth(self, utterance: Utterance) -> bytes:
        tts = self._load()
        try:
            speaker = int(utterance.voice) if str(utterance.voice).isdigit() else 0
            audio = tts.generate(utterance.text, sid=speaker, speed=utterance.speed)
        except Exception as exc:
            raise SpeechError(f"sherpa-onnx synthesis failed: {exc}") from exc
        return float_to_wav(audio.samples, audio.sample_rate)
