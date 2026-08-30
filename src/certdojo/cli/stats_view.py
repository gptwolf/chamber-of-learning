"""Progress rendering shared by ``certdojo stats`` and the TUI dashboard.

One implementation so the numbers can never disagree between the two surfaces.
"""

from __future__ import annotations

from dataclasses import dataclass

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from certdojo.core.bank import BankError, load_pool
from certdojo.core.models import CertSpec, get_cert
from certdojo.store import Repo


@dataclass
class Progress:
    """Everything the home screen and the stats command need, computed once."""

    cert: CertSpec
    attempts: int
    seen: int
    pool_size: int
    domains: dict[int, tuple[int, int]]
    due: int
    tracked: int
    readiness: float
    projected: int
    covered_weight: float

    @property
    def ready(self) -> bool:
        return self.projected >= self.cert.pass_scaled

    @property
    def unpractised(self) -> list[str]:
        return [d.name for d in self.cert.domains if not self.domains.get(d.number, (0, 0))[1]]


def gather(cert_code: str, repo: Repo, *, days: int | None = None) -> Progress:
    spec = get_cert(cert_code)
    domains = repo.domain_stats(cert_code, limit_days=days)
    weighted = 0.0
    covered = 0.0
    for domain in spec.domains:
        correct, asked = domains.get(domain.number, (0, 0))
        if asked:
            weighted += (correct / asked) * domain.weight
            covered += domain.weight
    readiness = weighted / covered if covered else 0.0
    try:
        pool_size = len(load_pool(cert_code))
    except BankError:
        pool_size = 0
    cards = repo.card_counts(cert_code)
    return Progress(
        cert=spec,
        attempts=repo.total_attempts(cert_code),
        seen=len(repo.attempt_stats(cert_code)),
        pool_size=pool_size,
        domains=domains,
        due=cards["due"],
        tracked=cards["total"],
        readiness=readiness,
        projected=spec.scaled_score(round(readiness * spec.exam_questions), spec.exam_questions),
        covered_weight=covered,
    )


def bar(fraction: float, width: int = 20) -> str:
    filled = round(max(0.0, min(1.0, fraction)) * width)
    colour = "green" if fraction >= 0.8 else "yellow" if fraction >= 0.65 else "red"
    return f"[{colour}]{'█' * filled}{'░' * (width - filled)}[/{colour}]"


def domain_table(progress: Progress, *, days: int | None = None) -> Table:
    spec = progress.cert
    title = f"{spec.name} · accuracy by domain" + (f" (last {days}d)" if days else "")
    table = Table(title=title)
    table.add_column("Domain", style="cyan")
    table.add_column("Correct", justify="right")
    table.add_column("Asked", justify="right")
    table.add_column("Accuracy", justify="right")
    table.add_column("Exam weight", justify="right", style="dim")
    table.add_column("", width=22)
    for domain in spec.domains:
        correct, asked = progress.domains.get(domain.number, (0, 0))
        accuracy = correct / asked if asked else 0.0
        table.add_row(
            f"{domain.number}. {domain.name}",
            str(correct),
            str(asked),
            f"{accuracy:.0%}",
            f"{domain.weight:.0%}",
            bar(accuracy),
        )
    return table


def readiness_panel(progress: Progress) -> Panel:
    spec = progress.cert
    lines = [
        f"Attempts: {progress.attempts}   Questions seen: {progress.seen}/{progress.pool_size}"
        + (f" ({progress.seen / progress.pool_size:.0%} of the pool)" if progress.pool_size else ""),
        f"Weighted accuracy: {progress.readiness:.0%}   "
        f"Projected scaled score: ~{progress.projected} (pass {spec.pass_scaled})",
    ]
    if progress.unpractised:
        lines.append(f"[yellow]Not yet practised:[/yellow] {', '.join(progress.unpractised)}")
    if progress.tracked:
        lines.append(f"Spaced repetition: {progress.due} due of {progress.tracked} tracked")
    lines.append(
        "[bold green]On track.[/bold green]"
        if progress.projected >= spec.pass_scaled + 50
        else "[bold yellow]Borderline — keep drilling the weak domains.[/bold yellow]"
        if progress.ready
        else "[bold red]Not ready yet.[/bold red]"
    )
    return Panel("\n".join(lines), title="Readiness", border_style="cyan")


def history_table(repo: Repo, cert_code: str, limit: int = 8) -> Table | None:
    rows = repo.recent_sessions(cert_code, limit=limit)
    if not rows:
        return None
    table = Table(title="Recent sessions")
    table.add_column("When", style="dim")
    table.add_column("Mode")
    table.add_column("Score", justify="right")
    table.add_column("Scaled", justify="right")
    table.add_column("Time", justify="right")
    for row in rows:
        table.add_row(
            row.started_at.replace("T", " ")[:16],
            row.mode,
            f"{row.correct}/{row.question_count}",
            str(row.scaled) if row.scaled else "—",
            f"{(row.duration_ms or 0) / 60000:.0f}m",
        )
    return table


def full_report(cert_code: str, repo: Repo, *, days: int | None = None) -> RenderableType:
    """The whole dashboard, or a nudge when there is nothing to show yet."""
    progress = gather(cert_code, repo, days=days)
    if not progress.attempts:
        return Text(
            "No attempts recorded yet — run a practice session and this fills in.",
            style="yellow",
        )
    parts: list[RenderableType] = [
        domain_table(progress, days=days),
        readiness_panel(progress),
        Text(
            "Readiness weights each domain by its exam share; it is an estimate from your own "
            "attempts, not a prediction of the real exam.",
            style="dim",
        ),
    ]
    history = history_table(repo, cert_code)
    if history is not None:
        parts.append(history)
    return Group(*parts)
