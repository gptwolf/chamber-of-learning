"""Importer parsing is tested against captured upstream snippets, never the live network."""

from __future__ import annotations

import json

from certdojo.banks.classify import guess_domain
from certdojo.banks.importers import IMPORTERS, get_importer
from certdojo.core.models import License

CCP_ROW = [
    {
        "id": "q004",
        "question": "Which of the following options are related to the reliability of AWS?",
        "options": {
            "A": "Applying the principle of least privilege",
            "B": "Automatically provisioning new resources to meet demand",
            "C": "All AWS services are Global Services",
            "D": "Providing compensation to customers",
            "E": "Ability to recover quickly from failures",
        },
        "answer": ["B", "E"],
        "explanation": "Reliability is about recovering from failure and meeting demand.",
        "isMultiAnswer": True,
        "taskStatement": "1.2",
        "services": ["ec2"],
    },
    {"id": "broken", "question": "no options here"},
]

DITECTREV_MD = """
### Which service records API calls?

- [ ] Amazon Inspector.
- [x] AWS CloudTrail.
- [ ] AWS Trusted Advisor.

**[⬆ Back to Top](#table-of-contents)**

### Which two are compute services? (Choose TWO)

- [x] Amazon EC2.
- [x] AWS Lambda.
- [ ] Amazon S3.
- [ ] Amazon Route 53.

**[⬆ Back to Top](#table-of-contents)**
"""

KANANINIRAV_MD = """
# Practice Exam 1

1. Which service records API calls?
    - A. Amazon Inspector.
    - B. AWS CloudTrail.
    - C. AWS Config.
    - D. AWS Trusted Advisor.

    <details markdown=1><summary markdown='span'>Answer</summary>
      Correct answer: B
    </details>

2. Which two relate to reliability? (Choose TWO)
    - A. Least privilege.
    - B. Automatic provisioning.
    - C. Global services.
    - D. Recovering quickly from failures.

    <details markdown=1><summary markdown='span'>Answer</summary>
      Correct answer: B, D
    </details>
"""


def test_registry_exposes_the_three_sources():
    assert set(IMPORTERS) == {"cloudcertprep", "ditectrev", "kananinirav"}


def test_only_permissive_sources_are_marked_vendorable():
    for importer in IMPORTERS.values():
        assert importer.vendorable == importer.license.redistributable


def test_ditectrev_is_never_vendorable():
    """It ships no LICENSE upstream, so certdojo must not redistribute it."""
    ditectrev = get_importer("ditectrev")
    assert ditectrev.license is License.UNKNOWN
    assert ditectrev.vendorable is False


def test_cloudcertprep_parses_and_skips_malformed_rows():
    questions = get_importer("cloudcertprep").parse_domain(json.dumps(CCP_ROW), cert="clf-c02", domain=1)
    assert len(questions) == 1, "the malformed row must be skipped, not fatal"
    question = questions[0]
    assert question.type == "multi"
    assert sorted(question.answer_keys) == ["B", "E"]
    assert question.domain == 1
    assert question.task_statement == "1.2"
    assert question.tags == ["ec2"]
    assert question.explanation


def test_ditectrev_parses_checkbox_markdown():
    questions = get_importer("ditectrev").parse(DITECTREV_MD, cert="clf-c02")
    assert len(questions) == 2
    single, multi = questions
    assert single.type == "single" and single.answer_keys == ["B"]
    assert multi.type == "multi" and multi.answer_keys == ["A", "B"]


def test_kananinirav_parses_numbered_exams():
    questions = get_importer("kananinirav").parse(KANANINIRAV_MD, cert="clf-c02", exam=1)
    assert len(questions) == 2
    assert questions[0].answer_keys == ["B"]
    assert questions[1].answer_keys == ["B", "D"] and questions[1].type == "multi"
    assert questions[0].id == "knv-clf-c02-e01-q001"


def test_untagged_questions_get_a_plausible_domain():
    assert guess_domain("Which service provides a designated Technical Account Manager?") == 4
    assert guess_domain("What does the shared responsibility model say about IAM?") == 2
    assert guess_domain("Which service stores objects in Amazon S3 buckets?") == 3
    assert guess_domain("Completely unrelated text") == 3  # documented fallback
