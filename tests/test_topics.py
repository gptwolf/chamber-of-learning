"""The topic map — the link between a note, a domain and the questions that test it."""

from __future__ import annotations

import pytest

from certdojo.core.bank import load_pool
from certdojo.core.models import CLF_C02
from certdojo.learn import notes
from certdojo.learn.topics import MIN_SCORE, TopicError, load_map, topic_by_id, topics_for_domain

CERT = "clf-c02"


@pytest.fixture(scope="module")
def topic_map():
    return load_map(CERT)


@pytest.fixture(scope="module")
def pool():
    return load_pool(CERT)


def test_every_shipped_note_is_reachable_from_some_topic(topic_map):
    """A note nobody can navigate to is a note nobody reads."""
    mapped = {name for topic in topic_map for name in topic.notes}
    assert set(notes.available(CERT)) == mapped


def test_every_topic_names_a_real_domain_and_real_files(topic_map):
    numbers = {d.number for d in CLF_C02.domains}
    for topic in topic_map:
        assert topic.domain in numbers, f"{topic.id} points at domain {topic.domain}"
        for filename in topic.notes:
            assert notes.note_path(CERT, filename).is_file(), f"{topic.id} -> {filename}"


def test_every_domain_has_topics(topic_map):
    for domain in CLF_C02.domains:
        assert topics_for_domain(CERT, domain.number), f"domain {domain.number} has no topics"


def test_topic_ids_are_unique_and_ordered_as_a_curriculum(topic_map):
    ids = [t.id for t in topic_map]
    assert len(ids) == len(set(ids))
    # The file's order is the teaching order, so it must be dense and start at 1.
    assert [t.order for t in topic_map] == list(range(1, len(ids) + 1))
    # Foundations first: domain 1 before domain 4.
    assert topic_map.topics[0].domain == 1


def test_every_topic_reads_out_some_notes(topic_map):
    for topic in topic_map:
        assert topic.section_count() > 0, f"{topic.id} selects no note sections"
        assert topic.study_text().strip(), f"{topic.id} has no prose to teach"


def test_named_sections_actually_exist(topic_map):
    """A typo'd heading would silently teach the wrong thing, so pin it."""
    for topic in topic_map:
        if not topic.sections:
            continue
        headings = {section.slug for doc in topic.docs() for section in doc.sections}
        for wanted in topic.sections:
            from certdojo.learn.notes import _slug

            assert _slug(wanted) in headings, f"{topic.id} names a missing section {wanted!r}"


def test_every_question_is_taught_by_some_topic(topic_map, pool):
    """Full coverage. A question no topic teaches is one Learn mode can never reach.

    This is the guard that keeps the map honest as banks are added: the failure message names
    exactly which questions fell through, and `certdojo learn coverage` prints the same list.
    """
    orphans = topic_map.unclaimed(pool)
    assert not orphans, "no topic teaches:\n" + "\n".join(
        f"  d{q.domain} {q.stem[:100]}" for q in orphans[:20]
    )


def test_topics_only_take_questions_from_domains_they_declare(topic_map, pool):
    for topic in topic_map:
        for question in topic.questions(pool):
            assert question.domain in topic.claim_domains, (
                f"{topic.id} (domain {topic.domain}, claims {topic.claims}) "
                f"took a domain-{question.domain} question"
            )


def test_a_borrowed_question_needs_more_evidence_than_an_owned_one(topic_map, pool):
    """One generic hit — 'Region', 'cost' — must not let a topic reach across the blueprint."""
    from certdojo.learn.topics import BORROWED_MIN_SCORE, MIN_SCORE

    assert BORROWED_MIN_SCORE > MIN_SCORE
    for topic in topic_map:
        for question in topic.questions(pool):
            if question.domain != topic.domain:
                assert topic.score(question) >= BORROWED_MIN_SCORE


def test_own_domain_wins_a_tie_against_a_borrowed_question(topic_map, pool):
    """Evidence leads; the blueprint breaks ties.

    A strongly-matching question filed in another domain *should* outrank a weakly-matching
    one filed in this topic's own — that is the whole point of allowing the borrow. What must
    not happen is a borrowed question jumping an equally-scoring one that genuinely belongs.
    """
    for topic in topic_map:
        ranked = topic.questions(pool)
        keys = [(-topic.score(q), q.domain != topic.domain, q.id) for q in ranked]
        assert keys == sorted(keys), f"{topic.id} is not ranked score-then-own-domain"


def test_every_topic_finds_questions_to_check_you_on(topic_map, pool):
    """A lesson with nothing to test is only half a lesson."""
    for topic in topic_map:
        owned = [q for q in topic.questions(pool) if q.domain == topic.domain]
        assert len(owned) >= 5, f"{topic.id} has too few questions of its own"


def test_questions_are_ranked_strongest_match_first(topic_map, pool):
    topic = topic_by_id(CERT, "s3")
    ranked = topic.questions(pool, limit=30)
    scores = [topic.score(q) for q in ranked]
    assert scores == sorted(scores, reverse=True)
    assert min(scores) >= MIN_SCORE


def test_claims_defaults_to_the_topics_own_domain(topic_map):
    for topic in topic_map:
        assert topic.claim_domains[0] == topic.domain
        assert len(set(topic.claim_domains)) == len(topic.claim_domains)


def test_keyword_matching_respects_word_boundaries(make_question):
    """Bare substring matching would let 'S3' hit 'S3x' and 'IAM' hit 'MIAMI'."""
    topic = topic_by_id(CERT, "iam")
    unrelated = make_question("q-miami", domain=2, stem="A team in Miami needs capacity.")
    assert topic.score(unrelated) == 0.0


def test_a_missing_map_says_where_it_looked():
    with pytest.raises(TopicError) as exc:
        load_map("no-such-cert")
    assert "no-such-cert" in str(exc.value)


def test_for_question_picks_the_topic_the_question_is_actually_about(topic_map, pool):
    """Subject beats filing. A shared-responsibility-of-S3 question is still an S3 question."""
    question = next(q for q in pool if "For Amazon S3" in q.stem)
    owner = topic_map.for_question(question)
    assert owner is not None
    assert owner.id == "s3"
    assert owner.owns(question)


def test_for_question_finds_an_owner_for_everything(topic_map, pool):
    assert all(topic_map.for_question(q) is not None for q in pool)
