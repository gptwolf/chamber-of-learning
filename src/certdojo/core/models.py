"""Canonical question schema and certification specs.

Every importer normalizes third-party content into :class:`Question`. Nothing downstream
(sampler, scoring, TUI, speech, tutor) knows about upstream formats.
"""

from __future__ import annotations

import hashlib
import re
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

QuestionType = Literal["single", "multi"]


class License(str, Enum):
    MIT = "MIT"
    APACHE_2_0 = "Apache-2.0"
    CC_BY_4_0 = "CC-BY-4.0"
    CC_BY_SA_4_0 = "CC-BY-SA-4.0"
    PROPRIETARY = "proprietary"
    UNKNOWN = "unknown"

    @property
    def redistributable(self) -> bool:
        return self in {License.MIT, License.APACHE_2_0, License.CC_BY_4_0, License.CC_BY_SA_4_0}


class Source(BaseModel):
    """Provenance for a block of questions. Kept per-question so mixed banks stay honest."""

    model_config = ConfigDict(frozen=True)

    name: str
    url: str | None = None
    license: License = License.UNKNOWN
    attribution: str | None = None


class Option(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str = Field(min_length=1, max_length=2)
    text: str = Field(min_length=1)


class Question(BaseModel):
    """One multiple-choice item, independent of where it came from."""

    id: str
    cert: str
    domain: int = Field(ge=1)
    task_statement: str | None = None
    type: QuestionType = "single"
    stem: str = Field(min_length=1)
    options: list[Option] = Field(min_length=2)
    answer_keys: list[str] = Field(min_length=1)
    explanation: str | None = None
    references: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    #: False for items whose options are order-dependent ("All of the above", "Both A and B").
    shuffle_options: bool = True
    source: Source

    @field_validator("stem")
    @classmethod
    def _strip_stem(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def _check_answers(self) -> Question:
        keys = {opt.key for opt in self.options}
        unknown = [k for k in self.answer_keys if k not in keys]
        if unknown:
            raise ValueError(f"{self.id}: answer key(s) {unknown} not among options {sorted(keys)}")
        if len(set(self.answer_keys)) != len(self.answer_keys):
            raise ValueError(f"{self.id}: duplicate answer keys")
        if self.type == "single" and len(self.answer_keys) != 1:
            raise ValueError(f"{self.id}: single-answer question with {len(self.answer_keys)} keys")
        if self.type == "multi" and len(self.answer_keys) < 2:
            raise ValueError(f"{self.id}: multi-answer question with < 2 keys")
        if len(self.answer_keys) >= len(self.options):
            raise ValueError(f"{self.id}: every option marked correct")
        return self

    @property
    def content_hash(self) -> str:
        """Stable identity for dedupe across banks: normalized stem + sorted option texts."""
        norm = _normalize(self.stem)
        opts = "|".join(sorted(_normalize(o.text) for o in self.options))
        return hashlib.sha256(f"{norm}||{opts}".encode()).hexdigest()[:16]

    def option(self, key: str) -> Option:
        for opt in self.options:
            if opt.key == key:
                return opt
        raise KeyError(key)

    def order_dependent(self) -> bool:
        """True when option text refers to other options, so shuffling would corrupt it."""
        pattern = re.compile(
            r"\b(all|none|both|either|neither)\s+of\s+(the\s+)?(above|these|them)\b"
            r"|\bboth\s+[a-e]\s+and\s+[a-e]\b"
            r"|\b(answers?|options?|choices?)\s+[a-e]\b",
            re.IGNORECASE,
        )
        return any(pattern.search(o.text) for o in self.options)


_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]")


def _normalize(text: str) -> str:
    return _WS.sub(" ", _PUNCT.sub("", text.lower())).strip()


class DomainSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    number: int
    name: str
    weight: float = Field(gt=0, le=1)
    short: str


class CertSpec(BaseModel):
    """Everything exam mode needs to build a realistic paper."""

    model_config = ConfigDict(frozen=True)

    code: str
    name: str
    exam_questions: int
    exam_minutes: int
    scaled_min: int
    scaled_max: int
    pass_scaled: int
    domains: tuple[DomainSpec, ...]

    def domain(self, number: int) -> DomainSpec:
        for d in self.domains:
            if d.number == number:
                return d
        raise KeyError(number)

    def scaled_score(self, correct: int, total: int) -> int:
        """Map a raw ratio onto the reported scaled range.

        AWS does not publish its scaling, so this is an honest linear approximation:
        the pass mark sits exactly at the published passing scaled score.
        """
        if total <= 0:
            return self.scaled_min
        ratio = correct / total
        # 70% raw is treated as the pass boundary; below and above scale linearly.
        pivot = 0.70
        if ratio <= pivot:
            span = self.pass_scaled - self.scaled_min
            return round(self.scaled_min + span * (ratio / pivot))
        span = self.scaled_max - self.pass_scaled
        return round(self.pass_scaled + span * ((ratio - pivot) / (1 - pivot)))


CLF_C02 = CertSpec(
    code="clf-c02",
    name="AWS Certified Cloud Practitioner",
    exam_questions=65,
    exam_minutes=90,
    scaled_min=100,
    scaled_max=1000,
    pass_scaled=700,
    domains=(
        DomainSpec(number=1, name="Cloud Concepts", weight=0.24, short="concepts"),
        DomainSpec(number=2, name="Security and Compliance", weight=0.30, short="security"),
        DomainSpec(number=3, name="Cloud Technology and Services", weight=0.34, short="technology"),
        DomainSpec(number=4, name="Billing, Pricing, and Support", weight=0.12, short="billing"),
    ),
)

CERTS: dict[str, CertSpec] = {CLF_C02.code: CLF_C02}


def get_cert(code: str) -> CertSpec:
    try:
        return CERTS[code.lower()]
    except KeyError:
        raise KeyError(f"unknown certification {code!r}; known: {sorted(CERTS)}") from None
