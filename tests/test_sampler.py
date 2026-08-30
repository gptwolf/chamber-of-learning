from __future__ import annotations

import random

from certdojo.core.models import CLF_C02
from certdojo.core.sampler import domain_quota, present, sample_exam, sample_practice


def test_exam_matches_the_published_domain_weights(pool):
    questions = sample_exam(pool, CLF_C02, random.Random(1))
    counts = dict.fromkeys((1, 2, 3, 4), 0)
    for pq in questions:
        counts[pq.question.domain] += 1
    # 65 questions at 24/30/34/12 %, apportioned by largest remainder.
    assert counts == {1: 16, 2: 19, 3: 22, 4: 8}
    assert sum(counts.values()) == CLF_C02.exam_questions


def test_quota_never_exceeds_what_the_pool_holds():
    available = {1: 2, 2: 100, 3: 100, 4: 100}
    quota = domain_quota(CLF_C02, 65, available)
    assert quota[1] == 2
    assert sum(quota.values()) == 65  # the shortfall is redistributed, not lost


def test_quota_caps_at_the_total_available():
    available = {1: 1, 2: 1, 3: 1, 4: 1}
    quota = domain_quota(CLF_C02, 65, available)
    assert sum(quota.values()) == 4


def test_same_seed_reproduces_the_same_paper(pool):
    first = sample_exam(pool, CLF_C02, random.Random(42))
    second = sample_exam(pool, CLF_C02, random.Random(42))
    assert [q.id for q in first] == [q.id for q in second]
    assert [o.text for o in first[0].options] == [o.text for o in second[0].options]


def test_different_seeds_produce_different_papers(pool):
    first = sample_exam(pool, CLF_C02, random.Random(1))
    second = sample_exam(pool, CLF_C02, random.Random(2))
    assert [q.id for q in first] != [q.id for q in second]


def test_option_shuffle_remaps_the_answer_key(make_question):
    question = make_question("q", answers=("C",))
    correct_text = question.option("C").text
    for seed in range(20):
        pq = present(question, random.Random(seed))
        assert len(pq.correct_keys) == 1
        key = next(iter(pq.correct_keys))
        # Whatever letter it now shows under, it must still be the same option text.
        assert pq.option(key).text == correct_text


def test_display_keys_are_always_sequential_from_a(make_question):
    pq = present(make_question("q", keys="ABCDE"), random.Random(7))
    assert [o.key for o in pq.options] == ["A", "B", "C", "D", "E"]


def test_shuffle_options_false_is_respected(make_question):
    question = make_question("q", shuffle_options=False)
    for seed in range(10):
        pq = present(question, random.Random(seed))
        assert [o.source_key for o in pq.options] == ["A", "B", "C", "D"]


def test_multi_answer_keys_all_remap(make_question):
    question = make_question("q", answers=("B", "D"))
    texts = {question.option(k).text for k in ("B", "D")}
    pq = present(question, random.Random(3))
    assert {pq.option(k).text for k in pq.correct_keys} == texts


def test_practice_never_repeats_a_question(pool):
    questions = sample_practice(pool, random.Random(5), count=50)
    assert len(questions) == 50
    assert len({q.id for q in questions}) == 50


def test_practice_caps_at_pool_size(pool):
    questions = sample_practice(pool, random.Random(5), count=10_000)
    assert len(questions) == len(pool)
