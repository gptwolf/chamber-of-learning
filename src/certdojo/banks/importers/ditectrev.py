"""Ditectrev practice-test repos — markdown checkbox format, **no LICENSE file upstream**.

GitHub's license API returns 404 for these repositories, so the content is all-rights-reserved
as far as we can tell. certdojo therefore never vendors it: this importer downloads to the
user's own machine, on their explicit request, and prints the caveat.
"""

from __future__ import annotations

import re

from certdojo.banks.classify import guess_domain
from certdojo.banks.importers.base import ImportError_, http_get, register
from certdojo.core.bank import BankFile
from certdojo.core.models import License, Option, Question, Source

REPOS = {
    "clf-c02": (
        "Amazon-Web-Services-AWS-Certified-Cloud-Practitioner-CLF-C02-Practice-Tests-Exams-Questions-Answers"
    ),
    "saa-c03": (
        "Amazon-Web-Services-AWS-Certified-Solutions-Architect-Associate-SAA-C03"
        "-Practice-Tests-Exams-Questions-Answers"
    ),
    "dva-c02": ("Amazon-Web-Services-AWS-Developer-Associate-DVA-C02-Practice-Tests-Exams-Questions-Answers"),
}
RAW = "https://raw.githubusercontent.com/Ditectrev/{repo}/main/README.md"

_HEADING = re.compile(r"^###\s+(?P<stem>.+?)\s*$")
_OPTION = re.compile(r"^-\s+\[(?P<mark>[ xX])\]\s+(?P<text>.+?)\s*$")
_CHOOSE_N = re.compile(r"\(choose\s+(two|three|four|\d+)\)", re.IGNORECASE)
_LETTERS = "ABCDEFGH"

SOURCE = Source(
    name="ditectrev",
    url="https://github.com/Ditectrev",
    license=License.UNKNOWN,
    attribution="Ditectrev — no upstream license file; imported locally, not redistributed",
)

NOTICE = (
    "Ditectrev publishes no LICENSE file, so this content is not redistributable. "
    "certdojo imports it to your machine only; do not commit or share the generated bank."
)


class DitectrevImporter:
    name = "ditectrev"
    title = "Ditectrev practice tests (markdown)"
    url = "https://github.com/Ditectrev"
    license = License.UNKNOWN
    vendorable = False
    certs = tuple(REPOS)

    def fetch(self, cert: str) -> BankFile:
        cert = cert.lower()
        if cert not in REPOS:
            raise ImportError_(f"ditectrev has no repo mapped for {cert!r}")
        markdown = http_get(RAW.format(repo=REPOS[cert])).text
        questions = self.parse(markdown, cert=cert)
        if not questions:
            raise ImportError_("ditectrev: parsed zero questions (upstream format may have changed)")
        return BankFile(
            cert=cert,
            name=self.name,
            description=NOTICE,
            source=SOURCE,
            questions=questions,
        )

    def parse(self, markdown: str, *, cert: str) -> list[Question]:
        out: list[Question] = []
        stem: str | None = None
        opts: list[tuple[bool, str]] = []

        def flush() -> None:
            nonlocal stem, opts
            if stem and len(opts) >= 2:
                q = self._build(stem, opts, cert=cert, index=len(out) + 1)
                if q is not None:
                    out.append(q)
            stem, opts = None, []

        for line in markdown.splitlines():
            heading = _HEADING.match(line)
            if heading:
                flush()
                stem = heading.group("stem")
                continue
            option = _OPTION.match(line)
            if option and stem:
                opts.append((option.group("mark").lower() == "x", option.group("text")))
                continue
            if line.startswith("**[") and stem:  # "Back to Top" separator ends a block
                flush()
        flush()
        return out

    def _build(self, stem: str, opts: list[tuple[bool, str]], *, cert: str, index: int) -> Question | None:
        options = [Option(key=_LETTERS[i], text=text) for i, (_, text) in enumerate(opts)]
        answer = [_LETTERS[i] for i, (correct, _) in enumerate(opts) if correct]
        if not answer or len(answer) >= len(options):
            return None
        multi = len(answer) > 1 or bool(_CHOOSE_N.search(stem))
        if multi and len(answer) < 2:
            return None  # "(Choose TWO)" with one marked answer means upstream is broken
        try:
            question = Question(
                id=f"dit-{cert}-{index:04d}",
                cert=cert,
                domain=guess_domain(stem, [t for _, t in opts]),
                type="multi" if multi else "single",
                stem=stem,
                options=options,
                answer_keys=answer,
                source=SOURCE,
            )
        except ValueError:
            return None
        if question.order_dependent():
            question = question.model_copy(update={"shuffle_options": False})
        return question


register(DitectrevImporter())
