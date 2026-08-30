"""nastaso/cloudcertprep — MIT, ~1,050 CLF-C02 questions with explanations and domain files.

Upstream layout: ``src/data/<cert>/domain{1..4}.json``; each file is a JSON array of
``{id, question, options{A..E}, answer[], explanation, isMultiAnswer, taskStatement?, services?}``.
This is the default bundled bank — the MIT license lets us vendor it with attribution.
"""

from __future__ import annotations

import json
from typing import Any

from certdojo.banks.importers.base import ImportError_, http_get, register
from certdojo.core.bank import BankFile
from certdojo.core.models import License, Option, Question, Source

RAW = "https://raw.githubusercontent.com/nastaso/cloudcertprep/main/src/data/{cert}/domain{n}.json"

_DOMAIN_COUNT = {"clf-c02": 4, "aif-c01": 5, "saa-c03": 4}

SOURCE = Source(
    name="cloudcertprep",
    url="https://github.com/nastaso/cloudcertprep",
    license=License.MIT,
    attribution="© 2026 Alex Santonastaso — MIT License",
)


class CloudCertPrepImporter:
    name = "cloudcertprep"
    title = "CloudCertPrep (nastaso/cloudcertprep)"
    url = "https://github.com/nastaso/cloudcertprep"
    license = License.MIT
    vendorable = True
    certs = ("clf-c02", "aif-c01", "saa-c03")

    def fetch(self, cert: str) -> BankFile:
        cert = cert.lower()
        if cert not in _DOMAIN_COUNT:
            raise ImportError_(f"cloudcertprep has no data for {cert!r}")
        questions: list[Question] = []
        for n in range(1, _DOMAIN_COUNT[cert] + 1):
            payload = http_get(RAW.format(cert=cert, n=n)).text
            questions.extend(self.parse_domain(payload, cert=cert, domain=n))
        return BankFile(
            cert=cert,
            name=self.name,
            description="Community question bank with per-question explanations.",
            source=SOURCE,
            questions=questions,
        )

    def parse_domain(self, payload: str, *, cert: str, domain: int) -> list[Question]:
        try:
            rows = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ImportError_(f"cloudcertprep {cert} domain{domain}: bad JSON ({exc})") from exc
        if not isinstance(rows, list):
            raise ImportError_(f"cloudcertprep {cert} domain{domain}: expected a JSON array")
        out: list[Question] = []
        for row in rows:
            q = self._to_question(row, cert=cert, domain=domain)
            if q is not None:
                out.append(q)
        return out

    def _to_question(self, row: dict[str, Any], *, cert: str, domain: int) -> Question | None:
        try:
            options = [Option(key=k, text=str(v)) for k, v in sorted(row["options"].items())]
            answer = [str(a) for a in row["answer"]]
            multi = bool(row.get("isMultiAnswer")) or len(answer) > 1
            tags = [str(s) for s in (row.get("services") or [])]
            question = Question(
                id=f"ccp-{cert}-d{domain}-{row['id']}",
                cert=cert,
                domain=domain,
                task_statement=row.get("taskStatement"),
                type="multi" if multi else "single",
                stem=str(row["question"]),
                options=options,
                answer_keys=answer,
                explanation=(row.get("explanation") or None),
                tags=tags,
                source=SOURCE,
            )
        except (KeyError, TypeError, ValueError):
            return None  # skip malformed upstream rows rather than failing the whole import
        # Protect items whose options reference each other from option shuffling.
        if question.order_dependent():
            question = question.model_copy(update={"shuffle_options": False})
        return question


register(CloudCertPrepImporter())
