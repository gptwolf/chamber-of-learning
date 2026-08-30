"""On-disk WAV cache so a repeated question never re-synthesizes."""

from __future__ import annotations

import time
from pathlib import Path

from certdojo import paths
from certdojo.speech.engine import Utterance


class AudioCache:
    def __init__(self, root: Path | None = None, *, max_files: int = 4000) -> None:
        self.root = root or paths.audio_cache_dir()
        self.max_files = max_files
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, engine: str, utterance: Utterance) -> Path:
        return self.root / f"{engine}-{utterance.key(engine)}.wav"

    def get(self, engine: str, utterance: Utterance) -> bytes | None:
        path = self.path_for(engine, utterance)
        if path.is_file():
            try:
                data = path.read_bytes()
            except OSError:
                return None
            if data:
                path.touch(exist_ok=True)
                return data
        return None

    def put(self, engine: str, utterance: Utterance, data: bytes) -> Path:
        path = self.path_for(engine, utterance)
        tmp = path.with_suffix(".part")
        try:
            tmp.write_bytes(data)
            tmp.replace(path)
        except OSError:
            return path
        return path

    def prune(self) -> int:
        """Drop the oldest files once the cache outgrows ``max_files``."""
        files = sorted(self.root.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        excess = len(files) - self.max_files
        removed = 0
        for path in files[: max(0, excess)]:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        return removed

    def clear(self) -> int:
        removed = 0
        for path in self.root.glob("*.wav"):
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        return removed

    def stats(self) -> dict[str, float]:
        files = list(self.root.glob("*.wav"))
        size = sum(f.stat().st_size for f in files)
        newest = max((f.stat().st_mtime for f in files), default=0.0)
        return {
            "files": len(files),
            "bytes": size,
            "age_s": time.time() - newest if newest else 0.0,
        }
