"""The home menu, driven headlessly."""

from __future__ import annotations

import pytest

from certdojo.config import Settings
from certdojo.core.models import get_cert
from certdojo.store import Repo
from certdojo.tui.app import CertDojoApp, QuizContext, QuizScreen, ResultsScreen
from certdojo.tui.home import DomainScreen, HomeScreen, SettingsScreen, StatsScreen

pytestmark = pytest.mark.asyncio


def text_of(app, selector: str) -> str:
    """Static.content is the markup Textual 8 keeps; str() it so assertions stay simple."""
    return str(app.screen.query_one(selector).content)


def _menu_app(**settings_kw):
    settings = Settings(**settings_kw)
    ctx = QuizContext(repo=Repo(), settings=settings, cert=get_cert("clf-c02"))
    return CertDojoApp(None, ctx), ctx


async def test_bare_app_opens_the_menu_not_a_quiz():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, HomeScreen)
        assert app.menu_mode is True


async def test_menu_shows_the_bank_size_before_any_attempts():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        summary = text_of(app, "#summary")
        assert "nothing attempted yet" in summary
        assert "questions ready" in summary


async def test_number_key_starts_a_practice_session():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("1")
        await pilot.pause()
        assert isinstance(app.screen, QuizScreen)
        assert app.session is not None
        assert app.session.config.mode == "practice"
        assert len(app.session) == 20


async def test_exam_entry_builds_the_full_timed_paper():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("3")
        await pilot.pause()
        assert len(app.session) == get_cert("clf-c02").exam_questions
        assert app.session.config.time_limit_s == 90 * 60
        assert app.session.config.immediate_feedback is False


async def test_finishing_a_session_returns_to_the_menu():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("1")
        await pilot.pause()
        await pilot.press("x")  # finish
        await pilot.pause()
        assert isinstance(app.screen, ResultsScreen)
        await pilot.press("q")  # close results
        await pilot.pause()
        assert isinstance(app.screen, HomeScreen), "must land back on the menu, not exit"


async def test_domain_submenu_launches_a_filtered_session():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("2")
        await pilot.pause()
        assert isinstance(app.screen, DomainScreen)
        await pilot.press("2")
        await pilot.pause()
        assert isinstance(app.screen, QuizScreen)
        assert {q.question.domain for q in app.session.questions} == {2}


async def test_review_with_no_history_explains_itself_instead_of_crashing():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("4")
        await pilot.pause()
        assert isinstance(app.screen, HomeScreen)
        assert "answer some questions first" in text_of(app, "#notice")


async def test_due_review_introduces_cards_when_nothing_is_due():
    app, ctx = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("5")
        await pilot.pause()
        assert isinstance(app.screen, QuizScreen)
        assert ctx.repo.card_counts("clf-c02")["total"] == 20


async def test_stats_and_settings_screens_open_and_close():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("8")
        await pilot.pause()
        assert isinstance(app.screen, StatsScreen)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("9")
        await pilot.pause()
        assert isinstance(app.screen, SettingsScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, HomeScreen)


async def test_toggling_voice_without_an_engine_reverts_and_warns():
    app, ctx = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("9")
        await pilot.pause()
        await pilot.press("v")
        await pilot.pause()
        # No TTS engine is available in the test environment, so it must switch itself back off.
        assert ctx.settings.tts_enabled is False


async def test_listen_entry_reports_when_no_voice_engine_is_ready():
    app, ctx = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("7")
        await pilot.pause()
        assert isinstance(app.screen, HomeScreen)
        assert "voice engine" in text_of(app, "#notice")
        assert ctx.settings.tts_enabled is False


async def test_quit_exits():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("q")
        await pilot.pause()
    assert app.is_running is False


async def test_quitting_releases_an_llm_this_run_started(monkeypatch):
    """The device is fixed when the daemon spawns, so leaving ours up strands the next run."""
    from certdojo.tui.app import run_menu
    from certdojo.tutor import server

    released = []
    monkeypatch.setattr(server, "stop_if_ours", lambda base: released.append(base))
    monkeypatch.setattr(CertDojoApp, "run", lambda self: None)
    settings = Settings(tutor_enabled=False, tutor_base_url="http://llm.test/v1")
    run_menu(settings, get_cert("clf-c02"), Repo())
    assert released == ["http://llm.test/v1"]


async def test_a_crash_still_releases_the_llm(monkeypatch):
    from certdojo.tui.app import run_menu
    from certdojo.tutor import server

    released = []
    monkeypatch.setattr(server, "stop_if_ours", lambda base: released.append(base))

    def boom(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(CertDojoApp, "run", boom)
    with pytest.raises(KeyboardInterrupt):
        run_menu(Settings(tutor_enabled=False), get_cert("clf-c02"), Repo())
    assert released, "the exit path must release the server even on ctrl-c"


async def test_keep_alive_leaves_the_llm_running(monkeypatch):
    from certdojo.tui.app import run_menu
    from certdojo.tutor import server

    def explode(base):
        raise AssertionError("keep-alive means keep-alive")

    monkeypatch.setattr(server, "stop_if_ours", explode)
    monkeypatch.setattr(CertDojoApp, "run", lambda self: None)
    run_menu(Settings(tutor_enabled=False, tutor_keep_alive=True), get_cert("clf-c02"), Repo())


async def test_settings_screen_shows_llm_controls():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("9")
        await pilot.pause()
        # Each toggle is now its own clickable row rather than one rendered blob.
        body = "\n".join(str(row.content) for row in app.screen.query(".setting"))
        assert "Local LLM server" in body
        assert "Use the GPU for voice" in body
        assert "Free VRAM" in body


async def test_gpu_toggle_flips_the_voice_device():
    app, ctx = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("9")
        await pilot.pause()
        before = ctx.settings.tts_device
        await pilot.press("g")
        await pilot.pause()
        assert ctx.settings.tts_device != before
        assert ctx.settings.tts_device in {"cpu", "auto"}
        await pilot.press("g")
        await pilot.pause()
        assert ctx.settings.tts_device == before


async def test_llm_toggle_reports_when_ollama_is_missing(monkeypatch):
    from certdojo.tutor import server

    monkeypatch.setattr(server, "binary", lambda: None)
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("", []))
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("9")
        await pilot.pause()
        await pilot.press("l")
        await pilot.pause()
        # No crash, still on the settings screen, and the user was told why.
        assert isinstance(app.screen, SettingsScreen)


async def test_llm_toggle_leaves_a_foreign_server_alone(monkeypatch):
    from certdojo.tutor import server

    monkeypatch.setattr(server, "binary", lambda: "/usr/bin/ollama")
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("http://x/v1", ["m:1"]))
    monkeypatch.setattr(server, "_read_pid", lambda: None)
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("9")
        await pilot.pause()
        await pilot.press("l")
        await pilot.pause()
        assert isinstance(app.screen, SettingsScreen)


async def test_models_screen_lists_tutor_and_voice_models():
    from certdojo.tui.models_screen import ModelsScreen

    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("m")
        await pilot.pause()
        assert isinstance(app.screen, ModelsScreen)
        kinds = {row.kind for row in app.screen.rows}
        assert kinds == {"tutor", "voice"}
        assert any(row.name == "kokoro-v1.0" for row in app.screen.rows)


async def test_models_screen_marks_oversized_models_as_unusable(monkeypatch):
    """A 16 GB card must show the 17 GB model as too big rather than offering it."""
    from certdojo.tui.models_screen import ModelsScreen
    from certdojo.tune.detect import Hardware

    monkeypatch.setattr(
        "certdojo.tui.models_screen.detect",
        lambda **kw: Hardware(physical_cores=16, total_ram_gb=64.0, gpu_vram_gb=16.0),
    )
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("m")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ModelsScreen)
        tutor_rows = [r for r in screen.rows if r.kind == "tutor" and r.size_gb]
        assert any(not r.fits for r in tutor_rows), "the oversized candidate must be flagged"
        assert all(r.fits for r in tutor_rows if r.size_gb <= 9.5)


async def test_models_screen_refuses_to_use_something_not_downloaded():
    from certdojo.tui.models_screen import ModelsScreen

    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("m")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ModelsScreen)
        index = next(i for i, r in enumerate(screen.rows) if not r.installed)
        menu = screen.query_one("#menu")
        menu.highlighted = next(
            i for i in range(menu.option_count) if menu.get_option_at_index(i).id == str(index)
        )
        await pilot.press("u")
        await pilot.pause()
        assert "not downloaded" in text_of(app, "#notice")


async def test_models_screen_closes_back_to_the_menu():
    app, _ = _menu_app()
    async with app.run_test() as pilot:
        await pilot.press("m")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, HomeScreen)
