"""The plain (non-Textual) quiz loop.

Kept deliberately simple: one prompt per question, no alternate screen, no mouse. It is the
mode that works over SSH on a dumb terminal, inside a pipe, with a screen reader, and it is
the mode ``listen`` uses so the audio is the interface.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rich.prompt import Prompt

from certdojo.cli import render
from certdojo.cli.render import console
from certdojo.core.sampler import PresentedQuestion
from certdojo.core.scoring import ScoreReport, Verdict
from certdojo.core.session import QuizSession
from certdojo.store import Repo

if TYPE_CHECKING:  # heavy optional imports stay out of the hot path
    from certdojo.speech.narrator import Narrator
    from certdojo.tutor import Tutor

HELP = """
[bold]Answering[/bold]
  a          select option A            ab / a,b   select several (multi-answer)
  <enter>    skip this question

[bold]Navigation[/bold]
  n / p      next / previous question   g 12       go to question 12
  ?          ask the tutor about this question
  r          repeat the audio           f          flag for later review
  x          finish now                 h          this help
"""

_LETTERS = re.compile(r"[a-hA-H]")


@dataclass
class RunResult:
    score: ScoreReport
    quit_early: bool
    session_id: str | None


def _parse(raw: str, valid: set[str]) -> tuple[str, frozenset[str]]:
    """Returns (command, selected_keys). command is '' when the input was an answer."""
    text = raw.strip().lower()
    if not text:
        return "skip", frozenset()
    if text in {"n", "p", "h", "x", "r", "f", "?", "q", "t"}:
        return {"q": "x", "t": "?"}.get(text, text), frozenset()
    if text.startswith("g"):
        return f"goto:{text[1:].strip()}", frozenset()
    keys = frozenset(m.group(0).upper() for m in _LETTERS.finditer(text))
    unknown = keys - valid
    if unknown or not keys:
        return "bad", frozenset()
    return "", keys


def run_session(
    session: QuizSession,
    *,
    repo: Repo | None = None,
    narrator: Narrator | None = None,
    tutor: Tutor | None = None,
    immediate_feedback: bool | None = None,
    autoplay: bool = True,
    read_explanations: bool = False,
) -> RunResult:
    feedback = session.config.immediate_feedback if immediate_feedback is None else immediate_feedback
    session_id = (
        repo.start_session(cert=session.cert.code, mode=session.config.mode, seed=session.seed)
        if repo
        else None
    )
    quit_early = False

    console.print()
    render.banner(
        f"{session.cert.name} · {session.config.mode} · {len(session)} questions"
        + (f" · seed {session.seed}" if session.config.seed is not None else "")
    )
    if narrator is not None:
        console.print(f"[dim]voice: {narrator.description}[/dim]")
    console.print("[dim]h for help[/dim]\n")

    while True:
        if session.expired:
            console.print("[bold red]Time is up.[/bold red]")
            break

        pq = session.current
        valid = {o.key for o in pq.options}
        console.print(
            render.question_panel(
                pq,
                position=session.position,
                cert=session.cert,
                selected=session.answers.get(pq.id, frozenset()),
                remaining_s=session.remaining_s,
                flagged=pq.id in session.flags,
            )
        )

        if narrator is not None and autoplay:
            narrator.say(render.question_speech_text(pq, include_options=session.config.mode != "drill"))
            _prefetch_next(session, narrator)

        try:
            raw = Prompt.ask("[bold cyan]answer[/bold cyan]", default="", show_default=False)
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]stopped[/dim]")
            quit_early = True
            break

        command, keys = _parse(raw, valid)

        if command == "bad":
            console.print(f"[red]pick from {', '.join(sorted(valid))}, or h for help[/red]")
            continue
        if command == "h":
            console.print(HELP)
            continue
        if command == "x":
            quit_early = True
            break
        if command == "f":
            state = session.toggle_flag()
            console.print("[yellow]flagged[/yellow]" if state else "[dim]unflagged[/dim]")
            continue
        if command == "r":
            if narrator is not None:
                narrator.say(render.question_speech_text(pq))
            continue
        if command == "?":
            _ask_tutor(tutor, session, pq, narrator)
            continue
        if command == "n":
            if not session.next():
                console.print("[dim]last question[/dim]")
            continue
        if command == "p":
            if not session.prev():
                console.print("[dim]first question[/dim]")
            continue
        if command.startswith("goto:"):
            target = command.split(":", 1)[1]
            if target.isdigit():
                session.goto(int(target) - 1)
            continue

        verdict = session.answer(keys)
        if feedback:
            if narrator is not None:
                narrator.stop()
            console.print(render.feedback_panel(pq, verdict))
            if narrator is not None and read_explanations:
                narrator.say(render.explanation_speech_text(pq.question, verdict))
            if tutor is not None and not verdict.is_correct:
                console.print("[dim]press ? on the next prompt to ask the tutor about this one[/dim]")

        if not session.next():
            break

    score = session.finish()
    if repo and session_id:
        session.persist(repo, session_id, score)

    console.print()
    console.print(render.score_panel(score, mode=session.config.mode, elapsed_s=session.elapsed_s))
    _print_misses(session, score)
    return RunResult(score=score, quit_early=quit_early, session_id=session_id)


def _prefetch_next(session: QuizSession, narrator: Narrator) -> None:
    nxt = session.index + 1
    if nxt < len(session.questions):
        narrator.prefetch(render.question_speech_text(session.questions[nxt]))


def _print_misses(session: QuizSession, score: ScoreReport) -> None:
    misses: list[tuple[object, Verdict]] = []
    for pq in session.questions:
        verdict = session.verdict_for(pq)
        if verdict and not verdict.is_correct:
            misses.append((pq, verdict))
    if not misses:
        return
    console.print()
    console.print(render.review_table(misses))  # type: ignore[arg-type]
    weak = score.weak_domains()
    if weak:
        names = ", ".join(session.cert.domain(d).name for d in weak)
        console.print(f"\n[yellow]Focus next on:[/yellow] {names}")
    console.print("[dim]certdojo review — drill the ones you missed[/dim]")


def _ask_tutor(
    tutor: Tutor | None,
    session: QuizSession,
    pq: PresentedQuestion,
    narrator: Narrator | None,
) -> None:
    if tutor is None:
        console.print("[dim]tutor is off — enable it with CERTDOJO_TUTOR_ENABLED=1[/dim]")
        return
    from certdojo.cli.tutor_view import ask_and_render

    ask_and_render(tutor, session, pq, narrator)
