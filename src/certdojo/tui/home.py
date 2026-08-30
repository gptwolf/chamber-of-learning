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
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from certdojo.cli import stats_view
from certdojo.core.bank import BankError, load_pool
from certdojo.core.session import SessionConfig, build_session
from certdojo.store import Repo
from certdojo.tui.widgets import ActionButton, SettingRow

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
    MenuItem("l", "Learn", "read it, be taught it, then be tested", "learn"),
    MenuItem("n", "My plan", "what to study next, ordered by weakness", "plan"),
    MenuItem("s", "Ask the tutor", "ask anything about the exam", "ask"),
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
        yield Static(
            "[dim]↑↓ or a key to choose · enter to start · click anything · q to quit[/dim]",
            id="hint",
        )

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
            lines.append(self._plan_line())
        else:
            lines.append(f"{pool_size} questions ready")

        self.query_one("#summary", Static).update("\n".join(lines))
        voice = "on" if getattr(settings, "tts_enabled", False) else "off"
        tutor = "on" if getattr(settings, "tutor_enabled", False) else "off"
        tier = getattr(settings, "tier", "auto")
        self.query_one("#status", Static).update(
            f"certdojo  ·  tier {tier}  ·  voice {voice}  ·  tutor {tutor}"
        )

    def _plan_line(self) -> str:
        """Surface the next topic on the menu, so 'what now?' has an answer before you ask."""
        from certdojo.learn import plan as planning

        plan = planning.load(self.ctx.cert.code, self.ctx.repo)
        if plan is None or not plan.items:
            return "[dim]press [bold]l[/bold] to start learning — every topic, taught from the notes[/dim]"
        nxt = plan.next_up
        if nxt is None:
            return f"[green]plan complete — all {len(plan.items)} topics studied[/green]"
        return (
            f"[dim]plan: {len(plan.done)}/{len(plan.items)} studied · next up[/dim] "
            f"[bold]{nxt.title}[/bold] [dim](n)[/dim]"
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

    def _do_learn(self, item: MenuItem) -> None:
        from certdojo.tui.learn_screen import LearnScreen

        self.app.push_screen(LearnScreen(self.ctx))

    def _do_plan(self, item: MenuItem) -> None:
        from certdojo.tui.plan_screen import PlanScreen

        self.app.push_screen(PlanScreen(self.ctx))

    def _do_ask(self, item: MenuItem) -> None:
        from certdojo.tui.ask_screen import AskScreen

        self.app.push_screen(AskScreen(self.ctx))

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
        Binding("n", "plan", "my plan", show=False),
    ]

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx

    def compose(self) -> ComposeResult:
        yield Static("Progress", id="status")
        with VerticalScroll(id="results"):
            yield Static(self._report())
        with Horizontal(id="actions"):
            yield ActionButton("n", "My plan", "plan", id="act-plan")
            yield ActionButton("esc", "Back", "back", id="act-back")
        yield Static("[dim]n for your plan · escape to go back[/dim]", id="hint")

    def _report(self) -> Any:
        if self.ctx.repo is None:
            return "No progress database."
        return stats_view.full_report(self.ctx.cert.code, self.ctx.repo)

    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_plan(self) -> None:
        from certdojo.tui.plan_screen import PlanScreen

        self.app.push_screen(PlanScreen(self.ctx))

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

    #: (key, label, action) — the same verbs as BINDINGS, one row each, clickable.
    ROWS = (
        ("v", "Read questions aloud", "toggle_voice"),
        ("g", "Use the GPU for voice", "toggle_gpu"),
        ("e", "Read explanations aloud", "toggle_explanations"),
        ("t", "Tutor enabled", "toggle_tutor"),
        ("l", "Local LLM server", "toggle_server"),
        ("u", "Free VRAM (unload model)", "unload_model"),
        ("m", "Models", "open_models"),
        ("s", "Save to .env", "save"),
    )

    def compose(self) -> ComposeResult:
        yield Static("Settings", id="status")
        with VerticalScroll(id="body"):
            yield Static("", id="settings-head")
            with Vertical(id="settings"):
                for key, label, action in self.ROWS:
                    yield SettingRow(key, label, action, id=f"set-{action}")
            yield Static("", id="settings-foot")
        yield Static(
            "[dim]v voice · g gpu/cpu · e explanations · t tutor · l start/stop llm · "
            "u free vram · m models · s save · escape back · or click[/dim]",
            id="hint",
        )

    def on_mount(self) -> None:
        self.refresh_settings()

    def on_setting_row_pressed(self, event: SettingRow.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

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
        loaded = state.loaded_model or "nothing loaded"
        detail: dict[str, tuple[bool | None, str]] = {
            "toggle_voice": (settings.tts_enabled, f"engine {settings.tts_engine}"),
            "toggle_gpu": (gpu, f"device {settings.tts_device}"),
            "toggle_explanations": (
                settings.tts_read_explanations,
                "only applies when voice is on",
            ),
            "toggle_tutor": (settings.tutor_enabled, settings.tutor_base_url),
            "toggle_server": (state.running, state.describe()),
            "unload_model": (None, loaded),
            "open_models": (None, "tutor models and voices"),
            "save": (None, "writes the toggles above"),
        }
        for _key, _label, action in self.ROWS:
            on, note = detail[action]
            self.query_one(f"#set-{action}", SettingRow).render_state(on, note)

        self.query_one("#settings-head", Static).update("[bold]Voice, tutor and the LLM[/bold]")
        self.query_one("#settings-foot", Static).update(
            f"\n[dim]tier[/dim]   {settings.tier} · mode {settings.mode}\n"
            f"[dim]model[/dim]  {settings.tutor_model}\n\n"
            "[dim]certdojo only stops a server it started itself; anything else is left "
            "alone. Hardware tiering lives in `certdojo tune`.[/dim]"
        )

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
        cpu_only = server.preferred_cpu_only(settings)
        try:
            state = server.start(settings.tutor_base_url, cpu_only=cpu_only, num_ctx=settings.tutor_num_ctx)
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
