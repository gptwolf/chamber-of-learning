"""Reader for the bundled study notes.

``tutor/grounding.py`` already chunks these files, but for retrieval: it throws away document
order and heading hierarchy because FTS5 does not care about either. A human reading a topic
does, so this is a separate, much simpler view of the same markdown — no index, no database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from certdojo import paths


@dataclass(frozen=True)
class Section:
    """One heading and the prose under it, in document order."""

    level: int
    heading: str
    body: str

    @property
    def slug(self) -> str:
        return _slug(self.heading)

    @property
    def is_empty(self) -> bool:
        return not self.body.strip()

    def summary(self, chars: int = 220) -> str:
        text = re.sub(r"\s+", " ", self.body).strip()
        return text if len(text) <= chars else text[: chars - 1].rstrip() + "…"


@dataclass(frozen=True)
class NoteDoc:
    """A single ``*.md`` study note, split into sections."""

    cert: str
    filename: str
    title: str
    sections: tuple[Section, ...]

    @classmethod
    def load(cls, cert: str, filename: str) -> NoteDoc:
        path = paths.PACKAGE_NOTES / cert / filename
        if not path.is_file():
            raise FileNotFoundError(f"no study note {filename!r} for {cert}")
        return cls.parse(cert, filename, path.read_text(encoding="utf-8"))

    @classmethod
    def parse(cls, cert: str, filename: str, markdown: str) -> NoteDoc:
        sections = _split(markdown)
        # The first h1 is the document title; the TOC that follows it is navigation, not content.
        title = sections[0].heading if sections else filename
        body = tuple(s for s in sections[1:] if not _is_toc(s))
        return cls(cert=cert, filename=filename, title=title, sections=body)

    def section(self, heading: str) -> Section | None:
        wanted = _slug(heading)
        return next((s for s in self.sections if s.slug == wanted), None)

    def select(self, headings: tuple[str, ...] | list[str] | None) -> tuple[Section, ...]:
        """The named sections in document order, or everything when nothing is named.

        A name matches its own section *and* everything nested under it, so a topic can claim
        "Pricing Models in AWS" without listing each ``###`` beneath it.
        """
        if not headings:
            return self.sections
        wanted = {_slug(h) for h in headings}
        out: list[Section] = []
        capture_below = 0
        for section in self.sections:
            if section.slug in wanted:
                out.append(section)
                capture_below = section.level
            elif capture_below and section.level > capture_below:
                out.append(section)
            else:
                capture_below = 0
        return tuple(out)

    @property
    def text(self) -> str:
        return "\n\n".join(f"{'#' * s.level} {s.heading}\n{s.body}".strip() for s in self.sections)


def available(cert: str) -> list[str]:
    """Every note filename shipped for a certification."""
    directory = paths.PACKAGE_NOTES / cert
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.glob("*.md"))


def _split(markdown: str) -> list[Section]:
    sections: list[Section] = []
    level, heading = 1, ""
    buffer: list[str] = []
    for line in markdown.splitlines():
        match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if match:
            if heading or buffer:
                sections.append(Section(level, heading, _tidy("\n".join(buffer))))
            level, heading, buffer = len(match.group(1)), match.group(2).strip(), []
        else:
            buffer.append(line)
    if heading or buffer:
        sections.append(Section(level, heading, _tidy("\n".join(buffer))))
    return sections


def _tidy(body: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def _is_toc(section: Section) -> bool:
    """The notes open with a generated anchor list; it is noise once you have a UI."""
    lines = [line for line in section.body.splitlines() if line.strip()]
    if not lines:
        return False
    links = sum(1 for line in lines if re.match(r"^\s*[-*]\s*\[.+\]\(#.+\)\s*$", line))
    return links >= max(3, len(lines) - 1)


_ANCHOR = re.compile(r"[^a-z0-9\s-]")


def _slug(heading: str) -> str:
    # The en dash below is deliberate, not a typo: the shipped notes use one in headings
    # such as "EC2 Section &ndash; Summary", and a topic map naming that heading must match.
    text = _ANCHOR.sub("", heading.lower().replace("&", " ").replace("–", "-"))  # noqa: RUF001
    return re.sub(r"[\s-]+", "-", text).strip("-")


def note_path(cert: str, filename: str) -> Path:
    return paths.PACKAGE_NOTES / cert / filename
