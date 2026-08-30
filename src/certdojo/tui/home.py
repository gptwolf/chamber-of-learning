"""Home screen — what you get when you run ``certdojo`` with no arguments.

Nothing here decides anything the CLI cannot: every menu entry builds the same
:class:`~certdojo.core.session.SessionConfig` the equivalent command would, so the two
surfaces stay honest with each other.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from certdojo.cli import stats_view
from certdojo.core.bank import BankError, load_pool
from certdojo.core.session import SessionConfig, build_session
from certdojo.store import Repo

if TYPE_CHECKING:
    from certdojo.tui.app import CertDojoApp

BANNER = "┌─┐┌─┐┬─┐┌┬┐┌┬┐┌─┐  ┬┌─┐\n│  ├┤ ├┬┘ │  │││ │  ││ │\n└─┘└─┘┴└─ ┴ ─┴┘└─┘└┘ └─┘"


class MenuItem:
    """One row in the menu: a label, a hint, and how to act on it."""

    def __init__(self, key: str, label: str, hint: str, action: str, **kwargs: Any) -> None:
        self.key = key
        self.label = label
        self.hint = hint
        self.action = action
        self.kwargs = kwargs


MENU: list[MenuItem] = [
    MenuItem("1", "Practice", "20 mixed questions, instant feedback", "quiz", mode="practice"),
    MenuItem("2", "Practice by domain", "focus on one exam domain", "domains"),
    MenuItem("3", "Mock exam", "65 questions, 90 minutes, scored /1000", "quiz", mode="exam"),
    MenuItem("4", "Review missed", "re-drill what you got wrong", "quiz", mode="review", missed_only=True),
    MenuItem("5", "Review due", "spaced repetition (FSRS)", "due"),
    MenuItem("6", "Drill", "30 rapid-fire, explanations at the end", "quiz", mode="drill"),
    MenuItem("7", "Listen", "hands-free — questions read aloud", "quiz", mode="listen", voice=True),
    MenuItem("8", "Progress & stats", "accuracy per domain, readiness", "stats"),
    MenuItem("9", "Settings", "voice, tutor, session length", "settings"),
    MenuItem("m", "Models", "browse, download and switch models", "models"),
    MenuItem("q", "Quit", "", "quit"),
]


class HomeScreen(Screen):
    BINDINGS = [
        Binding("escape", "quit_app", "quit", show=False),
        Binding("ctrl+c", "quit_app", "quit", show=False),
        *[Binding(item.key, f"choose('{item.key}')", "", show=False) for item in MENU],
    ]

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx

    def compose(self) -> ComposeResult:
        yield Static("", id="status")
        with VerticalScroll(id="body"):
            yield Static(BANNER, id="banner")
            yield Static("", id="summary")
            yield OptionList(*self._options(), id="menu")
            yield Static("", id="notice")
        yield Static("[dim]↑↓ or a number to choose · enter to start · q to quit[/dim]", id="hint")

    def _options(self) -> list[Option]:
        return [
            Option(
                f"[bold]{item.key}[/bold]  {item.label}" + (f"  [dim]{item.hint}[/dim]" if item.hint else ""),
                id=item.key,
            )
            for item in MENU
        ]

    def on_mount(self) -> None:
        self.query_one("#menu", OptionList).focus()
        self.refresh_summary()

    def on_screen_resume(self) -> None:
        """Coming back from a session: the numbers have changed."""
        self.refresh_summary()
        self.query_one("#menu", OptionList).focus()

    # ------------------------------------------------------------------ summary
    def refresh_summary(self) -> None:
        settings = self.ctx.settings
        cert = self.ctx.cert
        repo: Repo | None = self.ctx.repo

        try:
            pool_size = len(load_pool(cert.code))
        except BankError:
            pool_size = 0

        lines = [f"[bold]{cert.name}[/bold]  ({cert.code.upper()})", ""]
        if repo is not None:
            progress = stats_view.gather(cert.code, repo)
            if progress.attempts:
                lines.append(
                    f"{progress.attempts} attempts · {progress.seen}/{pool_size} questions seen · "
                    f"readiness {progress.readiness:.0%} "
                    f"(~{progress.projected} scaled, pass {cert.pass_scaled})"
                )
                lines.append(stats_view.bar(progress.readiness, 34))
                if progress.due:
                    lines.append(f"[yellow]{progress.due} question(s) due for review[/yellow]")
            else:
                lines.append(f"{pool_size} questions ready · nothing attempted yet")
        else:
            lines.append(f"{pool_size} questions ready")

        self.query_one("#summary", Static).update("\n".join(lines))
        voice = "on" if getattr(settings, "tts_enabled", False) else "off"
        tutor = "on" if getattr(settings, "tutor_enabled", False) else "off"
        tier = getattr(settings, "tier", "auto")
        self.query_one("#status", Static).update(
            f"certdojo  ·  tier {tier}  ·  voice {voice}  ·  tutor {tutor}"
        )

    def notify_line(self, text: str) -> None:
        self.query_one("#notice", Static).update(text)

    # ------------------------------------------------------------------ actions
    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            self.action_choose(event.option.id)

    def action_choose(self, key: str) -> None:
        item = next((i for i in MENU if i.key == key), None)
        if item is None:
            return
        handler = getattr(self, f"_do_{item.action}")
        handler(item)

    def action_quit_app(self) -> None:
        self.app.exit()

    def _do_quit(self, item: MenuItem) -> None:
        self.app.exit()

    def _do_quiz(self, item: MenuItem) -> None:
        kwargs = dict(item.kwargs)
        if kwargs.pop("voice", False) and not self.ctx.settings.tts_enabled:
            self.ctx.settings.tts_enabled = True
            self.ctx.invalidate()
            if self.ctx.narrator is None:
                self.ctx.settings.tts_enabled = False
                self.notify_line(
                    "[yellow]No voice engine is ready. Run `certdojo models pull kokoro-v1.0`, "
                    "or pick Settings to see why.[/yellow]"
                )
                self.refresh_summary()
                return
            self.refresh_summary()
        self.launch(**kwargs)

    def _do_domains(self, item: MenuItem) -> None:
        self.app.push_screen(DomainScreen(self.ctx))

    def _do_due(self, item: MenuItem) -> None:
        from certdojo.review.scheduler import Scheduler

        repo = self.ctx.repo
        if repo is None:
            return
        scheduler = Scheduler(repo, self.ctx.cert.code)
        pool = load_pool(self.ctx.cert.code)
        due = scheduler.due(limit=20, pool_ids=set(pool.by_id))
        if not due:
            due = scheduler.introduce(pool, limit=20)
            self.notify_line(f"[dim]nothing was due — introducing {len(due)} new questions[/dim]")
        self.launch(mode="review", question_ids=due, count=len(due))

    def _do_stats(self, item: MenuItem) -> None:
        self.app.push_screen(StatsScreen(self.ctx))

    def _do_settings(self, item: MenuItem) -> None:
        self.app.push_screen(SettingsScreen(self.ctx))

    def _do_models(self, item: MenuItem) -> None:
        from certdojo.tui.models_screen import ModelsScreen

        self.app.push_screen(ModelsScreen(self.ctx))

    # ------------------------------------------------------------------- launch
    def launch(self, **overrides: Any) -> None:
        settings = self.ctx.settings
        mode = overrides.pop("mode", "practice")
        config = SessionConfig(
            cert=self.ctx.cert.code,
            mode=mode,
            count=overrides.pop("count", None) or _default_count(mode, settings),
            immediate_feedback=mode not in {"exam", "drill"},
            time_limit_s=self.ctx.cert.exam_minutes * 60 if mode == "exam" else None,
            **overrides,
        )
        try:
            session = build_session(config, self.ctx.repo)
        except (BankError, ValueError) as exc:
            self.notify_line(f"[yellow]{exc}[/yellow]")
            return
        self.notify_line("")
        cast("CertDojoApp", self.app).start_quiz(session)


def _default_count(mode: str, settings: Any) -> int | None:
    if mode == "exam":
        return None  # the full paper
    if mode == "drill":
        return 30
    if mode == "listen":
        return 10
    return getattr(settings, "session_count", 20)


class DomainScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "back"),
        *[Binding(str(n), f"pick({n})", "", show=False) for n in range(1, 5)],
    ]

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx

    def compose(self) -> ComposeResult:
        yield Static("Practice by domain", id="status")
        with VerticalScroll(id="body"):
            yield OptionList(*self._options(), id="menu")
        yield Static("[dim]enter to start · escape to go back[/dim]", id="hint")

    def _options(self) -> list[Option]:
        repo: Repo | None = self.ctx.repo
        stats = repo.domain_stats(self.ctx.cert.code) if repo else {}
        rows = []
        for domain in self.ctx.cert.domains:
            correct, asked = stats.get(domain.number, (0, 0))
            seen = f"[dim]{correct}/{asked} correct[/dim]" if asked else "[dim]not practised[/dim]"
            rows.append(
                Option(
                    f"[bold]{domain.number}[/bold]  {domain.name}"
                    f"  [dim]{domain.weight:.0%} of the exam[/dim]  {seen}",
                    id=str(domain.number),
                )
            )
        return rows

    def on_mount(self) -> None:
        self.query_one("#menu", OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            self.action_pick(int(event.option.id))

    def action_pick(self, number: int) -> None:
        home = self._home()
        self.app.pop_screen()
        if home is not None:
            home.launch(domains=[number])

    def action_back(self) -> None:
        self.app.pop_screen()

    def _home(self) -> HomeScreen | None:
        for screen in self.app.screen_stack:
            if isinstance(screen, HomeScreen):
                return screen
        return None


class StatsScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("q", "back", "back", show=False),
        Binding("enter", "back", "back", show=False),
    ]

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx

    def compose(self) -> ComposeResult:
        yield Static("Progress", id="status")
        with VerticalScroll(id="results"):
            yield Static(self._report())
        yield Static("[dim]escape to go back[/dim]", id="hint")

    def _report(self) -> Any:
        if self.ctx.repo is None:
            return "No progress database."
        return stats_view.full_report(self.ctx.cert.code, self.ctx.repo)

    def action_back(self) -> None:
        self.app.pop_screen()


class SettingsScreen(Screen):
    """Toggles that take effect from the next session, plus control of the local LLM."""

    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("v", "toggle_voice", "voice"),
        Binding("g", "toggle_gpu", "gpu/cpu"),
        Binding("e", "toggle_explanations", "read explanations"),
        Binding("t", "toggle_tutor", "tutor"),
        Binding("l", "toggle_server", "start/stop llm"),
        Binding("u", "unload_model", "free vram"),
        Binding("m", "open_models", "models"),
        Binding("s", "save", "save to .env"),
    ]

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx
        self._server: Any = None

    def action_open_models(self) -> None:
        from certdojo.tui.models_screen import ModelsScreen

        self.app.push_screen(ModelsScreen(self.ctx))

    def compose(self) -> ComposeResult:
        yield Static("Settings", id="status")
        with VerticalScroll(id="body"):
            yield Static("", id="settings")
        yield Static(
            "[dim]v voice · g gpu/cpu · e explanations · t tutor · l start/stop llm · "
            "u free vram · m models · s save · escape back[/dim]",
            id="hint",
        )

    def on_mount(self) -> None:
        self.refresh_settings()

    # ------------------------------------------------------------------- state
    def server_status(self, refresh: bool = False) -> Any:
        """Cached so redrawing the screen does not re-probe the network every keystroke."""
        if self._server is None or refresh:
            from certdojo.tutor import server

            self._server = server.status(self.ctx.settings.tutor_base_url)
        return self._server

    def refresh_settings(self, refresh_server: bool = False) -> None:
        settings = self.ctx.settings
        state = self.server_status(refresh_server)
        gpu = settings.tts_device in {"auto", "cuda"}
        rows = [
            "[bold]Voice[/bold]",
            _row("v", "Read questions aloud", settings.tts_enabled, f"engine {settings.tts_engine}"),
            _row("g", "Use the GPU for voice", gpu, f"device {settings.tts_device}"),
            _row(
                "e",
                "Read explanations aloud",
                settings.tts_read_explanations,
                "only applies when voice is on",
            ),
            "",
            "[bold]Tutor[/bold]",
            _row("t", "Tutor enabled", settings.tutor_enabled, settings.tutor_base_url),
            _row("l", "Local LLM server", state.running, state.describe()),
            f"  [bold]u[/bold]  {'Free VRAM (unload model)':26} "
            + (f"[dim]{state.loaded_model}[/dim]" if state.loaded_model else "[dim]nothing loaded[/dim]"),
            "",
            f"[dim]tier[/dim]   {settings.tier} · mode {settings.mode}",
            f"[dim]model[/dim]  {settings.tutor_model}",
            "",
            "[dim]certdojo only stops a server it started itself; anything else is left "
            "alone. Hardware tiering lives in `certdojo tune`.[/dim]",
        ]
        self.query_one("#settings", Static).update("\n".join(rows))

    # ----------------------------------------------------------------- actions
    def action_toggle_voice(self) -> None:
        settings = self.ctx.settings
        settings.tts_enabled = not settings.tts_enabled
        self.ctx.invalidate()
        if settings.tts_enabled and self.ctx.narrator is None:
            settings.tts_enabled = False
            self.notify(
                "no voice engine ready — try `certdojo models pull kokoro-v1.0`",
                severity="warning",
            )
        self.refresh_settings()

    def action_toggle_gpu(self) -> None:
        settings = self.ctx.settings
        settings.tts_device = "cpu" if settings.tts_device in {"auto", "cuda"} else "auto"
        self.ctx.invalidate()
        self.notify(f"voice will use {settings.tts_device}")
        self.refresh_settings()

    def action_toggle_explanations(self) -> None:
        self.ctx.settings.tts_read_explanations = not self.ctx.settings.tts_read_explanations
        self.refresh_settings()

    def action_toggle_tutor(self) -> None:
        settings = self.ctx.settings
        settings.tutor_enabled = not settings.tutor_enabled
        self.ctx.invalidate()
        if settings.tutor_enabled and self.ctx.tutor is None:
            settings.tutor_enabled = False
            self.notify(f"no model available at {settings.tutor_base_url}", severity="warning")
        self.refresh_settings()

    def action_toggle_server(self) -> None:
        from certdojo.tutor import server

        state = self.server_status(refresh=True)
        if state.running:
            message = server.stop(self.ctx.settings.tutor_base_url)
            self.notify(message, severity="warning" if "left alone" in message else "information")
            self.refresh_settings(refresh_server=True)
            return
        if not state.binary:
            self.notify("ollama is not installed — see https://ollama.com/download", severity="warning")
            return
        self.notify("starting the LLM server…")
        self._start_server()

    @work(thread=True, exclusive=True)
    def _start_server(self) -> None:
        from certdojo.tutor import server

        settings = self.ctx.settings
        cpu_only = settings.mode == "gaming" or settings.tts_device == "cpu"
        try:
            state = server.start(settings.tutor_base_url, cpu_only=cpu_only)
        except server.ServerError as exc:
            self.app.call_from_thread(self.notify, str(exc), severity="error")
            return
        where = "CPU only" if cpu_only else "GPU if available"
        self.app.call_from_thread(self.notify, f"LLM server up ({where})")
        if not state.models:
            self.app.call_from_thread(
                self.notify,
                "no models pulled — run `certdojo tutor suggest` then `ollama pull <model>`",
                severity="warning",
            )
        self.app.call_from_thread(self.refresh_settings, True)

    def action_unload_model(self) -> None:
        from certdojo.tutor import server

        state = self.server_status(refresh=True)
        if not state.loaded_model:
            self.notify("nothing loaded", severity="warning")
            return
        try:
            self.notify(server.unload(state.loaded_model))
        except server.ServerError as exc:
            self.notify(str(exc), severity="error")
        self.refresh_settings(refresh_server=True)

    def action_save(self) -> None:
        from pathlib import Path

        from certdojo.tune.envwriter import read_env, write_env

        settings = self.ctx.settings
        target = Path.cwd() / ".env"
        values = read_env(target)
        values.update(
            {
                "CERTDOJO_TTS_ENABLED": _flag(settings.tts_enabled),
                "CERTDOJO_TTS_DEVICE": settings.tts_device,
                "CERTDOJO_TTS_READ_EXPLANATIONS": _flag(settings.tts_read_explanations),
                "CERTDOJO_TUTOR_ENABLED": _flag(settings.tutor_enabled),
            }
        )
        write_env(target, values)
        self.notify(f"saved to {target}")

    def action_back(self) -> None:
        self.app.pop_screen()


def _flag(value: bool) -> str:
    return "true" if value else "false"


def _row(key: str, label: str, state: bool, detail: str) -> str:
    mark = "[green]on [/green]" if state else "[dim]off[/dim]"
    return f"  [bold]{key}[/bold]  {label:26} {mark}   [dim]{detail}[/dim]"
