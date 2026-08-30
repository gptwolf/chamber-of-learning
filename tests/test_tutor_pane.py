"""The tutor pane: a conversation you can click at, not a one-shot paragraph."""

from __future__ import annotations

import pytest

from certdojo.config import Settings
from certdojo.core.models import get_cert
from certdojo.core.session import SessionConfig, build_session
from certdojo.store import Repo
from certdojo.tui.app import CertDojoApp, QuizContext, QuizScreen
from certdojo.tui.tutor_pane import TutorPane
from certdojo.tutor import prompts

pytestmark = pytest.mark.asyncio

WIDE = (140, 40)
NARROW = (80, 40)


class StubConversation:
    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.asked: list[str] = []
        self.switched: list[str] = []

    def switch(self, mode_id: str) -> None:
        self.mode = mode_id
        self.switched.append(mode_id)

    def ask(self, text: str, *, on_reasoning=None):
        self.asked.append(text)
        yield f"<{self.mode}>"


class StubTutor:
    description = "stub tutor"

    def __init__(self) -> None:
        self.built: list[dict] = []

    def converse(self, **kwargs):
        self.built.append(kwargs)
        return StubConversation(kwargs.get("mode", "explain"))


def _app(*, tutor=None, size=WIDE):
    settings = Settings(tutor_enabled=tutor is not None)
    repo = Repo()
    ctx = QuizContext(repo=repo, settings=settings, cert=get_cert("clf-c02"), tutor=tutor)
    config = SessionConfig(cert="clf-c02", mode="practice", count=5, seed=7)
    return CertDojoApp(build_session(config, repo), ctx), ctx


def _text(pane: TutorPane) -> str:
    return str(pane.query_one("#tutor-text").content)


# ------------------------------------------------------------------- opening


async def test_the_pane_is_hidden_until_asked_for():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE):
        assert app.screen.query_one(TutorPane).display is False


async def test_question_mark_opens_it_and_t_closes_it():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        pane = app.screen.query_one(TutorPane)
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        assert pane.display is True
        await pilot.press("t")
        await pilot.pause()
        assert pane.display is False


async def test_it_opens_in_hint_before_you_answer_and_explain_after():
    tutor = StubTutor()
    app, _ = _app(tutor=tutor)
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        assert tutor.built[-1]["mode"] == "hint"
        await pilot.press("t")  # close
        await pilot.press("a")  # answer, revealing the question
        await pilot.pause()
        app.screen.query_one(TutorPane).reset()
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        assert tutor.built[-1]["mode"] == "explain"


async def test_explain_is_locked_until_the_answer_is_revealed():
    """Offering 'why is this the answer' before you have answered gives the game away."""
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        pane = app.screen.query_one(TutorPane)
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        assert pane.query_one("#chip-explain").click_enabled is False
        await pilot.press("a")
        await pilot.pause()
        assert pane.query_one("#chip-explain").click_enabled is True


# --------------------------------------------------------------------- modes


async def test_the_chips_are_the_modes():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE):
        pane = app.screen.query_one(TutorPane)
        for mode_id in prompts.QUESTION_MODES:
            chip = pane.query_one(f"#chip-{mode_id}")
            assert prompts.mode(mode_id).label in str(chip.content)


async def test_clicking_a_chip_switches_pedagogy_without_losing_the_thread():
    tutor = StubTutor()
    app, _ = _app(tutor=tutor)
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        conversation = pane.conversation
        assert await pilot.click("#chip-simpler")
        await pilot.pause(0.2)
        assert pane.conversation is conversation, "a chip must not restart the conversation"
        assert conversation.switched == ["simpler"]
        assert conversation.asked[-1] == prompts.mode("simpler").opener


async def test_the_active_chip_is_marked():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        await pilot.click("#chip-why")
        await pilot.pause(0.2)
        assert pane.query_one("#chip-why").has_class("-active")
        assert not pane.query_one("#chip-hint").has_class("-active")


async def test_explain_back_waits_for_you_to_type():
    """The Feynman mode's whole point is that the learner goes first."""
    from certdojo.learn.topics import topic_by_id
    from certdojo.tui.learn_screen import LessonScreen

    tutor = StubTutor()
    app, ctx = _app(tutor=tutor)
    async with app.run_test(size=WIDE) as pilot:
        # Explain-back is a topic mode, so it lives on the lesson screen's pane.
        app.push_screen(LessonScreen(ctx, topic_by_id("clf-c02", "iam")))
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        pane.display = True
        pane.choose("explain_back")
        await pilot.pause(0.2)
        assert pane.conversation.asked == [], "it must not answer before the learner speaks"
        assert "type your explanation" in _text(pane)
        pane.submit("IAM is about who can do what")
        await pilot.pause(0.2)
        assert pane.conversation.asked == ["IAM is about who can do what"]


# ------------------------------------------------------------------ follow-ups


async def test_a_follow_up_goes_to_the_same_conversation():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        pane.submit("but why not option C?")
        await pilot.pause(0.2)
        assert pane.conversation.asked[-1] == "but why not option C?"
        assert "but why not option C?" in _text(pane)


async def test_an_empty_follow_up_is_ignored():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        before = list(pane.conversation.asked)
        pane.submit("   ")
        await pilot.pause(0.2)
        assert pane.conversation.asked == before


async def test_the_transcript_survives_a_mode_change():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        pane.submit("first question")
        await pilot.pause(0.2)
        await pilot.click("#chip-why")
        await pilot.pause(0.2)
        assert "first question" in _text(pane)


async def test_moving_to_the_next_question_starts_a_fresh_conversation():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        assert pane.conversation is not None
        await pilot.press("a")
        await pilot.press("enter")
        await pilot.pause()
        assert pane.conversation is None
        assert pane.display is False


# ---------------------------------------------------------------- degradation


async def test_no_tutor_says_so_instead_of_hanging():
    app, _ = _app()  # tutor is None
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        pane = app.screen.query_one(TutorPane)
        assert pane.display is True
        pane.choose("hint")
        await pilot.pause(0.2)
        assert "No tutor is reachable" in _text(pane)


async def test_a_failing_tutor_reports_rather_than_crashing():
    class Broken(StubTutor):
        def converse(self, **kwargs):
            class Boom(StubConversation):
                def ask(self, text, *, on_reasoning=None):
                    raise RuntimeError("connection reset")
                    yield  # pragma: no cover

            return Boom(kwargs.get("mode", "explain"))

    app, _ = _app(tutor=Broken())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause(0.3)
        pane = app.screen.query_one(TutorPane)
        assert "tutor unavailable" in _text(pane)
        assert pane.busy is False, "a failure must not wedge the pane"


# ----------------------------------------------------------------- narrow term


async def test_a_narrow_terminal_stacks_the_pane_instead_of_squeezing_it():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=NARROW) as pilot:
        await pilot.pause()
        assert app.screen.query_one("#main").has_class("-narrow")


async def test_a_wide_terminal_puts_the_pane_beside_the_question():
    app, _ = _app(tutor=StubTutor())
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        assert not app.screen.query_one("#main").has_class("-narrow")
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        screen: QuizScreen = app.screen
        body = screen.query_one("#body").region
        pane = screen.query_one(TutorPane).region
        assert pane.x >= body.right, "the pane should sit beside the question, not over it"
