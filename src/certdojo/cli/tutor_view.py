"""Rendering tutor responses in the plain CLI."""

from __future__ import annotations

from rich.live import Live
from rich.panel import Panel
from rich.text import Text

from certdojo.cli.render import console
from certdojo.core.sampler import PresentedQuestion
from certdojo.core.session import QuizSession
from certdojo.tutor import Tutor, TutorError
from certdojo.tutor.service import DISCLAIMER


def ask_and_render(
    tutor: Tutor,
    session: QuizSession,
    pq: PresentedQuestion,
    narrator: object | None = None,
) -> str:
    """Stream an explanation into a live panel, then optionally read it aloud."""
    answered = pq.id in session.answers
    verdict = session.verdict_for(pq)
    body = Text()
    title = "Tutor · explanation" if answered else "Tutor · hint"

    try:
        if not answered:
            text = tutor.hint(pq)
            body.append(text)
            console.print(_panel(body, title))
        else:
            with Live(_panel(body, title), console=console, refresh_per_second=12) as live:
                text = ""
                for chunk in tutor.explain_stream(pq, verdict):
                    text += chunk
                    body = Text(text)
                    live.update(_panel(body, title))
    except TutorError as exc:
        console.print(f"[yellow]tutor unavailable: {exc}[/yellow]")
        if pq.question.explanation:
            console.print(Panel(pq.question.explanation, title="Bank explanation", border_style="dim"))
        return ""

    if narrator is not None and text:
        narrator.say(text)  # type: ignore[attr-defined]
    return text


def _panel(body: Text, title: str) -> Panel:
    return Panel(body, title=title, subtitle=DISCLAIMER, border_style="magenta", padding=(1, 2))
