"""kananinirav/AWS-Certified-Cloud-Practitioner-Notes — MIT.

Provides 20+ numbered practice exams in markdown plus a ``sections/`` study-notes corpus that
certdojo uses to ground the tutor. MIT-licensed, so both are vendorable with attribution.

Question format::

    1. Stem text?
        - A. Option one.
        - B. Option two.

        <details ...><summary ...>Answer</summary>
          Correct answer: B
        </details>
"""

from __future__ import annotations

import re

from certdojo.banks.classify import guess_domain
from certdojo.banks.importers.base import ImportError_, http_get, register
from certdojo.core.bank import BankFile
from certdojo.core.models import License, Option, Question, Source

REPO = "kananinirav/AWS-Certified-Cloud-Practitioner-Notes"
RAW = f"https://raw.githubusercontent.com/{REPO}/master/practice-exam/practice-exam-{{n}}.md"
NOTES_RAW = f"https://raw.githubusercontent.com/{REPO}/master/sections/{{name}}"
MAX_EXAMS = 30  # upstream grows over time; missing files are skipped

NOTE_SECTIONS = (
    "cloud_computing.md",
    "global_infrastructure.md",
    "iam.md",
    "ec2.md",
    "ec2_storage.md",
    "elb_asg.md",
    "s3.md",
    "databases.md",
    "other_compute.md",
    "deploying.md",
    "cloud_integration.md",
    "cloud_monitoring.md",
    "vpc.md",
    "security_compliance.md",
    "advanced_identity.md",
    "machine_learning.md",
    "other_aws_services.md",
    "account_management_billing_support.md",
    "architecting_and_ecosystem.md",
)

_QUESTION = re.compile(r"^(?P<num>\d+)\.\s+(?P<stem>.+?)\s*$")
_OPTION = re.compile(r"^\s+-\s+(?P<key>[A-H])\.\s+(?P<text>.+?)\s*$")
_ANSWER = re.compile(r"Correct answer:\s*(?P<keys>[A-H](?:\s*,\s*[A-H])*)", re.IGNORECASE)

SOURCE = Source(
    name="kananinirav",
    url=f"https://github.com/{REPO}",
    license=License.MIT,
    attribution="© Nirav Kanani — MIT License",
)


class KananiniravImporter:
    name = "kananinirav"
    title = "AWS CCP Notes & Practice Exams (kananinirav)"
    url = f"https://github.com/{REPO}"
    license = License.MIT
    vendorable = True
    certs = ("clf-c02",)

    def fetch(self, cert: str) -> BankFile:
        cert = cert.lower()
        if cert != "clf-c02":
            raise ImportError_(f"kananinirav only covers clf-c02, not {cert!r}")
        questions: list[Question] = []
        misses = 0
        for n in range(1, MAX_EXAMS + 1):
            try:
                text = http_get(RAW.format(n=n)).text
            except ImportError_:
                misses += 1
                if misses >= 3:  # three consecutive gaps means we ran off the end
                    break
                continue
            misses = 0
            questions.extend(self.parse(text, cert=cert, exam=n))
        if not questions:
            raise ImportError_("kananinirav: parsed zero questions")
        return BankFile(
            cert=cert,
            name=self.name,
            description="Practice exams from the AWS CCP Notes repository.",
            source=SOURCE,
            questions=questions,
        )

    def parse(self, markdown: str, *, cert: str, exam: int) -> list[Question]:
        out: list[Question] = []
        num: str | None = None
        stem: str | None = None
        opts: list[tuple[str, str]] = []

        def flush(answer_keys: list[str]) -> None:
            nonlocal num, stem, opts
            if stem and len(opts) >= 2 and answer_keys:
                q = self._build(stem, opts, answer_keys, cert=cert, exam=exam, num=num or "0")
                if q is not None:
                    out.append(q)
            num, stem, opts = None, None, []

        for line in markdown.splitlines():
            option = _OPTION.match(line)
            if option and stem:
                opts.append((option.group("key"), option.group("text")))
                continue
            answer = _ANSWER.search(line)
            if answer and stem:
                flush([k.strip().upper() for k in answer.group("keys").split(",")])
                continue
            question = _QUESTION.match(line)
            if question:
                if stem:  # previous block had no answer -> discard it
                    num, stem, opts = None, None, []
                num, stem = question.group("num"), question.group("stem")
        return out

    def _build(
        self,
        stem: str,
        opts: list[tuple[str, str]],
        answer_keys: list[str],
        *,
        cert: str,
        exam: int,
        num: str,
    ) -> Question | None:
        options = [Option(key=k, text=t) for k, t in opts]
        keys = {k for k, _ in opts}
        answer_keys = [k for k in answer_keys if k in keys]
        if not answer_keys or len(answer_keys) >= len(options):
            return None
        try:
            question = Question(
                id=f"knv-{cert}-e{exam:02d}-q{int(num):03d}",
                cert=cert,
                domain=guess_domain(stem, [t for _, t in opts]),
                type="multi" if len(answer_keys) > 1 else "single",
                stem=stem,
                options=options,
                answer_keys=answer_keys,
                tags=[f"exam-{exam}"],
                source=SOURCE,
            )
        except ValueError:
            return None
        if question.order_dependent():
            question = question.model_copy(update={"shuffle_options": False})
        return question

    def fetch_notes(self) -> dict[str, str]:
        """Study-notes corpus used to ground the tutor. Returns {section_name: markdown}."""
        notes: dict[str, str] = {}
        for name in NOTE_SECTIONS:
            try:
                notes[name] = http_get(NOTES_RAW.format(name=name)).text
            except ImportError_:
                continue
        return notes


register(KananiniravImporter())
