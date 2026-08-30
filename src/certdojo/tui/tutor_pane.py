"""The tutor as a conversation you can click at, rather than a one-shot paragraph.

Before this the tutor answered once and stopped: press ``?``, read a paragraph, no way to say
"that made no sense" or "why?". The pane keeps a :class:`~certdojo.tutor.Conversation` alive
for whatever you are looking at — a question or a topic — so switching pedagogy or asking a
follow-up carries the history with it.

The pane never blocks the UI: every request runs in a worker thread and streams back through
``call_from_thread``, the same pattern the old inline tutor used.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Input, Static

from certdojo.tui.widgets import Chip
from certdojo.tutor import prompts
from certdojo.tutor.service import DISCLAIMER

#: Built when a mode is chosen. Returns None when there is no tutor to talk to.
ConversationFactory = Callable[[str], Any]


class TutorPane(Vertical):
    """Mode chips, a transcript, and a box to type in."""

    DEFAULT_CSS = ""

    def __init__(
        self,
        *,
        factory: ConversationFactory,
        modes: Sequence[str] = prompts.QUESTION_MODES,
        placeholder: str = "ask a follow-up…",
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.factory = factory
        self.mode_ids = tuple(modes)
        self.placeholder = placeholder
        self.conversation: Any = None
        self._transcript: list[str] = []
        self._busy = False
        #: Modes whose chip is greyed out until the answer is revealed.
        self._locked: set[str] = set()

    # --------------------------------------------------------------- compose
    def compose(self) -> ComposeResult:
        with Horizontal(id="tutor-modes"):
            for mode_id in self.mode_ids:
                spec = prompts.mode(mode_id)
                yield Chip(f" {spec.label} ", mode_id, id=f"chip-{mode_id}")
        with VerticalScroll(id="tutor-log"):
            yield Static("", id="tutor-text")
        yield Input(placeholder=self.placeholder, id="tutor-input")
        yield Static(f"[dim]{DISCLAIMER}[/dim]", id="tutor-foot")

    def on_mount(self) -> None:
        self._say_idle()

    # ----------------------------------------------------------------- state
    @property
    def busy(self) -> bool:
        return self._busy

    def lock_modes(self, mode_ids: set[str]) -> None:
        """Grey out modes that make no sense yet — 'Explain' before you have answered."""
        self._locked = mode_ids
        for mode_id in self.mode_ids:
            self.query_one(f"#chip-{mode_id}", Chip).set_enabled(mode_id not in mode_ids)

    def reset(self) -> None:
        """New question, new topic: drop the conversation but keep the pane's shape."""
        self.conversation = None
        self._transcript = []
        self._busy = False
        if self.is_mounted:
            self._say_idle()
            for mode_id in self.mode_ids:
                self.query_one(f"#chip-{mode_id}", Chip).set_active(False)

    def _say_idle(self) -> None:
        lines = ["[dim]Pick how you want to be taught:[/dim]", ""]
        lines += [
            f"  [bold]{prompts.mode(m).label}[/bold] — [dim]{prompts.mode(m).hint}[/dim]"
            for m in self.mode_ids
        ]
        self._write("\n".join(lines))

    def _write(self, markup: str) -> None:
        self.query_one("#tutor-text", Static).update(markup)
        log = self.query_one("#tutor-log", VerticalScroll)
        log.scroll_end(animate=False)

    def _render_transcript(self, tail: str = "") -> None:
        parts = list(self._transcript)
        if tail:
            parts.append(tail)
        self._write("\n\n".join(parts))

    # --------------------------------------------------------------- actions
    def on_chip_pressed(self, event: Chip.Pressed) -> None:
        event.stop()
        self.choose(event.value)

    def choose(self, mode_id: str) -> None:
        if self._busy or mode_id in self._locked or mode_id not in self.mode_ids:
            return
        for other in self.mode_ids:
            self.query_one(f"#chip-{other}", Chip).set_active(other == mode_id)

        spec = prompts.mode(mode_id)
        if self.conversation is None:
            self.conversation = self.factory(mode_id)
            if self.conversation is None:
                self._write(
                    "[yellow]No tutor is reachable. Settings → start the LLM, or press "
                    "[bold]s[/bold] on the menu to ask there.[/yellow]"
                )
                return
        else:
            self.conversation.switch(mode_id)

        if spec.wants_learner_text:
            self._transcript.append(f"[bold]{spec.label}[/bold]  [dim]{spec.hint}[/dim]")
            self._transcript.append("[dim]Go ahead — type your explanation below.[/dim]")
            self._render_transcript()
            self.focus_input()
            return
        self._send(spec.opener, echo=False)

    def submit(self, text: str) -> None:
        if self._busy or not text.strip():
            return
        if self.conversation is None:
            self.choose(self.mode_ids[0])
            if self.conversation is None:
                return
        self._send(text, echo=True)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        event.input.value = ""
        self.submit(event.value)

    def focus_input(self) -> None:
        self.query_one("#tutor-input", Input).focus()

    # ---------------------------------------------------------------- worker
    def _send(self, text: str, *, echo: bool) -> None:
        if echo:
            self._transcript.append(f"[bold cyan]you[/bold cyan]  {text}")
        self._busy = True
        self._render_transcript("[dim]thinking…[/dim]")
        self._stream(text)

    @work(thread=True, exclusive=True)
    def _stream(self, text: str) -> None:
        conversation = self.conversation
        buffer = ""
        # A reasoning model can spend thousands of tokens thinking before the first word of
        # the answer. That is not a hang, but a motionless "thinking…" is indistinguishable
        # from one, so the scratchpad drives a visible counter. Throttled: repainting the
        # pane on every token would cost more than the inference.
        thought = 0
        painted = 0

        def on_reasoning(fragment: str) -> None:
            nonlocal thought, painted
            thought += len(fragment)
            if thought - painted < 80:
                return
            painted = thought
            self.app.call_from_thread(self._render_transcript, f"[dim]thinking… ({thought:,} chars)[/dim]")

        try:
            for chunk in conversation.ask(text, on_reasoning=on_reasoning):
                buffer += chunk
                self.app.call_from_thread(self._render_transcript, buffer)
        except Exception as exc:
            # Into the transcript, not just onto the screen: _done re-renders from the
            # transcript, so a message written straight to the widget would vanish again.
            self.app.call_from_thread(self._done, f"[yellow]tutor unavailable: {exc}[/yellow]")
            return
        self.app.call_from_thread(self._done, buffer)

    def _done(self, text: str) -> None:
        self._busy = False
        if text:
            self._transcript.append(text)
        self._render_transcript()
