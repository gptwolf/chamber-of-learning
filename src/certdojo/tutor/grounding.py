"""SQLite FTS5 index over the bundled study notes.

The tutor is only useful if it stops inventing services. Every answer is handed the
question, the answer key, the bank's own explanation and the top matching note passages;
the prompt then forbids going beyond them. That is cheap, local, and needs no vector store.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from certdojo import paths

CHUNK_CHARS = 1200
OVERLAP = 150


@dataclass(frozen=True)
class Passage:
    section: str
    heading: str
    text: str


def _chunk(markdown: str) -> list[tuple[str, str]]:
    """Split notes on headings, then on size. Returns (heading, text) pairs."""
    blocks: list[tuple[str, str]] = []
    heading = ""
    buffer: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("#"):
            if buffer:
                blocks.append((heading, "\n".join(buffer).strip()))
                buffer = []
            heading = line.lstrip("# ").strip()
        else:
            buffer.append(line)
    if buffer:
        blocks.append((heading, "\n".join(buffer).strip()))

    out: list[tuple[str, str]] = []
    for head, body in blocks:
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        if not body:
            continue
        if len(body) <= CHUNK_CHARS:
            out.append((head, body))
            continue
        start = 0
        while start < len(body):
            out.append((head, body[start : start + CHUNK_CHARS]))
            start += CHUNK_CHARS - OVERLAP
    return out


class NotesIndex:
    """Full-text index built once into the user's data directory, rebuilt when notes change."""

    def __init__(self, cert: str, db_path: Path | None = None) -> None:
        self.cert = cert
        self.path = db_path or (paths.data_dir() / f"notes-{cert}.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._ensure()

    def _ensure(self) -> None:
        self.conn.executescript(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS notes USING fts5(
                section, heading, body, tokenize='porter unicode61'
            );
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            """
        )

    def _fingerprint(self) -> str:
        directory = paths.PACKAGE_NOTES / self.cert
        if not directory.is_dir():
            return "none"
        parts = [f"{p.name}:{p.stat().st_size}" for p in sorted(directory.glob("*.md"))]
        return "|".join(parts)

    def build(self, force: bool = False) -> int:
        """(Re)build the index if the notes on disk changed. Returns passage count."""
        fingerprint = self._fingerprint()
        row = self.conn.execute("SELECT value FROM meta WHERE key='fingerprint'").fetchone()
        if row and row["value"] == fingerprint and not force:
            return self.count()

        self.conn.execute("DELETE FROM notes")
        directory = paths.PACKAGE_NOTES / self.cert
        count = 0
        if directory.is_dir():
            for note in sorted(directory.glob("*.md")):
                section = note.stem.replace("_", " ")
                for heading, body in _chunk(note.read_text(encoding="utf-8")):
                    self.conn.execute(
                        "INSERT INTO notes (section, heading, body) VALUES (?,?,?)",
                        (section, heading, body),
                    )
                    count += 1
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('fingerprint', ?)", (fingerprint,)
        )
        self.conn.commit()
        return count

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) c FROM notes").fetchone()["c"]

    def search(self, query: str, limit: int = 4) -> list[Passage]:
        terms = _fts_query(query)
        if not terms:
            return []
        try:
            rows = self.conn.execute(
                "SELECT section, heading, body FROM notes WHERE notes MATCH ? ORDER BY rank LIMIT ?",
                (terms, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        return [Passage(section=r["section"], heading=r["heading"], text=r["body"]) for r in rows]

    def close(self) -> None:
        self.conn.close()


_STOPWORDS = {
    "which",
    "what",
    "the",
    "a",
    "an",
    "of",
    "to",
    "and",
    "or",
    "is",
    "are",
    "for",
    "in",
    "on",
    "that",
    "this",
    "with",
    "following",
    "options",
    "option",
    "choose",
    "two",
    "three",
    "aws",
    "amazon",
    "service",
    "services",
    "company",
    "customer",
    "user",
    "users",
    "would",
    "should",
    "best",
    "most",
    "can",
    "will",
    "has",
    "have",
    "does",
    "do",
    "be",
    "by",
    "at",
    "as",
    "from",
}


def _fts_query(text: str) -> str:
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{2,}", text.lower())
    keep = [w for w in words if w not in _STOPWORDS]
    # Prefer rarer, longer terms and keep the query small so FTS5 ranking stays meaningful.
    keep = sorted(set(keep), key=lambda w: (-len(w), w))[:8]
    return " OR ".join(f'"{w}"' for w in keep)
