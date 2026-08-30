"""The always-available fallback: whatever the operating system already speaks with.

Robotic, but it needs no download and no GPU, so `certdojo listen` works on a fresh machine.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from certdojo.speech.engine import SpeechError, Utterance, register_engine


@register_engine
class SystemEngine:
    name = "system"
    license = "depends on the installed system voice (espeak-ng is GPL-3.0)"
    bundled = True

    def __init__(self, **_: object) -> None:
        self._backend = self._detect()

    @staticmethod
    def _detect() -> str | None:
        if platform.system() == "Darwin" and shutil.which("say"):
            return "say"
        for cmd in ("espeak-ng", "espeak"):
            if shutil.which(cmd):
                return cmd
        if platform.system() == "Windows":
            return "powershell"
        return None

    def available(self) -> tuple[bool, str]:
        if self._backend:
            return True, f"using {self._backend}"
        return False, "no system speech binary found (install espeak-ng)"

    def voices(self) -> list[str]:
        if self._backend in {"espeak-ng", "espeak"}:
            try:
                out = subprocess.run(
                    [self._backend, "--voices"], capture_output=True, text=True, timeout=10
                ).stdout
                return [line.split()[3] for line in out.splitlines()[1:] if len(line.split()) > 3][:60]
            except Exception:
                return []
        return []

    def default_voice(self) -> str:
        return "en-us" if self._backend in {"espeak-ng", "espeak"} else ""

    def warmup(self) -> None:
        return None

    def synth(self, utterance: Utterance) -> bytes:
        if not self._backend:
            raise SpeechError("no system speech binary available")
        with tempfile.TemporaryDirectory(prefix="certdojo-tts-") as tmp:
            out = Path(tmp) / "out.wav"
            if self._backend == "say":
                cmd = ["say", "-o", str(out), "--data-format=LEI16@22050"]
                if utterance.voice:
                    cmd += ["-v", utterance.voice]
                cmd += ["--rate", str(int(175 * utterance.speed)), utterance.text]
            elif self._backend == "powershell":
                script = (
                    "Add-Type -AssemblyName System.Speech;"
                    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                    f"$s.Rate={max(-10, min(10, int((utterance.speed - 1) * 10)))};"
                    f"$s.SetOutputToWaveFile('{out}');"
                    f"$s.Speak(@'\n{utterance.text}\n'@);$s.Dispose()"
                )
                cmd = ["powershell", "-NoProfile", "-Command", script]
            else:
                cmd = [
                    self._backend,
                    "-w",
                    str(out),
                    "-s",
                    str(int(175 * utterance.speed)),
                    "-v",
                    utterance.voice or "en-us",
                    utterance.text,
                ]
            try:
                subprocess.run(cmd, capture_output=True, timeout=120, check=True)
            except (OSError, subprocess.SubprocessError) as exc:
                raise SpeechError(f"system TTS failed: {exc}") from exc
            if not out.is_file():
                raise SpeechError("system TTS produced no audio")
            return out.read_bytes()
