"""Headless TUI tests driven by Textual's Pilot — no terminal required."""

from __future__ import annotations

import pytest

from certdojo.core.session import SessionConfig, build_session
from certdojo.tui.app import CertDojoApp, QuizContext, QuizScreen, ResultsScreen

pytestmark = pytest.mark.asyncio


def _app(**config_kw):
    session = build_session(SessionConfig(mode="practice", seed=99, count=8, **config_kw))
    _goto_kind(session, multi=False)
    return CertDojoApp(session, QuizContext(repo=None)), session


def _goto_kind(session, *, multi: bool) -> None:
    """Park the cursor on the first single- or multi-answer question in the session."""
    index = next((i for i, q in enumerate(session.questions) if q.is_multi is multi), None)
    assert index is not None, f"session has no {'multi' if multi else 'single'}-answer question"
    session.goto(index)


async def test_single_answer_key_submits_and_reveals():
    app, session = _app()
    async with app.run_test() as pilot:
        screen = app.screen
        assert isinstance(screen, QuizScreen)
        question = session.current
        correct = next(iter(question.correct_keys))
        await pilot.press(correct.lower())
        await pilot.pause()
        assert screen.revealed is True
        assert session.answers[question.id] == frozenset({correct})


async def test_multi_answer_waits_for_the_required_number_of_picks():
    session = build_session(SessionConfig(mode="practice", seed=3, count=40))
    _goto_kind(session, multi=True)
    app = CertDojoApp(session, QuizContext(repo=None))
    async with app.run_test() as pilot:
        screen = app.screen
        keys = sorted(session.current.correct_keys)
        await pilot.press(keys[0].lower())
        await pilot.pause()
        assert screen.revealed is False, "one pick must not submit a multi-answer question"
        for key in keys[1:]:
            await pilot.press(key.lower())
        await pilot.pause()
        assert screen.revealed is True


async def test_navigation_and_flagging():
    app, session = _app()
    async with app.run_test() as pilot:
        await pilot.press("f")
        await pilot.pause()
        assert session.current.id in session.flags
        start = session.index
        await pilot.press("n")
        await pilot.pause()
        assert session.index == start + 1
        await pilot.press("p")
        await pilot.pause()
        assert session.index == start


async def test_finishing_shows_the_results_screen():
    app, session = _app()
    async with app.run_test() as pilot:
        await pilot.press("x")
        await pilot.pause()
        assert isinstance(app.screen, ResultsScreen)
        assert session.finished


async def test_exam_mode_hides_feedback():
    session = build_session(SessionConfig(mode="exam", seed=5, count=8, immediate_feedback=False))
    _goto_kind(session, multi=False)
    start = session.index
    app = CertDojoApp(session, QuizContext(repo=None))
    async with app.run_test() as pilot:
        screen = app.screen
        await pilot.press("a")
        await pilot.pause()
        assert screen.revealed is False
        assert session.index == start + 1, "exam mode advances instead of revealing"


async def test_tutor_key_reports_when_the_tutor_is_off():
    app, _ = _app()
    async with app.run_test() as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        # No tutor configured: the screen must not crash and must stay on the question.
        assert isinstance(app.screen, QuizScreen)
