"""Full-screen quiz interface.

Same engine as the plain runner — :class:`~certdojo.core.session.QuizSession` — with a
keyboard-driven surface on top. Voice and tutor are optional collaborators passed in; when
they are ``None`` every related key simply reports that the feature is off.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.screen import Screen
from textual.widgets import Static

from certdojo.cli import render
from certdojo.core.sampler import DISPLAY_KEYS, PresentedQuestion
from certdojo.core.scoring import ScoreReport, Verdict
from certdojo.core.session import QuizSession
from certdojo.store import Repo
from certdojo.tui.tutor_pane import TutorPane
from certdojo.tui.widgets import ActionButton, OptionRow
from certdojo.tutor.service import DISCLAIMER

CSS_PATH = Path(__file__).parent / "styles.tcss"

#: Below this many columns the tutor pane stacks under the question instead of beside it.
WIDE_ENOUGH = 100


class QuizScreen(Screen):
    BINDINGS = [
        Binding("enter", "submit", "submit / next", priority=True),
        Binding("space", "submit", "submit", show=False),
        Binding("n", "next", "next"),
        Binding("p", "prev", "prev"),
        Binding("f", "flag", "flag"),
        Binding("r", "replay", "replay audio"),
        Binding("question_mark", "tutor", "tutor"),
        Binding("t", "tutor", "tutor", show=False),
        Binding("x", "finish", "finish"),
        Binding("ctrl+c", "finish", "quit", show=False),
        *[Binding(k.lower(), f"pick('{k}')", "", show=False) for k in DISPLAY_KEYS],
    ]

    #: Verbs on the toolbar, mirroring the bindings above. (key, label, action)
    ACTIONS = (
        ("?", "Tutor", "tutor"),
        ("f", "Flag", "flag"),
        ("p", "Prev", "prev"),
        ("n", "Next", "next"),
        ("x", "Finish", "finish"),
    )

    selected: reactive[frozenset[str]] = reactive(frozenset())
    revealed: reactive[bool] = reactive(False)

    def __init__(self, session: QuizSession, ctx: QuizContext) -> None:
        super().__init__()
        self.session = session
        self.ctx = ctx
        self._verdict: Verdict | None = None
        self._rows: list[OptionRow] = []

    # ---------------------------------------------------------------- compose
    def compose(self) -> ComposeResult:
        yield Static("", id="status")
        with Horizontal(id="main"):
            with VerticalScroll(id="body"):
                yield Static("", id="stem")
                with Vertical(id="options"):
                    # Presented keys are always A..H in order, so the rows exist for the whole
                    # session and each question just hides the ones it does not use. Remounting
                    # per question would race its own removal.
                    for key in DISPLAY_KEYS:
                        yield OptionRow(key, id=f"opt-{key}")
                yield Static("", id="feedback")
            yield TutorPane(factory=self._conversation, id="tutorpane")
        with Horizontal(id="actions"):
            for key, label, action in self.ACTIONS:
                yield ActionButton(key, label, action, id=f"act-{action}")
        yield Static("", id="hint")

    def on_mount(self) -> None:
        self.query_one("#feedback").display = False
        self.query_one("#tutorpane").display = False
        self.set_interval(1.0, self._tick)
        self._apply_width()
        self.load_question()

    def on_resize(self, event: Any) -> None:
        self._apply_width()

    def _apply_width(self) -> None:
        """Side by side when there is room, stacked when there is not."""
        self.query_one("#main").set_class(self.size.width < WIDE_ENOUGH, "-narrow")

    # ------------------------------------------------------------- rendering
    @property
    def pq(self) -> PresentedQuestion:
        return self.session.current

    def load_question(self) -> None:
        self.selected = self.session.answers.get(self.pq.id, frozenset())
        self._verdict = self.session.verdict_for(self.pq)
        self.revealed = bool(self._verdict) and self.session.config.immediate_feedback
        self.query_one("#tutorpane").display = False
        self.query_one(TutorPane).reset()
        self.refresh_question()
        self.ctx.narrate(self.pq, self.session)

    def refresh_question(self) -> None:
        pq = self.pq
        stem = pq.stem
        if pq.is_multi:
            stem += f"\n\n[yellow]Choose {pq.required_choices}.[/yellow]"
        self.query_one("#stem", Static).update(stem)
        self._paint_options()
        self._refresh_status()
        self._refresh_hint()
        self._refresh_actions()
        feedback = self.query_one("#feedback", Static)
        if self.revealed and self._verdict is not None:
            feedback.display = True
            feedback.set_class(not self._verdict.is_correct, "-wrong")
            feedback.update(self._feedback_markup(self._verdict))
        else:
            feedback.display = False

    def _paint_options(self) -> None:
        correct = self.pq.correct_keys
        texts = {opt.key: opt.text for opt in self.pq.options}
        for key in DISPLAY_KEYS:
            row = self.query_one(f"#opt-{key}", OptionRow)
            text = texts.get(key)
            row.display = text is not None
            if text is None:
                continue
            row.render_state(
                text,
                chosen=key in self.selected,
                correct=key in correct,
                revealed=self.revealed,
            )

    def _refresh_actions(self) -> None:
        self.query_one("#act-prev", ActionButton).set_enabled(self.session.index > 0)
        pane = self.query_one(TutorPane)
        if pane.display:
            pane.lock_modes(set() if self.revealed else {"explain"})

    def _feedback_markup(self, verdict: Verdict) -> str:
        head = (
            "[bold green]Correct[/bold green]"
            if verdict.is_correct
            else "[bold yellow]Skipped[/bold yellow]"
            if verdict.skipped
            else "[bold red]Incorrect[/bold red]"
        )
        answer = ", ".join(sorted(verdict.correct))
        parts = [f"{head} — answer: [bold green]{answer}[/bold green]"]
        if self.pq.question.explanation:
            parts.append("")
            parts.append(self.pq.question.explanation)
        return "\n".join(parts)

    def _refresh_status(self) -> None:
        index, total = self.session.position
        cert = self.session.cert
        domain = cert.domain(self.pq.question.domain)
        bits = [
            f"{cert.code.upper()} · {self.session.config.mode}",
            f"{index}/{total}",
            domain.name,
            f"answered {self.session.answered_count}",
        ]
        remaining = self.session.remaining_s
        if remaining is not None:
            bits.append(f"⏱ {int(remaining) // 60:02d}:{int(remaining) % 60:02d}")
        if self.pq.id in self.session.flags:
            bits.append("[yellow]⚑[/yellow]")
        self.query_one("#status", Static).update("  ".join(bits))

    def _refresh_hint(self) -> None:
        if self.revealed:
            text = "enter/n next · p prev · ? tutor · r replay · f flag · x finish"
        elif self.pq.is_multi:
            keys = "/".join(o.key.lower() for o in self.pq.options)
            text = f"press {keys} to toggle · enter to submit · ? hint"
        else:
            keys = "/".join(o.key.lower() for o in self.pq.options)
            text = f"press {keys} to answer · enter to skip · ? hint"
        self.query_one("#hint", Static).update(f"[dim]{text} · or click[/dim]")

    def _tick(self) -> None:
        self._refresh_status()
        if self.session.expired:
            self.action_finish()

    # ---------------------------------------------------------------- actions
    def on_option_row_pressed(self, event: OptionRow.Pressed) -> None:
        """A click on an answer is the same event as pressing its letter."""
        event.stop()
        self.action_pick(event.value)

    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_pick(self, key: str) -> None:
        if self.revealed:
            return
        if key not in {o.key for o in self.pq.options}:
            return
        if self.pq.is_multi:
            self.selected = self.selected - {key} if key in self.selected else self.selected | {key}
            self.refresh_question()
            if len(self.selected) == self.pq.required_choices:
                self._submit()
        else:
            self.selected = frozenset({key})
            self._submit()

    def action_submit(self) -> None:
        if self.revealed:
            self.action_next()
        else:
            self._submit()

    def _submit(self) -> None:
        self.session.goto(self.session.index)  # refresh the per-question clock reference
        verdict = self.session.answer(self.selected)
        self._verdict = verdict
        self.ctx.stop_audio()
        if self.session.config.immediate_feedback:
            self.revealed = True
            self.refresh_question()
            self.ctx.narrate_feedback(self.pq, verdict)
        else:
            self.action_next()

    def action_next(self) -> None:
        if self.session.next():
            self.load_question()
        else:
            self.action_finish()

    def action_prev(self) -> None:
        if self.session.prev():
            self.load_question()

    def action_flag(self) -> None:
        state = self.session.toggle_flag()
        self.notify("flagged" if state else "unflagged", timeout=1.5)
        self._refresh_status()

    def action_replay(self) -> None:
        if not self.ctx.narrator:
            self.notify("voice is off (--voice to enable)", severity="warning", timeout=2)
            return
        self.ctx.narrate(self.pq, self.session, force=True)

    def _conversation(self, mode: str) -> Any:
        """Build a tutor conversation about the question on screen. None when there is none."""
        tutor = self.ctx.tutor
        if tutor is None:
            return None
        return tutor.converse(mode=mode, pq=self.pq, verdict=self._verdict)

    def action_tutor(self) -> None:
        """Toggle the pane; opening it picks the mode that fits where you are."""
        pane = self.query_one(TutorPane)
        if pane.display:
            pane.display = False
            self.query_one("#options").focus()
            return
        pane.display = True
        pane.lock_modes(set() if self.revealed else {"explain"})
        if self.ctx.tutor is None:
            self.notify("tutor is off — Settings (t) to enable it", severity="warning", timeout=3)
        elif pane.conversation is None:
            pane.choose("explain" if self.revealed else "hint")

    def action_finish(self) -> None:
        score = self.session.finish()
        self.ctx.persist(self.session, score)
        self.app.push_screen(ResultsScreen(self.session, score, self.ctx))


class ResultsScreen(Screen):
    BINDINGS = [
        Binding("q", "close", "quit"),
        Binding("escape", "close", "quit", show=False),
        Binding("enter", "close", "quit", show=False),
        Binding("c", "coach", "what to study next", show=False),
        Binding("l", "study", "study the weakest topic", show=False),
    ]

    ACTIONS = (
        ("c", "What to study next", "coach"),
        ("l", "Study the weakest topic", "study"),
        ("q", "Done", "close"),
    )

    def __init__(self, session: QuizSession, score: ScoreReport, ctx: QuizContext | None = None) -> None:
        super().__init__()
        self.session = session
        self.score = score
        self.ctx = ctx
        self._advice = ""

    def compose(self) -> ComposeResult:
        yield Static("", id="status")
        with VerticalScroll(id="results"):
            yield Static(self._summary())
            yield Static("", id="coach")
        with Horizontal(id="actions"):
            for key, label, action in self.ACTIONS:
                yield ActionButton(key, label, action, id=f"act-{action}")
        yield Static("[dim]c what to study next · l study it · q done · or click[/dim]", id="hint")

    def on_mount(self) -> None:
        self.query_one("#coach").display = False

    # ------------------------------------------------------------ next steps
    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_coach(self) -> None:
        """Turn this session into a study plan — the point of scoring it at all."""
        panel = self.query_one("#coach", Static)
        panel.display = True
        if self._advice:
            panel.update(self._advice)
            return
        panel.update("[dim]working out what to study next…[/dim]")
        self._ask_coach()

    @work(thread=True, exclusive=True)
    def _ask_coach(self) -> None:
        from certdojo.learn import plan as planning

        panel = self.query_one("#coach", Static)
        repo = self.ctx.repo if self.ctx else None
        tutor = self.ctx.tutor if self.ctx else None
        cert = self.score.cert.code

        advice = planning.advise(tutor, self.score, self.session)
        promoted: list[str] = []
        if repo is not None:
            from certdojo.core.bank import BankError, load_pool

            try:
                pool = load_pool(cert)
            except BankError:
                pool = None
            if pool is not None:
                plan = planning.build_plan(cert, repo, pool)
                if advice:
                    plan, promoted = planning.refine_plan(plan, advice)
                planning.save(plan, repo)

        lines = ["", "[bold]What to study next[/bold]", ""]
        if advice:
            lines += [advice, "", f"[dim]{DISCLAIMER}[/dim]"]
        else:
            lines.append("[dim]No tutor available — the plan below is from your own stats.[/dim]")
        if promoted:
            lines += ["", "[dim]Moved to the front of your plan: " + ", ".join(promoted) + "[/dim]"]
        lines.append("[dim]Press l to start on it, or n from the menu to see the whole plan.[/dim]")
        self._advice = "\n".join(lines)
        self.app.call_from_thread(panel.update, self._advice)

    def action_study(self) -> None:
        """Jump straight into a lesson on whatever the plan puts first."""
        from certdojo.core.bank import BankError, load_pool
        from certdojo.learn import plan as planning
        from certdojo.tui.learn_screen import LessonScreen

        if self.ctx is None or self.ctx.repo is None:
            self.notify("no progress database — nothing to plan from", severity="warning")
            return
        cert = self.score.cert.code
        try:
            pool = load_pool(cert)
        except BankError as exc:
            self.notify(str(exc), severity="warning")
            return
        plan = planning.current(cert, self.ctx.repo, pool, rebuild=True)
        item = plan.next_up
        if item is None:
            self.notify("your plan is complete — nice", timeout=3)
            return
        from certdojo.learn.topics import topic_by_id

        topic = topic_by_id(cert, item.topic_id)
        if topic is None:
            self.notify(f"topic {item.topic_id} is not in the map", severity="warning")
            return
        self.app.push_screen(LessonScreen(self.ctx, topic))

    def _summary(self) -> str:
        score = self.score
        cert = score.cert
        lines = [
            f"[bold]{cert.name}[/bold] · {self.session.config.mode}",
            "",
            f"Correct: [bold]{score.correct}/{score.total}[/bold] ({score.accuracy:.0%})",
        ]
        if self.session.config.mode == "exam":
            outcome = "[bold green]PASS[/bold green]" if score.passed else "[bold red]FAIL[/bold red]"
            lines.append(f"Scaled score: [bold]{score.scaled}[/bold] (pass {cert.pass_scaled})  {outcome}")
        elapsed = self.session.elapsed_s
        lines.append(f"Time: {int(elapsed) // 60}m {int(elapsed) % 60:02d}s")
        lines.append("")
        for number, (correct, asked) in score.by_domain().items():
            spec = cert.domain(number)
            pct = correct / asked if asked else 0.0
            filled = round(pct * 24)
            colour = "green" if pct >= 0.8 else "yellow" if pct >= 0.6 else "red"
            lines.append(
                f"{number}. {spec.name:34} {correct:>3}/{asked:<3} "
                f"[{colour}]{'█' * filled}{'░' * (24 - filled)}[/{colour}] {pct:>4.0%}"
            )
        misses = [
            (pq, v)
            for pq in self.session.questions
            if (v := self.session.verdict_for(pq)) and not v.is_correct
        ]
        if misses:
            lines.extend(["", f"[bold]Missed {len(misses)}[/bold]", ""])
            for pq, verdict in misses[:25]:
                stem = pq.stem if len(pq.stem) <= 96 else pq.stem[:95] + "…"
                lines.append(
                    f"  [red]✗[/red] {stem}\n     you: {','.join(sorted(verdict.selected)) or '—'}"
                    f"   answer: [green]{','.join(sorted(verdict.correct))}[/green]"
                )
            lines.extend(["", "[dim]certdojo review — drill exactly these[/dim]"])
        return "\n".join(lines)

    def action_close(self) -> None:
        """Back to the menu if we came from one, otherwise quit."""
        if getattr(self.app, "menu_mode", False):
            self.app.pop_screen()  # results
            self.app.pop_screen()  # the finished quiz
        else:
            self.app.exit()


class QuizContext:
    """Holds the optional collaborators so the screens stay ignorant of them.

    Voice and tutor are built lazily and cached: the menu can toggle them between sessions
    without paying for a model load that may never be used.
    """

    def __init__(
        self,
        *,
        repo: Repo | None,
        narrator: Any = None,
        tutor: Any = None,
        settings: Any = None,
        cert: Any = None,
    ) -> None:
        self.repo = repo
        self.settings = settings
        self.cert = cert
        self._narrator = narrator
        self._tutor = tutor
        #: True when the caller supplied them, so we must not close what we did not open.
        self._borrowed_narrator = narrator is not None
        #: One automatic attempt to start the LLM per app run; a machine without ollama should
        #: not pay the probe on every single question.
        self._server_tried = False
        self.session_id: str | None = None
        self._last_spoken: str = ""

    # ------------------------------------------------------------- collaborators
    @property
    def narrator(self) -> Any:
        if self._narrator is None and getattr(self.settings, "tts_enabled", False):
            from certdojo.speech.narrator import Narrator

            self._narrator = Narrator.create(self.settings)
        return self._narrator

    @property
    def tutor(self) -> Any:
        if self._tutor is None and getattr(self.settings, "tutor_enabled", True) and self.cert:
            from certdojo.tutor import Tutor

            self._tutor = Tutor.create(self.settings, self.cert)
            if self._tutor is None and not self._server_tried:
                self._server_tried = True
                self._tutor = self._bootstrap_server()
        return self._tutor

    def _bootstrap_server(self) -> Any:
        """The tutor is enabled but nothing answered: bring the local server up ourselves.

        Learn mode is not a bonus feature you can shrug off, so "the model isn't running" is
        something to fix rather than report. A machine with no usable GPU gets the model on
        the CPU — slower, still a tutor. Everything here is best-effort: if it fails, the
        caller sees ``None`` exactly as before and the session carries on without a tutor.
        """
        from certdojo.tutor import Tutor, server

        try:
            state = server.status(self.settings.tutor_base_url)
            if not state.running:
                if not state.binary:
                    return None
                server.start(
                    self.settings.tutor_base_url,
                    cpu_only=server.preferred_cpu_only(self.settings),
                    num_ctx=self.settings.tutor_num_ctx,
                )
            return Tutor.create(self.settings, self.cert)
        except Exception:
            return None

    def invalidate(self) -> None:
        """Drop cached collaborators after a settings change so the next session rebuilds them."""
        if self._narrator is not None and not self._borrowed_narrator:
            self._narrator.close()
        if not self._borrowed_narrator:
            self._narrator = None
        self._tutor = None
        self._server_tried = False
        self._last_spoken = ""

    def close(self) -> None:
        """Give back everything we took: the voice engine, and the LLM if we started it."""
        if self._narrator is not None and not self._borrowed_narrator:
            self._narrator.close()
            self._narrator = None
        self._release_server()

    def _release_server(self) -> None:
        """Stop an LLM this run spawned, so the next run picks its own GPU/CPU mode.

        The device is decided when the daemon spawns, so leaving ours running would mean the
        next `./start --nogpu` finds a GPU server, reuses it, and appears to ignore the flag.
        A server certdojo did not start is left alone — that check lives in
        :func:`~certdojo.tutor.server.stop_if_ours`.
        """
        if getattr(self.settings, "tutor_keep_alive", False):
            return
        from certdojo.tutor import server

        server.stop_if_ours(getattr(self.settings, "tutor_base_url", ""))
        self._tutor = None

    # ------------------------------------------------------------------ session
    def start(self, session: QuizSession) -> None:
        self._last_spoken = ""
        if self.repo:
            self.session_id = self.repo.start_session(
                cert=session.cert.code, mode=session.config.mode, seed=session.seed
            )

    def narrate(self, pq: PresentedQuestion, session: QuizSession, *, force: bool = False) -> None:
        narrator = self.narrator
        if not narrator:
            return
        include = getattr(self.settings, "tts_read_options", True)
        text = render.question_speech_text(pq, include_options=include)
        if text == self._last_spoken and not force:
            return
        self._last_spoken = text
        narrator.say(text)
        nxt = session.index + 1
        if nxt < len(session.questions):
            narrator.prefetch(render.question_speech_text(session.questions[nxt], include_options=include))

    def narrate_feedback(self, pq: PresentedQuestion, verdict: Verdict) -> None:
        narrator = self.narrator
        if not narrator or not getattr(self.settings, "tts_read_explanations", False):
            return
        narrator.say(render.explanation_speech_text(pq.question, verdict))

    def stop_audio(self) -> None:
        if self._narrator is not None:
            self._narrator.stop()

    def persist(self, session: QuizSession, score: ScoreReport) -> None:
        if self.repo and self.session_id:
            session.persist(self.repo, self.session_id, score)


class CertDojoApp(App):
    CSS_PATH = CSS_PATH
    TITLE = "certdojo"

    def __init__(self, session: QuizSession | None, ctx: QuizContext) -> None:
        super().__init__()
        self.session = session
        self.ctx = ctx
        #: True when the app owns a home screen to come back to after each session.
        self.menu_mode = session is None

    def on_mount(self) -> None:
        if self.session is None:
            from certdojo.tui.home import HomeScreen

            self.push_screen(HomeScreen(self.ctx))
        else:
            self.ctx.start(self.session)
            self.push_screen(QuizScreen(self.session, self.ctx))

    def start_quiz(self, session: QuizSession) -> None:
        """Called by the menu: begin a session and hand control to the quiz screen."""
        self.session = session
        self.ctx.start(session)
        self.push_screen(QuizScreen(session, self.ctx))


def run_menu(settings: Any, cert: Any, repo: Repo | None = None) -> None:
    """Open the home screen. This is what `certdojo` and `certdojo start` run."""
    ctx = QuizContext(repo=repo, settings=settings, cert=cert)
    try:
        CertDojoApp(None, ctx).run()
    finally:
        ctx.close()


def run_tui(
    session: QuizSession,
    *,
    repo: Repo | None = None,
    narrator: Any = None,
    tutor: Any = None,
    settings: Any = None,
) -> ScoreReport:
    ctx = QuizContext(repo=repo, narrator=narrator, tutor=tutor, settings=settings, cert=session.cert)
    started = time.monotonic()
    try:
        CertDojoApp(session, ctx).run()
        if not session.finished:
            score = session.finish()
            ctx.persist(session, score)
        else:
            score = session.finish()
    finally:
        # A one-shot `certdojo practice --tui` releases the LLM too; otherwise the first
        # command of the day would pin the device for every command after it.
        ctx.close()
    session.started_at = session.started_at or started
    return score
