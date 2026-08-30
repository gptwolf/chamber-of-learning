"""``certdojo learn`` and ``certdojo plan`` — Learn mode without the TUI.

Everything the Learn screens do is reachable from the command line, because a menu entry that
only exists in the TUI is a menu entry nobody can script, pipe or put in a cron job. The TUI
is the nicer surface; it is not the only one.
"""

from __future__ import annotations

from typing import Annotated, Optional

import typer
from rich.table import Table

from certdojo.cli.render import console
from certdojo.config import settings as get_settings
from certdojo.core.bank import BankError, load_pool
from certdojo.core.models import get_cert
from certdojo.learn import plan as planning
from certdojo.learn.topics import TopicError, load_map
from certdojo.store import Repo
from certdojo.tutor import Tutor
from certdojo.tutor.service import DISCLAIMER

app = typer.Typer(help="Study topics: read the notes, get taught, plan what is next.")

CertOpt = Annotated[str, typer.Option("--cert", "-c", help="Certification code.")]


def _repo() -> Repo | None:
    try:
        return Repo()
    except Exception:
        return None


@app.command("list")
def list_topics(cert: CertOpt = "clf-c02") -> None:
    """Every topic, grouped by exam domain, with how you are doing on each."""
    spec = get_cert(cert)
    try:
        topic_map = load_map(cert)
    except TopicError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    try:
        pool = load_pool(cert)
    except BankError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    repo = _repo()
    stats = repo.attempt_stats(cert) if repo else {}
    done = repo.completed_topics(cert) if repo else {}

    table = Table(title=f"{spec.name} — {len(topic_map)} topics", header_style="bold")
    table.add_column("")
    table.add_column("id")
    table.add_column("topic")
    table.add_column("domain")
    table.add_column("notes", justify="right")
    table.add_column("questions", justify="right")
    table.add_column("accuracy", justify="right")

    for number, topics in topic_map.by_domain().items():
        for topic in topics:
            ids = topic.question_ids(pool)
            correct = sum(stats[q][0] for q in ids if q in stats)
            asked = sum(stats[q][1] for q in ids if q in stats)
            table.add_row(
                "[green]✓[/green]" if topic.id in done else "",
                topic.id,
                topic.title,
                f"{number} · {spec.domain(number).short}",
                str(topic.section_count()),
                str(len(ids)),
                f"{correct / asked:.0%}" if asked else "[dim]—[/dim]",
            )
    console.print(table)
    console.print("[dim]certdojo learn <id> to read one · certdojo plan for what is next[/dim]")


@app.command("coverage")
def coverage(
    cert: CertOpt = "clf-c02",
    show: Annotated[int, typer.Option("--show", "-n", help="How many uncovered questions to print.")] = 20,
) -> None:
    """Check that every question in the bank is taught by some topic.

    Learn mode is only honest when this is empty: a question no topic claims is reachable from
    every quiz mode and from no lesson, which is exactly the material someone who does not
    know the subject would never be taught. Exits non-zero when there is a gap, so it works
    in CI next to the test that enforces the same thing.
    """
    try:
        topic_map = load_map(cert)
        pool = load_pool(cert)
    except (TopicError, BankError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    orphans = topic_map.unclaimed(pool)
    covered = len(pool) - len(orphans)
    borrowed = sum(1 for topic in topic_map for q in topic.questions(pool) if q.domain != topic.domain)
    console.print(
        f"[bold]{covered}/{len(pool)}[/bold] questions covered by {len(topic_map)} topics "
        f"({covered / len(pool):.1%}) · {borrowed} cross-domain claims"
    )
    if not orphans:
        console.print("[green]full coverage — every question has a lesson[/green]")
        return

    console.print(f"\n[yellow]{len(orphans)} question(s) no topic teaches:[/yellow]")
    for question in orphans[:show]:
        console.print(f"  [dim]d{question.domain}[/dim] {question.stem[:100]}")
    if len(orphans) > show:
        console.print(f"  [dim]… and {len(orphans) - show} more[/dim]")
    console.print(f"\n[dim]Fix by widening `keywords` (or adding `claims`) in data/topics/{cert}.toml.[/dim]")
    raise typer.Exit(1)


@app.command("read")
def read(
    topic_id: Annotated[str, typer.Argument(help="Topic id, e.g. iam. See `certdojo learn list`.")],
    cert: CertOpt = "clf-c02",
) -> None:
    """Print a topic's study notes. No model involved."""
    topic = _topic(cert, topic_id)
    for doc, sections in topic.read():
        console.print(f"\n[bold]{doc.title}[/bold]")
        for section in sections:
            if section.heading:
                console.print(f"\n[bold cyan]{section.heading}[/bold cyan]")
            if not section.is_empty:
                console.print(section.body, highlight=False)


@app.command("teach")
def teach(
    topic_id: Annotated[str, typer.Argument(help="Topic id, e.g. iam.")],
    cert: CertOpt = "clf-c02",
    mode: Annotated[
        str, typer.Option("--mode", "-m", help="teach | guide | why | simpler | quiz_me.")
    ] = "teach",
) -> None:
    """Have the tutor teach a topic, grounded in that topic's own notes."""
    topic = _topic(cert, topic_id)
    settings = get_settings(reload=True)
    settings.tutor_enabled = True
    tutor = Tutor.create(settings, get_cert(cert))
    if tutor is None:
        console.print(f"[yellow]no tutor at {settings.tutor_base_url}[/yellow]")
        console.print(
            f"[dim]start one with `certdojo tutor serve`, or read it: `certdojo learn read {topic_id}`[/dim]"
        )
        raise typer.Exit(1)

    console.print(f"[bold]{topic.title}[/bold]  [dim]{tutor.description}[/dim]\n")
    conversation = tutor.converse(mode=mode, topic_title=topic.title, topic_body=topic.study_text())
    for chunk in conversation.open():
        console.print(chunk, end="", highlight=False, markup=False)
    console.print(f"\n\n[dim]{DISCLAIMER}[/dim]")


@app.command("plan")
def show_plan(
    cert: CertOpt = "clf-c02",
    rebuild: Annotated[
        bool, typer.Option("--rebuild", help="Re-score from your latest attempts (keeps ticks).")
    ] = False,
    limit: Annotated[Optional[int], typer.Option("--limit", "-n", help="Show only the first N.")] = None,
) -> None:
    """Your study plan: what to learn next, weakest first."""
    repo = _repo()
    try:
        pool = load_pool(cert)
    except BankError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    plan = planning.current(cert, repo, pool, rebuild=rebuild)
    table = Table(title=f"Study plan — {len(plan.done)}/{len(plan)} studied", header_style="bold")
    table.add_column("#", justify="right")
    table.add_column("")
    table.add_column("topic")
    table.add_column("d", justify="right")
    table.add_column("why")

    for item in list(plan)[:limit] if limit else plan:
        table.add_row(
            str(item.position),
            "[green]✓[/green]" if item.done else "",
            f"[dim]{item.title}[/dim]" if item.done else item.title,
            str(item.domain),
            f"[dim]{item.reason}[/dim]",
        )
    console.print(table)
    nxt = plan.next_up
    if nxt is not None:
        console.print(
            f"[dim]next:[/dim] [bold]{nxt.title}[/bold]  [dim]certdojo learn teach {nxt.topic_id}[/dim]"
        )
    else:
        console.print("[green]every topic studied — now drill: `certdojo review --due`[/green]")


@app.command("done")
def mark_done(
    topic_id: Annotated[str, typer.Argument(help="Topic id to tick off.")],
    cert: CertOpt = "clf-c02",
    undo: Annotated[bool, typer.Option("--undo", help="Untick it instead.")] = False,
) -> None:
    """Mark a topic studied (or not) in your plan."""
    topic = _topic(cert, topic_id)
    repo = _repo()
    if repo is None:
        console.print("[red]no progress database[/red]")
        raise typer.Exit(1)
    if planning.load(cert, repo) is None:
        planning.save(planning.build_plan(cert, repo, load_pool(cert)), repo)
    repo.mark_topic_done(cert, topic.id, done=not undo)
    console.print(f"{'unticked' if undo else '[green]✓[/green] studied'}: {topic.title}")


def _topic(cert: str, topic_id: str):  # type: ignore[no-untyped-def]
    try:
        topic_map = load_map(cert)
    except TopicError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    topic = topic_map.get(topic_id)
    if topic is None:
        console.print(f"[red]unknown topic {topic_id!r}[/red]")
        console.print(f"[dim]known: {', '.join(t.id for t in topic_map)}[/dim]")
        raise typer.Exit(1)
    return topic
