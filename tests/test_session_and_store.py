from __future__ import annotations

import pytest

from certdojo.core.models import get_cert
from certdojo.core.session import SessionConfig, build_session
from certdojo.store import Repo


def test_build_session_defaults_to_the_full_paper_for_exams():
    session = build_session(SessionConfig(mode="exam", seed=1))
    assert len(session) == get_cert("clf-c02").exam_questions


def test_practice_defaults_to_twenty():
    assert len(build_session(SessionConfig(mode="practice", seed=1))) == 20


def test_filters_narrow_the_pool():
    session = build_session(SessionConfig(mode="practice", seed=1, domains=[2], count=15))
    assert len(session) == 15
    assert {q.question.domain for q in session.questions} == {2}


def test_impossible_filter_raises():
    with pytest.raises(ValueError, match="no questions matched"):
        build_session(SessionConfig(mode="practice", search="zzzz-not-a-real-string-zzzz"))


def test_answer_records_verdict_and_timing():
    session = build_session(SessionConfig(mode="practice", seed=2, count=3))
    correct = next(iter(session.current.correct_keys))
    verdict = session.answer([correct])
    assert verdict.is_correct
    assert session.current.id in session.timings
    assert session.answered_count == 1


def test_navigation_stops_at_the_ends():
    session = build_session(SessionConfig(mode="practice", seed=2, count=2))
    assert session.prev() is False
    assert session.next() is True
    assert session.next() is False


def test_flags_toggle():
    session = build_session(SessionConfig(mode="practice", seed=2, count=2))
    assert session.toggle_flag() is True
    assert session.toggle_flag() is False


def test_finish_scores_unanswered_questions_as_wrong():
    session = build_session(SessionConfig(mode="practice", seed=4, count=4))
    score = session.finish()
    assert score.total == 4 and score.correct == 0 and score.skipped == 4


def test_session_persists_attempts_and_summary():
    repo = Repo()
    session = build_session(SessionConfig(mode="practice", seed=5, count=3), repo)
    session_id = repo.start_session(cert="clf-c02", mode="practice", seed=5)
    for _ in range(3):
        session.answer([next(iter(session.current.correct_keys))])
        session.next()
    score = session.finish()
    session.persist(repo, session_id, score)

    assert repo.total_attempts("clf-c02") == 3
    stats = repo.domain_stats("clf-c02")
    assert sum(n for _, n in stats.values()) == 3
    recent = repo.recent_sessions("clf-c02")
    assert recent and recent[0].correct == 3
    repo.close()


def test_missed_questions_come_back_in_review():
    repo = Repo()
    session = build_session(SessionConfig(mode="practice", seed=6, count=3), repo)
    session_id = repo.start_session(cert="clf-c02", mode="practice", seed=6)
    wrong_ids = []
    for _ in range(3):
        pq = session.current
        wrong = next(o.key for o in pq.options if o.key not in pq.correct_keys)
        session.answer([wrong])
        wrong_ids.append(pq.id)
        session.next()
    session.persist(repo, session_id, session.finish())

    review = build_session(SessionConfig(mode="review", missed_only=True, count=10), repo)
    assert {q.id for q in review.questions} == set(wrong_ids)
    repo.close()


def test_review_without_history_explains_itself():
    repo = Repo()
    with pytest.raises(ValueError, match="answer some questions first"):
        build_session(SessionConfig(mode="review", missed_only=True), repo)
    repo.close()


def test_flag_survives_into_the_database():
    repo = Repo()
    repo.set_flag("q1", "clf-c02", note="check this")
    assert repo.flagged_ids("clf-c02") == ["q1"]
    repo.clear_flag("q1")
    assert repo.flagged_ids("clf-c02") == []
    repo.close()


def test_time_limit_expiry(monkeypatch):
    session = build_session(SessionConfig(mode="exam", seed=7, count=5, time_limit_s=60))
    assert session.expired is False
    session.started_at -= 61
    assert session.expired is True
    assert session.remaining_s == 0
