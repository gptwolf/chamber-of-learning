"""Ask the tutor anything, outside a question and outside a lesson.

The tutor used to be reachable only mid-quiz, which meant the one moment you could not use it
was the moment you were staring at a topic you had never heard of. This screen is the tutor
with no question attached: pick how you want to be taught, type, and keep going.

When nothing answers, the screen offers to start the local server rather than shrugging — an
unreachable tutor is a fixable state, not a dead end.
"""

from __future__ import annotations

from typing import Any

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from certdojo.learn.topics import Topic, TopicError, load_map
from certdojo.tui.tutor_pane import TutorPane
from certdojo.tui.widgets import ActionButton
from certdojo.tutor import prompts


class AskScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("s", "start_llm", "start the llm"),
        Binding("slash", "focus_input", "type", show=False),
    ]

    def __init__(self, ctx: Any, topic: Topic | None = None) -> None:
        super().__init__()
        self.ctx = ctx
        self.topic = topic

    def compose(self) -> ComposeResult:
        title = f"Ask · {self.topic.title}" if self.topic else "Ask the tutor"
        yield Static(title, id="status")
        with Horizontal(id="main"):
            with VerticalScroll(id="ask-log"):
                yield Static("", id="ask-intro")
            yield TutorPane(
                factory=self._conversation,
                modes=prompts.TOPIC_MODES,
                placeholder="ask anything about the exam…",
                id="tutorpane",
            )
        with Horizontal(id="actions"):
            yield ActionButton("s", "Start the LLM", "start_llm", id="act-start_llm")
            yield ActionButton("esc", "Back", "back", id="act-back")
        yield Static("[dim]pick a mode, then type · escape to go back[/dim]", id="hint")

    def on_mount(self) -> None:
        self.refresh_intro()
        self.query_one(TutorPane).focus_input()

    # ---------------------------------------------------------------- render
    def refresh_intro(self) -> None:
        settings = self.ctx.settings
        tutor = self.ctx.tutor
        lines = ["[bold]Ask the tutor[/bold]", ""]
        if tutor is not None:
            lines.append(f"[green]connected[/green]  [dim]{tutor.description}[/dim]")
            self.query_one("#act-start_llm", ActionButton).set_enabled(False)
        else:
            lines += [
                f"[yellow]nothing is answering at {settings.tutor_base_url}[/yellow]",
                "",
                "Press [bold]s[/bold] (or click Start the LLM) to bring the local model up. "
                "It runs on the GPU when there is one and on the CPU when there is not.",
            ]
            self.query_one("#act-start_llm", ActionButton).set_enabled(True)

        if self.topic:
            lines += ["", f"[dim]Grounded on: {self.topic.title}[/dim]"]
        else:
            lines += ["", "[dim]Grounded on the bundled study notes for this exam.[/dim]"]
            try:
                topic_map = load_map(self.ctx.cert.code)
                lines += [
                    "",
                    "[bold]Things you could ask[/bold]",
                    *(f"  · {t.title}" for t in list(topic_map)[:8]),
                ]
            except TopicError:
                pass
        self.query_one("#ask-intro", Static).update("\n".join(lines))

    # --------------------------------------------------------------- actions
    def _conversation(self, mode: str) -> Any:
        tutor = self.ctx.tutor
        if tutor is None:
            return None
        if self.topic is not None:
            return tutor.converse(mode=mode, topic_title=self.topic.title, topic_body=self.topic.study_text())
        return tutor.converse(mode=mode, topic_title=f"{self.ctx.cert.name} exam preparation")

    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_start_llm(self) -> None:
        if self.ctx.tutor is not None:
            self.notify("already connected")
            return
        self.notify("starting the local model…")
        self._start()

    @work(thread=True, exclusive=True)
    def _start(self) -> None:
        from certdojo.tutor import server

        settings = self.ctx.settings
        try:
            state = server.status(settings.tutor_base_url)
            if not state.binary and not state.running:
                self.app.call_from_thread(
                    self.notify,
                    "ollama is not installed — see https://ollama.com/download",
                    severity="warning",
                )
                return
            cpu_only = server.preferred_cpu_only(settings)
            # The CPU switches are environment variables on the process we spawn, so they
            # only mean anything when we are the ones spawning it. Naming a device we did
            # not choose would be a guess dressed up as a fact.
            ours = not state.running
            if ours:
                state = server.start(
                    settings.tutor_base_url, cpu_only=cpu_only, num_ctx=settings.tutor_num_ctx
                )
            settings.tutor_enabled = True
            self.ctx.invalidate()
            if self.ctx.tutor is None:
                self.app.call_from_thread(
                    self.notify,
                    "server is up but has no usable model — run `certdojo tutor pull`",
                    severity="warning",
                )
            elif ours:
                where = "CPU" if cpu_only else "GPU if available"
                self.app.call_from_thread(self.notify, f"tutor ready ({where})")
            else:
                self.app.call_from_thread(
                    self.notify, "tutor ready — reusing a server certdojo did not start"
                )
        except Exception as exc:
            self.app.call_from_thread(self.notify, str(exc), severity="error")
        self.app.call_from_thread(self.refresh_intro)
        self.app.call_from_thread(self.query_one(TutorPane).reset)

    def action_focus_input(self) -> None:
        self.query_one(TutorPane).focus_input()

    def action_back(self) -> None:
        self.app.pop_screen()
