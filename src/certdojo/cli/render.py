"""Rich rendering shared by the plain CLI runner and the summary screens."""

from __future__ import annotations

from rich.align import Align
from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from certdojo.core.models import CertSpec, Question
from certdojo.core.sampler import PresentedQuestion
from certdojo.core.scoring import ScoreReport, Verdict

console = Console()

OK = "[bold green]"
BAD = "[bold red]"
DIM = "[dim]"


def question_panel(
    pq: PresentedQuestion,
    *,
    position: tuple[int, int],
    cert: CertSpec,
    selected: frozenset[str] = frozenset(),
    remaining_s: float | None = None,
    flagged: bool = False,
) -> Panel:
    index, total = position
    body = Text(pq.stem, style="bold")
    lines: list[RenderableType] = [body, Text()]
    for opt in pq.options:
        marker = "[x]" if opt.key in selected else "[ ]"
        style = "bold cyan" if opt.key in selected else ""
        lines.append(Text(f"  {marker} {opt.key}. {opt.text}", style=style))
    if pq.is_multi:
        lines.append(Text())
        lines.append(Text(f"  Choose {pq.required_choices}.", style="yellow"))

    domain = cert.domain(pq.question.domain)
    title = f"{cert.code.upper()} · {domain.name}"
    subtitle_bits = [f"{index}/{total}"]
    if remaining_s is not None:
        subtitle_bits.append(f"⏱ {int(remaining_s) // 60:02d}:{int(remaining_s) % 60:02d}")
    if flagged:
        subtitle_bits.append("⚑ flagged")
    return Panel(
        Group(*lines),
        title=title,
        subtitle=" · ".join(subtitle_bits),
        border_style="cyan" if not flagged else "yellow",
        padding=(1, 2),
    )


def feedback_panel(pq: PresentedQuestion, verdict: Verdict, *, show_explanation: bool = True) -> Panel:
    if verdict.skipped:
        head = Text("Skipped", style="bold yellow")
    elif verdict.is_correct:
        head = Text("Correct", style="bold green")
    else:
        head = Text("Incorrect", style="bold red")

    correct = ", ".join(sorted(verdict.correct))
    picked = ", ".join(sorted(verdict.selected)) or "—"
    lines: list[RenderableType] = [head, Text()]
    lines.append(
        Text.from_markup(f"You chose: [bold]{picked}[/bold]    Answer: [bold green]{correct}[/bold green]")
    )
    for key in sorted(verdict.correct):
        lines.append(Text(f"  ✓ {key}. {pq.option(key).text}", style="green"))
    for key in sorted(verdict.wrong):
        lines.append(Text(f"  ✗ {key}. {pq.option(key).text}", style="red"))
    if show_explanation and pq.question.explanation:
        lines.extend([Text(), Text(pq.question.explanation, style="dim")])
    if pq.question.references:
        lines.append(Text())
        for ref in pq.question.references:
            lines.append(Text(f"  → {ref}", style="blue underline"))
    return Panel(
        Group(*lines),
        border_style="green" if verdict.is_correct else "red",
        padding=(1, 2),
    )


def score_panel(score: ScoreReport, *, mode: str, elapsed_s: float) -> Panel:
    cert = score.cert
    table = Table.grid(padding=(0, 2))
    table.add_column(justify="right", style="dim")
    table.add_column()
    table.add_row("Answered", f"{score.total - score.skipped}/{score.total}")
    table.add_row("Correct", f"{score.correct} ({score.accuracy:.0%})")
    if mode == "exam":
        verdict = "[bold green]PASS[/bold green]" if score.passed else "[bold red]FAIL[/bold red]"
        table.add_row("Scaled score", f"{score.scaled}  (pass {cert.pass_scaled})")
        table.add_row("Result", verdict)
    whole = int(elapsed_s)
    table.add_row("Time", f"{whole // 60}m {whole % 60:02d}s")

    domains = Table(box=None, pad_edge=False)
    domains.add_column("Domain", style="cyan", no_wrap=True)
    domains.add_column("Score", justify="right")
    domains.add_column("", width=22)
    for number, (correct, asked) in score.by_domain().items():
        spec = cert.domain(number)
        pct = correct / asked if asked else 0.0
        filled = round(pct * 20)
        colour = "green" if pct >= 0.8 else "yellow" if pct >= 0.6 else "red"
        domains.add_row(
            f"{number}. {spec.name}",
            f"{correct}/{asked}",
            f"[{colour}]{'█' * filled}{'░' * (20 - filled)}[/{colour}]",
        )

    return Panel(
        Group(table, Text(), domains),
        title=f"{cert.code.upper()} · {mode} results",
        border_style="green" if (mode != "exam" or score.passed) else "red",
        padding=(1, 2),
    )


def review_table(items: list[tuple[PresentedQuestion, Verdict]]) -> Table:
    table = Table(title="Missed questions", show_lines=False, expand=True)
    table.add_column("#", width=4, justify="right")
    table.add_column("Question", overflow="fold")
    table.add_column("You", width=6)
    table.add_column("Answer", width=8, style="green")
    for i, (pq, verdict) in enumerate(items, 1):
        table.add_row(
            str(i),
            pq.stem[:110] + ("…" if len(pq.stem) > 110 else ""),
            ",".join(sorted(verdict.selected)) or "—",
            ",".join(sorted(verdict.correct)),
        )
    return table


def banner(text: str, style: str = "cyan") -> None:
    console.print(Align.center(Text(text, style=f"bold {style}")))


def question_speech_text(pq: PresentedQuestion, *, include_options: bool = True) -> str:
    """Flatten a question into something worth reading aloud."""
    parts = [pq.stem]
    if pq.is_multi:
        parts.append(f"Choose {pq.required_choices}.")
    if include_options:
        for opt in pq.options:
            parts.append(f"Option {opt.key}. {opt.text}")
    return " ".join(p.rstrip(".") + "." for p in parts)


def explanation_speech_text(question: Question, verdict: Verdict) -> str:
    head = "Correct." if verdict.is_correct else "Not quite."
    answer = ", ".join(sorted(verdict.correct))
    body = question.explanation or ""
    return f"{head} The answer is {answer}. {body}".strip()
