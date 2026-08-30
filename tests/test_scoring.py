from __future__ import annotations

import random

from certdojo.core.models import CLF_C02
from certdojo.core.sampler import present
from certdojo.core.scoring import grade, report


def _present(question):
    return present(question, random.Random(0), shuffle_options=False)


def test_single_answer_correct(make_question):
    pq = _present(make_question("q", answers=("A",)))
    verdict = grade(pq, ["a"])  # case-insensitive
    assert verdict.is_correct and verdict.partial == 1.0 and not verdict.skipped


def test_single_answer_wrong(make_question):
    pq = _present(make_question("q", answers=("A",)))
    verdict = grade(pq, ["B"])
    assert not verdict.is_correct
    assert verdict.wrong == {"B"} and verdict.missed == {"A"}


def test_empty_answer_counts_as_skipped(make_question):
    pq = _present(make_question("q"))
    verdict = grade(pq, [])
    assert verdict.skipped and not verdict.is_correct and verdict.partial == 0.0


def test_multi_answer_is_all_or_nothing(make_question):
    pq = _present(make_question("q", answers=("A", "B")))
    assert grade(pq, ["A", "B"]).is_correct
    half = grade(pq, ["A"])
    assert not half.is_correct
    assert half.partial == 0.5  # partial credit is tracked, but correctness is not partial


def test_partial_credit_penalises_wrong_picks(make_question):
    pq = _present(make_question("q", answers=("A", "B")))
    assert grade(pq, ["A", "C"]).partial == 0.0  # one right, one wrong -> nothing
    assert grade(pq, ["A", "B", "C"]).partial == 0.5


def test_report_aggregates_by_domain(make_question):
    verdicts = [
        grade(_present(make_question(f"d1-{i}", domain=1)), ["A" if i % 2 == 0 else "B"]) for i in range(4)
    ] + [grade(_present(make_question("d2-0", domain=2)), ["A"])]
    score = report(CLF_C02, verdicts)
    assert score.total == 5
    assert score.by_domain() == {1: (2, 4), 2: (1, 1)}
    assert score.weak_domains(threshold=0.7) == [1]


def test_report_pass_fail_uses_the_scaled_score(make_question):
    correct = [grade(_present(make_question(f"q{i}")), ["A"]) for i in range(50)]
    wrong = [grade(_present(make_question(f"w{i}")), ["B"]) for i in range(15)]
    score = report(CLF_C02, correct + wrong)
    assert score.correct == 50 and score.total == 65
    assert score.passed is True
    assert score.scaled >= CLF_C02.pass_scaled
