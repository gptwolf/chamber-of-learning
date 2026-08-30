"""The study plan: ordering, persistence, and what the tutor is allowed to change."""

from __future__ import annotations

import random

import pytest

from certdojo.core.bank import load_pool
from certdojo.core.sampler import present
from certdojo.core.scoring import grade
from certdojo.learn import plan as planning
from certdojo.learn.topics import load_map, topic_by_id
from certdojo.store import Repo

CERT = "clf-c02"


@pytest.fixture(scope="module")
def pool():
    return load_pool(CERT)


@pytest.fixture
def repo(tmp_path):
    return Repo(path=tmp_path / "plan.db")


def _answer(repo, pool, topic_id, *, correct: bool, count: int = 6) -> None:
    """Record real attempts, graded the real way, so the planner has something to read."""
    topic = topic_by_id(CERT, topic_id)
    rng = random.Random(0)
    session = repo.start_session(cert=CERT, mode="practice", seed=1)
    for question in topic.questions(pool, limit=count):
        pq = present(question, rng)
        keys = pq.correct_keys if correct else frozenset()
        repo.record(session, CERT, grade(pq, keys))


# ------------------------------------------------------------------------ order


def test_a_cold_plan_is_the_curriculum_not_the_mark_scheme(pool):
    """Domain 3 carries the most marks; sending a beginner there first is still wrong."""
    plan = planning.build_plan(CERT, None, pool)
    assert len(plan) == len(load_map(CERT))
    assert [i.topic_id for i in plan][:4] == [t.id for t in load_map(CERT).topics[:4]]
    assert plan.items[0].domain == 1


def test_the_plan_is_deterministic(pool, repo):
    _answer(repo, pool, "s3", correct=False)
    first = [i.topic_id for i in planning.build_plan(CERT, repo, pool)]
    second = [i.topic_id for i in planning.build_plan(CERT, repo, pool)]
    assert first == second


def test_getting_a_topic_wrong_moves_it_up(pool, repo):
    before = [i.topic_id for i in planning.build_plan(CERT, repo, pool)]
    _answer(repo, pool, "support-plans", correct=False)
    after = [i.topic_id for i in planning.build_plan(CERT, repo, pool)]
    assert after.index("support-plans") < before.index("support-plans")


def test_getting_a_topic_right_moves_it_down(pool, repo):
    _answer(repo, pool, "s3", correct=False)  # give the plan some history to work from
    before = [i.topic_id for i in planning.build_plan(CERT, repo, pool)]
    _answer(repo, pool, "iam", correct=True, count=12)
    after = [i.topic_id for i in planning.build_plan(CERT, repo, pool)]
    assert after.index("iam") > before.index("iam")


def test_reasons_explain_the_ordering(pool, repo):
    _answer(repo, pool, "vpc-networking", correct=False)
    plan = planning.build_plan(CERT, repo, pool)
    assert plan.item("vpc-networking").reason.endswith("attempts")
    # A different domain, so none of vpc-networking's questions can also be claimed by it.
    assert plan.item("support-plans").reason == "not practised yet"


def test_a_topic_you_keep_failing_outranks_one_you_have_never_opened(pool, repo):
    """Domain weight is a tilt, not a verdict — evidence has to be able to win."""
    _answer(repo, pool, "support-plans", correct=False, count=10)  # domain 4, lightest weight
    order = [i.topic_id for i in planning.build_plan(CERT, repo, pool)]
    assert order.index("support-plans") < order.index("machine-learning")  # domain 3, untouched


# ------------------------------------------------------------------ persistence


def test_plan_round_trips_through_sqlite(pool, repo):
    saved = planning.current(CERT, repo, pool)
    loaded = planning.load(CERT, repo)
    assert [i.topic_id for i in loaded] == [i.topic_id for i in saved]
    assert [i.position for i in loaded] == list(range(1, len(loaded) + 1))


def test_marking_a_topic_done_survives_a_rebuild(pool, repo):
    planning.current(CERT, repo, pool)
    repo.mark_topic_done(CERT, "iam")
    _answer(repo, pool, "s3", correct=False)  # change the stats so the order really moves
    rebuilt = planning.current(CERT, repo, pool, rebuild=True)
    assert [i.topic_id for i in rebuilt.done] == ["iam"]
    assert rebuilt.next_up.topic_id != "iam"


def test_unticking_a_topic_puts_it_back_in_the_queue(pool, repo):
    planning.current(CERT, repo, pool)
    repo.mark_topic_done(CERT, "iam")
    repo.mark_topic_done(CERT, "iam", done=False)
    plan = planning.load(CERT, repo)
    assert plan.done == []
    assert plan.item("iam").completed_at is None


def test_progress_counts_ticks(pool, repo):
    plan = planning.current(CERT, repo, pool)
    assert plan.progress == 0.0
    for item in plan.items[:5]:
        repo.mark_topic_done(CERT, item.topic_id)
    assert planning.load(CERT, repo).progress == pytest.approx(5 / len(plan))


# ----------------------------------------------------------------------- refine


def test_the_tutor_can_reorder_a_plan(pool, repo):
    plan = planning.current(CERT, repo, pool)
    plan, promoted = planning.refine_plan(
        plan, "Review S3 storage classes first, then IAM roles, then VPC endpoints."
    )
    assert promoted[:3] == ["s3", "iam", "vpc-networking"]
    assert [i.topic_id for i in plan][:3] == ["s3", "iam", "vpc-networking"]


def test_the_tutor_cannot_invent_a_topic(pool, repo):
    plan = planning.current(CERT, repo, pool)
    before = [i.topic_id for i in plan]
    plan, promoted = planning.refine_plan(plan, "Study AWS Quantum Ledger Blockchain Fabric.")
    assert promoted == []
    assert [i.topic_id for i in plan] == before


def test_refining_never_reorders_completed_work(pool, repo):
    planning.current(CERT, repo, pool)
    repo.mark_topic_done(CERT, "cloud-value")
    plan = planning.load(CERT, repo)
    plan, _ = planning.refine_plan(plan, "Start with S3 and IAM.")
    assert plan.items[0].topic_id == "cloud-value"
    assert plan.next_up.topic_id == "s3"


def test_empty_advice_changes_nothing(pool, repo):
    plan = planning.current(CERT, repo, pool)
    before = [i.topic_id for i in plan]
    plan, promoted = planning.refine_plan(plan, "   ")
    assert promoted == []
    assert [i.topic_id for i in plan] == before


def test_advise_returns_empty_without_a_tutor():
    assert planning.advise(None, object(), object()) == ""
