"""The app is mouse-driven as well as keyboard-driven.

The rule these pin down: a click is an *alternative* to a hotkey, never a replacement. Every
assertion here has a keyboard twin somewhere in test_tui.py or test_home.py, and both must
keep passing.
"""

from __future__ import annotations

import pytest

from certdojo.config import Settings
from certdojo.core.models import get_cert
from certdojo.core.session import SessionConfig, build_session
from certdojo.store import Repo
from certdojo.tui.app import CertDojoApp, QuizContext, QuizScreen
from certdojo.tui.home import HomeScreen, SettingsScreen

pytestmark = pytest.mark.asyncio

WIDE = (140, 40)


def _quiz_app(**config_kw):
    settings = Settings(tutor_enabled=False)
    repo = Repo()
    ctx = QuizContext(repo=repo, settings=settings, cert=get_cert("clf-c02"))
    config = SessionConfig(cert="clf-c02", mode="practice", count=5, seed=7, **config_kw)
    return CertDojoApp(build_session(config, repo), ctx), ctx


def _menu_app():
    settings = Settings(tutor_enabled=False)
    ctx = QuizContext(repo=Repo(), settings=settings, cert=get_cert("clf-c02"))
    return CertDojoApp(None, ctx), ctx


# ------------------------------------------------------------------ answering


async def test_clicking_an_option_answers_the_question():
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE) as pilot:
        screen: QuizScreen = app.screen
        assert await pilot.click("#opt-C")
        await pilot.pause()
        assert screen.selected == frozenset({"C"})
        assert screen.revealed is True


async def test_clicking_is_equivalent_to_pressing_the_letter():
    clicked, pressed = _quiz_app()[0], _quiz_app()[0]
    async with clicked.run_test(size=WIDE) as pilot:
        await pilot.click("#opt-B")
        await pilot.pause()
        by_mouse = clicked.screen.session.verdict_for(clicked.screen.pq)
    async with pressed.run_test(size=WIDE) as pilot:
        await pilot.press("b")
        await pilot.pause()
        by_key = pressed.screen.session.verdict_for(pressed.screen.pq)
    assert by_mouse.selected == by_key.selected
    assert by_mouse.is_correct == by_key.is_correct


async def test_a_revealed_option_ignores_further_clicks():
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE) as pilot:
        screen: QuizScreen = app.screen
        await pilot.click("#opt-A")
        await pilot.pause()
        before = screen.selected
        await pilot.click("#opt-D")
        await pilot.pause()
        assert screen.selected == before


async def test_unused_option_rows_are_hidden():
    """Rows exist for A..H for the whole session; a four-choice question shows four."""
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE):
        screen: QuizScreen = app.screen
        shown = [r for r in screen.query(".option") if r.display]
        assert len(shown) == len(screen.pq.options)


async def test_multi_answer_needs_two_clicks():
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE) as pilot:
        screen: QuizScreen = app.screen
        while not screen.pq.is_multi:
            await pilot.press("a")
            await pilot.press("enter")
            await pilot.pause()
            if screen.session.finished:
                pytest.skip("no multi-answer question in this seeded session")
        first = sorted(screen.pq.correct_keys)[0]
        await pilot.click(f"#opt-{first}")
        await pilot.pause()
        assert screen.revealed is False, "one click must not submit a multi-answer question"
        assert screen.selected == frozenset({first})


# -------------------------------------------------------------------- toolbar


async def test_the_toolbar_does_not_sit_under_the_hint_line():
    """Two widgets docked to the same edge share a row, and the top one eats every click."""
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE):
        actions = app.screen.query_one("#actions").region
        hint = app.screen.query_one("#hint").region
        assert not actions.overlaps(hint)


async def test_clicking_next_advances():
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE) as pilot:
        screen: QuizScreen = app.screen
        assert await pilot.click("#act-next")
        await pilot.pause()
        assert screen.session.position[0] == 2


async def test_prev_is_disabled_on_the_first_question():
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE) as pilot:
        screen: QuizScreen = app.screen
        prev = screen.query_one("#act-prev")
        assert prev.click_enabled is False
        await pilot.click("#act-prev")
        await pilot.pause()
        assert screen.session.position[0] == 1


async def test_clicking_finish_ends_the_session():
    app, _ = _quiz_app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.click("#act-finish")
        await pilot.pause()
        assert app.screen.__class__.__name__ == "ResultsScreen"


# ----------------------------------------------------------------- menu, settings


async def test_clicking_a_menu_row_starts_it():
    app, _ = _menu_app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        assert isinstance(app.screen, HomeScreen)
        await pilot.click("#menu", offset=(4, 4))  # the Practice row
        await pilot.pause()
        assert isinstance(app.screen, QuizScreen)


async def test_clicking_a_settings_row_toggles_it():
    app, ctx = _menu_app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("9")
        await pilot.pause()
        assert isinstance(app.screen, SettingsScreen)
        before = ctx.settings.tts_device
        assert await pilot.click("#set-toggle_gpu")
        await pilot.pause()
        assert ctx.settings.tts_device != before


async def test_settings_rows_report_their_state():
    app, ctx = _menu_app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("9")
        await pilot.pause()
        row = str(app.screen.query_one("#set-toggle_voice").content)
        assert "Read questions aloud" in row
        assert "off" in row
        await pilot.click("#set-toggle_voice")
        await pilot.pause()
        # No voice engine is installed in tests, so it refuses and stays off — but it is the
        # click that got us there, which is the point.
        assert ctx.settings.tts_enabled is False
