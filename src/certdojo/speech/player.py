"""WAV playback.

Prefers ``sounddevice`` (no external process, instant stop). Falls back to whatever command
line player the OS provides so the voice option still works on a bare machine.
"""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path


class Player:
    """Plays one clip at a time; starting a new clip cancels the previous one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._backend = self._detect()
        self._done = threading.Event()
        self._done.set()

    @staticmethod
    def _detect() -> str:
        try:
            import sounddevice  # noqa: F401
            import soundfile  # noqa: F401
        except Exception:
            pass
        else:
            return "sounddevice"
        for cmd in ("paplay", "aplay", "afplay", "ffplay", "play"):
            if shutil.which(cmd):
                return cmd
        return "none"

    @property
    def backend(self) -> str:
        return self._backend

    @property
    def available(self) -> bool:
        return self._backend != "none"

    def play(self, wav_bytes: bytes, *, blocking: bool = False) -> None:
        self.stop()
        if not wav_bytes or self._backend == "none":
            return
        self._done.clear()
        if self._backend == "sounddevice":
            thread = threading.Thread(target=self._play_sounddevice, args=(wav_bytes,), daemon=True)
            thread.start()
        else:
            self._play_subprocess(wav_bytes)
        if blocking:
            self.wait()

    def _play_sounddevice(self, wav_bytes: bytes) -> None:
        try:
            import sounddevice as sd
            import soundfile as sf

            data, rate = sf.read(io.BytesIO(wav_bytes), dtype="float32")
            sd.play(data, rate)
            sd.wait()
        except Exception:
            pass
        finally:
            self._done.set()

    def _play_subprocess(self, wav_bytes: bytes) -> None:
        tmp = Path(tempfile.mkstemp(suffix=".wav", prefix="certdojo-")[1])
        tmp.write_bytes(wav_bytes)
        cmd = {
            "ffplay": ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(tmp)],
            "play": ["play", "-q", str(tmp)],
        }.get(self._backend, [self._backend, str(tmp)])
        try:
            with self._lock:
                self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            threading.Thread(target=self._reap, args=(tmp,), daemon=True).start()
        except OSError:
            tmp.unlink(missing_ok=True)
            self._done.set()

    def _reap(self, tmp: Path) -> None:
        proc = self._proc
        if proc is not None:
            with contextlib.suppress(Exception):
                proc.wait()
        tmp.unlink(missing_ok=True)
        self._done.set()

    def stop(self) -> None:
        if self._backend == "sounddevice":
            try:
                import sounddevice as sd

                sd.stop()
            except Exception:
                pass
        else:
            with self._lock:
                if self._proc and self._proc.poll() is None:
                    self._proc.terminate()
                self._proc = None
        self._done.set()

    def wait(self, timeout: float | None = None) -> None:
        self._done.wait(timeout)

    @staticmethod
    def duration_s(wav_bytes: bytes) -> float:
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
                return wav.getnframes() / float(wav.getframerate() or 1)
        except Exception:
            return 0.0
