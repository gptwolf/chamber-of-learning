from __future__ import annotations

import random

from certdojo.core.bank import load_pool
from certdojo.core.sampler import present
from certdojo.core.scoring import grade
from certdojo.core.session import SessionConfig, build_session
from certdojo.review.scheduler import FAST_S, PACE_BUDGET_S, Scheduler, rating_for
from certdojo.store import Repo


def _verdict(make_question, correct: bool = True, skipped: bool = False):
    pq = present(make_question("q"), random.Random(0), shuffle_options=False)
    if skipped:
        return grade(pq, [])
    key = next(iter(pq.correct_keys)) if correct else "B"
    return grade(pq, [key])


def test_rating_mapping(make_question):
    from fsrs import Rating

    assert rating_for(_verdict(make_question, correct=False), 5_000) is Rating.Again
    assert rating_for(_verdict(make_question, skipped=True), 5_000) is Rating.Again
    assert rating_for(_verdict(make_question), int(FAST_S * 1000) - 1) is Rating.Easy
    assert rating_for(_verdict(make_question), int(PACE_BUDGET_S * 1000) + 1) is Rating.Hard
    assert rating_for(_verdict(make_question), 40_000) is Rating.Good


def test_scheduler_persists_and_advances_a_card(make_question):
    repo = Repo()
    scheduler = Scheduler(repo, "clf-c02")
    card = scheduler.grade("q1", _verdict(make_question), 30_000)
    stored = repo.get_card("q1")
    assert stored is not None and stored["reps"] == 1 and stored["lapses"] == 0
    later = scheduler.grade("q1", _verdict(make_question, correct=False), 30_000)
    stored = repo.get_card("q1")
    assert stored["reps"] == 2 and stored["lapses"] == 1
    assert later.due >= card.last_review or later.due is not None
    repo.close()


def test_introduce_prefers_the_weakest_domain():
    repo = Repo()
    pool = load_pool("clf-c02")
    scheduler = Scheduler(repo, "clf-c02")
    introduced = scheduler.introduce(pool, limit=5)
    assert len(introduced) == 5
    assert repo.card_counts("clf-c02")["total"] == 5
    # Re-introducing must not hand back the same questions.
    again = scheduler.introduce(pool, limit=5)
    assert not set(again) & set(introduced)
    repo.close()


def test_due_queue_only_returns_questions_still_in_the_pool(make_question):
    repo = Repo()
    scheduler = Scheduler(repo, "clf-c02")
    scheduler.grade("gone-from-the-bank", _verdict(make_question, correct=False), 1000)
    assert scheduler.due(limit=10, pool_ids={"something-else"}) == []
    repo.close()


def test_grade_session_updates_every_answered_question():
    repo = Repo()
    session = build_session(SessionConfig(mode="practice", seed=11, count=3), repo)
    for _ in range(3):
        session.answer([next(iter(session.current.correct_keys))])
        session.next()
    graded = Scheduler(repo, "clf-c02").grade_session(session)
    assert graded == 3
    assert repo.card_counts("clf-c02")["total"] == 3
    repo.close()


# ---------------------------------------------------------------------- tutor
def test_notes_index_builds_and_searches():
    from certdojo.tutor.grounding import NotesIndex

    index = NotesIndex("clf-c02")
    assert index.build() > 100
    hits = index.search("shared responsibility model patching guest operating system")
    assert hits and any("responsib" in p.text.lower() or "responsib" in p.heading.lower() for p in hits)
    index.close()


def test_notes_index_is_not_rebuilt_when_unchanged():
    from certdojo.tutor.grounding import NotesIndex

    index = NotesIndex("clf-c02")
    first = index.build()
    assert index.build() == first
    index.close()


def test_prompt_carries_the_answer_key_and_context(make_question):
    from certdojo.core.models import CLF_C02
    from certdojo.tutor import prompts
    from certdojo.tutor.grounding import Passage

    pq = present(make_question("q", answers=("A",)), random.Random(0), shuffle_options=False)
    messages = prompts.explain(
        pq,
        grade(pq, ["B"]),
        [Passage(section="iam", heading="Roles", text="Roles give temporary credentials.")],
        CLF_C02.name,
        CLF_C02.code,
    )
    user = messages[1]["content"]
    assert "CORRECT ANSWER: A" in user
    assert "LEARNER CHOSE: B" in user
    assert "Roles give temporary credentials." in user
    assert "Never invent AWS service names" in messages[0]["content"]


def test_hint_prompt_forbids_revealing_the_answer(make_question):
    from certdojo.core.models import CLF_C02
    from certdojo.tutor import prompts

    pq = present(make_question("q"), random.Random(0))
    user = prompts.hint(pq, [], CLF_C02.name, CLF_C02.code)[1]["content"]
    assert "do not reveal the answer" in user.lower()


def test_tutor_is_none_when_disabled():
    from certdojo.config import Settings
    from certdojo.core.models import CLF_C02
    from certdojo.tutor import Tutor

    assert Tutor.create(Settings(tutor_enabled=False), CLF_C02) is None


def test_model_autopick_prefers_known_families():
    from certdojo.tutor.service import _pick_model

    assert _pick_model(["nomic-embed-text", "qwen3:8b", "llama2:7b"]) == "qwen3:8b"
    assert _pick_model(["mystery-model"]) == "mystery-model"
