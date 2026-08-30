from __future__ import annotations

import pytest
from pydantic import ValidationError

from certdojo.core.models import CLF_C02, License, Option, Question, get_cert


def test_cert_blueprint_weights_sum_to_one():
    assert sum(d.weight for d in CLF_C02.domains) == pytest.approx(1.0)
    assert CLF_C02.exam_questions == 65
    assert CLF_C02.exam_minutes == 90


def test_scaled_score_puts_the_pass_mark_at_seventy_percent():
    assert CLF_C02.scaled_score(0, 65) == CLF_C02.scaled_min
    assert CLF_C02.scaled_score(65, 65) == CLF_C02.scaled_max
    # 70% raw is the boundary: at it we pass, one question below it we do not.
    assert CLF_C02.scaled_score(46, 65) >= CLF_C02.pass_scaled
    assert CLF_C02.scaled_score(44, 65) < CLF_C02.pass_scaled


def test_answer_key_must_exist_among_options(source):
    with pytest.raises(ValidationError, match="not among options"):
        Question(
            id="q",
            cert="clf-c02",
            domain=1,
            stem="?",
            options=[Option(key="A", text="a"), Option(key="B", text="b")],
            answer_keys=["C"],
            source=source,
        )


def test_single_answer_question_rejects_two_keys(source):
    with pytest.raises(ValidationError, match="single-answer"):
        Question(
            id="q",
            cert="clf-c02",
            domain=1,
            type="single",
            stem="?",
            options=[Option(key=k, text=k) for k in "ABC"],
            answer_keys=["A", "B"],
            source=source,
        )


def test_all_options_correct_is_rejected(source):
    with pytest.raises(ValidationError, match="every option marked correct"):
        Question(
            id="q",
            cert="clf-c02",
            domain=1,
            type="multi",
            stem="?",
            options=[Option(key=k, text=k) for k in "AB"],
            answer_keys=["A", "B"],
            source=source,
        )


def test_content_hash_ignores_id_wording_and_option_order(source):
    def build(qid: str, stem: str, keys: str) -> Question:
        return Question(
            id=qid,
            cert="clf-c02",
            domain=1,
            stem=stem,
            options=[Option(key=k, text={"A": "EC2", "B": "S3", "C": "RDS"}[k]) for k in keys],
            answer_keys=["B"],
            source=source,
        )

    # Same question, different id, different punctuation, options in a different order.
    assert build("a", "What is  S3?", "ABC").content_hash == build("b", "what is s3", "CBA").content_hash
    assert build("a", "What is S3?", "ABC").content_hash != build("b", "What is EC2?", "ABC").content_hash


def test_order_dependent_detects_all_of_the_above(source):
    question = Question(
        id="q",
        cert="clf-c02",
        domain=1,
        stem="?",
        options=[
            Option(key="A", text="EC2"),
            Option(key="B", text="S3"),
            Option(key="C", text="All of the above"),
        ],
        answer_keys=["C"],
        source=source,
    )
    assert question.order_dependent() is True


def test_license_redistributable_flags():
    assert License.MIT.redistributable
    assert not License.UNKNOWN.redistributable
    assert not License.PROPRIETARY.redistributable


def test_unknown_cert_raises():
    with pytest.raises(KeyError, match="unknown certification"):
        get_cert("nope")
