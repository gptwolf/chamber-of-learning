"""Piper, invoked strictly as an external process.

Piper moved from MIT to GPL-3.0 at v1.3.0. certdojo is MIT, so it never imports, links or
vendors Piper — it shells out to a binary the user installed themselves, exactly as a shell
script would. If you have not installed Piper, this engine simply reports itself unavailable.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from certdojo.speech.engine import SpeechError, Utterance, register_engine


@register_engine
class PiperEngine:
    name = "piper"
    license = "GPL-3.0 (external binary — not bundled, not linked)"
    bundled = False

    def __init__(self, *, voice_model: str | None = None, **_: object) -> None:
        self.binary = os.environ.get("CERTDOJO_PIPER_BIN") or shutil.which("piper")
        self.voice_model = voice_model or os.environ.get("CERTDOJO_PIPER_VOICE", "")

    def available(self) -> tuple[bool, str]:
        if not self.binary:
            return False, "piper binary not found (install it separately; set CERTDOJO_PIPER_BIN)"
        if not self.voice_model:
            return False, "set CERTDOJO_PIPER_VOICE to a .onnx voice file"
        if not Path(self.voice_model).is_file():
            return False, f"voice model not found: {self.voice_model}"
        return True, f"using {self.binary}"

    def voices(self) -> list[str]:
        return [self.voice_model] if self.voice_model else []

    def default_voice(self) -> str:
        return self.voice_model

    def warmup(self) -> None:
        return None

    def synth(self, utterance: Utterance) -> bytes:
        ok, reason = self.available()
        if not ok:
            raise SpeechError(reason)
        with tempfile.TemporaryDirectory(prefix="certdojo-piper-") as tmp:
            out = Path(tmp) / "out.wav"
            cmd = [
                str(self.binary),
                "--model",
                utterance.voice or self.voice_model,
                "--output_file",
                str(out),
                "--length_scale",
                f"{1.0 / max(0.1, utterance.speed):.3f}",
            ]
            try:
                subprocess.run(
                    cmd,
                    input=utterance.text.encode("utf-8"),
                    capture_output=True,
                    timeout=180,
                    check=True,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise SpeechError(f"piper failed: {exc}") from exc
            if not out.is_file():
                raise SpeechError("piper produced no audio")
            return out.read_bytes()
