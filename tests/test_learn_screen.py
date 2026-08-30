"""Learn mode driven headlessly: browse, read, teach-then-test, plan, ask.

The tutor here is a stub object handed straight to :class:`QuizContext`, which bypasses both
the HTTP client and the server bootstrap. Nothing in this file touches a network.
"""

from __future__ import annotations

import pytest

from certdojo.config import Settings
from certdojo.core.models import get_cert
from certdojo.learn import plan as planning
from certdojo.learn.topics import topic_by_id
from certdojo.store import Repo
from certdojo.tui.app import CertDojoApp, QuizContext, QuizScreen
from certdojo.tui.ask_screen import AskScreen
from certdojo.tui.learn_screen import LearnScreen, LessonScreen, ReadScreen, TopicScreen
from certdojo.tui.plan_screen import PlanScreen
from certdojo.tui.tutor_pane import TutorPane

pytestmark = pytest.mark.asyncio

WIDE = (140, 40)
CERT = "clf-c02"


class StubConversation:
    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.asked: list[str] = []

    def switch(self, mode_id: str) -> None:
        self.mode = mode_id

    def ask(self, text: str, *, on_reasoning=None):
        self.asked.append(text)
        yield f"[{self.mode}] "
        yield "grounded answer"

    def open(self, *, on_reasoning=None):
        return self.ask("opener", on_reasoning=on_reasoning)


class StubTutor:
    description = "stub tutor"

    def __init__(self) -> None:
        self.conversations: list[StubConversation] = []

    def converse(self, *, mode: str = "explain", **kwargs):
        conversation = StubConversation(mode)
        self.conversations.append(conversation)
        return conversation

    def explain_stream(self, pq, verdict=None):
        yield "because the answer key says so"

    def weak_spots(self, score, misses):
        return "Review S3 storage classes first."


def _app(*, tutor=None):
    settings = Settings(tutor_enabled=tutor is not None)
    repo = Repo()
    ctx = QuizContext(repo=repo, settings=settings, cert=get_cert(CERT), tutor=tutor)
    return CertDojoApp(None, ctx), ctx


async def _drain_lesson(pilot, screen, *, correct: bool = True, cap: int = 60) -> None:
    for _ in range(cap):
        if screen.phase == "done":
            return
        if screen.revealed:
            await pilot.press("enter")
        else:
            keys = sorted(screen.current.correct_keys) if correct else ["a"]
            for key in keys:
                await pilot.press(key.lower())
        await pilot.pause()
    raise AssertionError(f"lesson never finished (phase={screen.phase}, asked={screen.asked})")


# -------------------------------------------------------------------- the menu


async def test_the_menu_finally_has_a_learn_item():
    app, _ = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        rows = str(app.screen.query_one("#menu").options[0].prompt)
        assert "Learn" in rows
        await pilot.press("l")
        await pilot.pause()
        assert isinstance(app.screen, LearnScreen)


async def test_the_menu_offers_the_plan_and_the_tutor():
    app, _ = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        await pilot.press("n")
        await pilot.pause()
        assert isinstance(app.screen, PlanScreen)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        assert isinstance(app.screen, AskScreen)


async def test_the_menu_names_the_next_topic_once_a_plan_exists():
    app, _ctx = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        assert "start learning" in str(app.screen.query_one("#summary").content)
        await pilot.press("n")  # opening the plan creates it
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert "next up" in str(app.screen.query_one("#summary").content)


# ------------------------------------------------------------- browse and read


async def test_learn_lists_every_topic_grouped_by_domain():
    app, _ = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("l")
        await pilot.pause()
        screen: LearnScreen = app.screen
        from certdojo.learn.topics import load_topics

        assert len(screen._topics) == len(load_topics(CERT))
        # Four domain captions on top of the topics themselves.
        assert screen.query_one("#learn-list").option_count == len(screen._topics) + 4


async def test_picking_a_topic_opens_it():
    app, _ = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("l")
        await pilot.pause()
        # The list opens on the first real topic, not the disabled domain caption above it.
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, TopicScreen)
        assert app.screen.topic.id == "cloud-value"


async def test_reading_a_topic_needs_no_model():
    app, _ = _app()  # no tutor at all
    async with app.run_test(size=WIDE) as pilot:
        app.push_screen(TopicScreen(app.ctx, topic_by_id(CERT, "iam")))
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, ReadScreen)
        body = str(app.screen.query_one("#reader").children[0].content)
        assert "IAM" in body
        assert len(body) > 2000, "the notes did not render"


async def test_practising_a_topic_reuses_the_quiz_engine():
    app, _ = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(TopicScreen(app.ctx, topic_by_id(CERT, "s3")))
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()
        assert isinstance(app.screen, QuizScreen)
        topic = topic_by_id(CERT, "s3")
        from certdojo.core.bank import load_pool

        wanted = set(topic.question_ids(load_pool(CERT)))
        assert {pq.id for pq in app.screen.session.questions} <= wanted


async def test_marking_a_topic_studied_from_its_screen():
    app, ctx = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(TopicScreen(ctx, topic_by_id(CERT, "vpc-networking")))
        await pilot.pause()
        await pilot.click("#act-toggle_done")
        await pilot.pause()
        assert "vpc-networking" in ctx.repo.completed_topics(CERT)
        assert "Unmark" in str(app.screen.query_one("#act-toggle_done").content)


# ------------------------------------------------------------------- the lesson


async def test_a_lesson_teaches_then_tests_then_schedules():
    tutor = StubTutor()
    app, ctx = _app(tutor=tutor)
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(LessonScreen(ctx, topic_by_id(CERT, "iam")))
        await pilot.pause()
        screen: LessonScreen = app.screen
        assert screen.phase == "teach"
        assert tutor.conversations[0].mode == "teach", "the lesson must open in teach mode"
        await pilot.pause(0.2)
        assert "grounded answer" in str(screen.query_one("#lesson-text").content)

        await pilot.press("enter")
        await pilot.pause()
        assert screen.phase == "check"
        await _drain_lesson(pilot, screen)

        assert screen.asked == screen.right > 0
        assert ctx.repo.total_attempts(CERT) == screen.asked
        assert ctx.repo.card_counts(CERT)["total"] == screen.asked, "checks must feed FSRS"
        assert ctx.repo.lesson_stats(CERT)["iam"] == (screen.right, screen.asked)


async def test_finishing_a_lesson_ticks_the_topic_off_the_plan():
    app, ctx = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(LessonScreen(ctx, topic_by_id(CERT, "integration")))
        await pilot.pause(0.2)
        await pilot.press("enter")
        await pilot.pause()
        await _drain_lesson(pilot, app.screen)
        assert "integration" in ctx.repo.completed_topics(CERT)
        plan = planning.load(CERT, ctx.repo)
        assert plan.item("integration").done is True


async def test_a_missed_check_comes_back_before_the_end():
    """Getting it wrong must not just show the answer and move on."""
    app, ctx = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(LessonScreen(ctx, topic_by_id(CERT, "monitoring")))
        await pilot.pause(0.2)
        await pilot.press("enter")
        await pilot.pause()
        screen: LessonScreen = app.screen
        queued = len(screen.queue)
        wrong = next(o.key for o in screen.current.options if o.key not in screen.current.correct_keys)
        asked_id = screen.current.id
        await pilot.press(wrong.lower())
        await pilot.pause(0.2)
        assert screen.revealed is True
        if screen.current.is_multi:
            pytest.skip("multi-answer question needs two keys; covered by the drain test")
        assert len(screen.queue) == queued + 1
        assert screen.queue[-1].id == asked_id


async def test_a_lesson_without_a_model_still_teaches_from_the_notes():
    app, ctx = _app()  # no tutor
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(LessonScreen(ctx, topic_by_id(CERT, "encryption")))
        await pilot.pause()
        body = str(app.screen.query_one("#lesson-text").content)
        assert "KMS" in body
        assert "No tutor available" in body
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen.phase == "check", "the checks must run with or without a model"


# --------------------------------------------------------------------- the plan


async def test_the_plan_screen_shows_progress_and_the_next_topic():
    app, ctx = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(PlanScreen(ctx))
        await pilot.pause()
        from certdojo.learn.topics import load_topics

        screen: PlanScreen = app.screen
        assert len(screen.plan) == len(load_topics(CERT))
        summary = str(screen.query_one("#plan-summary").content)
        assert "topics studied" in summary
        assert "Next:" in summary


async def test_ticking_from_the_plan_screen():
    app, ctx = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(PlanScreen(ctx))
        await pilot.pause()
        first = app.screen.plan.items[0].topic_id
        await pilot.press("space")
        await pilot.pause()
        assert first in ctx.repo.completed_topics(CERT)
        assert app.screen.plan.item(first).done is True


async def test_the_plan_sends_you_into_a_lesson():
    app, ctx = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(PlanScreen(ctx))
        await pilot.pause()
        expected = app.screen.plan.items[0].topic_id
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, LessonScreen)
        assert app.screen.topic.id == expected


# ---------------------------------------------------------------------- ask


async def test_ask_offers_to_start_the_server_when_nothing_answers():
    app, ctx = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(AskScreen(ctx))
        await pilot.pause()
        intro = str(app.screen.query_one("#ask-intro").content)
        assert "nothing is answering" in intro
        assert app.screen.query_one("#act-start_llm").click_enabled is True


async def test_ask_uses_the_tutor_when_there_is_one():
    tutor = StubTutor()
    app, ctx = _app(tutor=tutor)
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        app.push_screen(AskScreen(ctx))
        await pilot.pause()
        assert "connected" in str(app.screen.query_one("#ask-intro").content)
        pane = app.screen.query_one(TutorPane)
        pane.choose("guide")
        await pilot.pause(0.2)
        assert tutor.conversations[-1].mode == "guide"
        assert "grounded answer" in str(pane.query_one("#tutor-text").content)
