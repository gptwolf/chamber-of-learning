"""``certdojo bank`` — inspect, validate and import question banks."""

from __future__ import annotations

from typing import Annotated, Optional

import typer
from rich.table import Table

from certdojo import paths
from certdojo.banks.importers import IMPORTERS, ImportError_, get_importer
from certdojo.cli.render import console
from certdojo.core.bank import BankError, discover, load_file, load_pool, write_bank
from certdojo.core.models import get_cert

app = typer.Typer(help="Question banks: list, validate, import.", no_args_is_help=True)


@app.command("list")
def list_banks(cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02") -> None:
    """Show every bank certdojo can see, with provenance and licence."""
    table = Table(title=f"Question banks · {cert}")
    table.add_column("Bank", style="cyan")
    table.add_column("Questions", justify="right")
    table.add_column("Licence")
    table.add_column("Source", overflow="fold", style="dim")
    total = 0
    for path in discover(cert):
        try:
            bank = load_file(path)
        except BankError as exc:
            table.add_row(path.stem, "—", "[red]invalid[/red]", str(exc)[:60])
            continue
        total += bank.count
        table.add_row(bank.name, str(bank.count), bank.source.license.value, bank.source.url or "—")
    console.print(table)
    if total:
        pool = load_pool(cert)
        console.print(
            f"\n{total} questions across {len(pool.banks)} bank(s); "
            f"[bold]{len(pool)} unique[/bold] after de-duplication."
        )
        counts = pool.domain_counts()
        spec = get_cert(cert)
        for number, count in counts.items():
            console.print(f"  domain {number} · {spec.domain(number).name}: {count}")
    else:
        console.print("[yellow]no banks found[/yellow]")


@app.command("validate")
def validate(cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02") -> None:
    """Re-parse every bank against the schema and report duplicates."""
    problems = 0
    for path in discover(cert):
        try:
            bank = load_file(path)
        except BankError as exc:
            console.print(f"[red]✗ {path}[/red]\n{exc}")
            problems += 1
            continue
        console.print(f"[green]✓[/green] {bank.name:20} {bank.count:5} questions  {path}")
    try:
        pool = load_pool(cert)
    except BankError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    raw = sum(b.count for b in pool.banks)
    console.print(f"\n{raw} loaded · {len(pool)} unique · {raw - len(pool)} duplicates removed")
    if problems:
        raise typer.Exit(1)


@app.command("sources")
def sources() -> None:
    """List the importers, and say plainly which ones we may redistribute."""
    table = Table(title="Importable sources")
    table.add_column("Name", style="cyan")
    table.add_column("Licence")
    table.add_column("Bundled?")
    table.add_column("Certifications", style="dim")
    for name, importer in sorted(IMPORTERS.items()):
        table.add_row(
            name,
            importer.license.value,
            "[green]yes[/green]" if importer.vendorable else "[yellow]import only[/yellow]",
            ", ".join(importer.certs),
        )
    console.print(table)
    console.print(
        "\n[dim]'import only' means the upstream licence does not let certdojo redistribute the "
        "content. `certdojo bank add` fetches it to your machine; do not re-publish it.[/dim]"
    )


@app.command("add")
def add(
    source: Annotated[str, typer.Argument(help="Importer name — see `certdojo bank sources`.")],
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip the licence confirmation.")] = False,
) -> None:
    """Import a third-party bank into your own data directory."""
    try:
        importer = get_importer(source)
    except ImportError_ as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    if not importer.vendorable:
        console.print(
            f"[yellow]{importer.title}[/yellow] is licensed as "
            f"[bold]{importer.license.value}[/bold].\n"
            "certdojo will download it to your machine only. Do not redistribute it."
        )
        if not yes and not typer.confirm("Continue?", default=False):
            raise typer.Exit(1)

    console.print(f"fetching {importer.title} …")
    try:
        bank = importer.fetch(cert)
    except ImportError_ as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    target = paths.user_banks_dir() / cert / f"{importer.name}.json"
    count = write_bank(target, bank)
    console.print(f"[green]✓[/green] {count} questions → {target}")


@app.command("remove")
def remove(
    name: Annotated[str, typer.Argument(help="Bank name to remove from your data directory.")],
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
) -> None:
    """Delete an imported bank. Bundled banks cannot be removed this way."""
    target = paths.user_banks_dir() / cert / f"{name}.json"
    if not target.is_file():
        console.print(f"[yellow]no imported bank named {name!r} for {cert}[/yellow]")
        raise typer.Exit(1)
    target.unlink()
    console.print(f"[green]removed[/green] {target}")


@app.command("info")
def info(
    question_id: Annotated[Optional[str], typer.Argument(help="Show one question in full.")] = None,
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
) -> None:
    """Pool statistics, or the full record for a single question id."""
    pool = load_pool(cert)
    if question_id:
        question = pool.by_id.get(question_id)
        if question is None:
            console.print(f"[red]no question with id {question_id!r}[/red]")
            raise typer.Exit(1)
        console.print_json(question.model_dump_json(indent=2))
        return

    spec = get_cert(cert)
    table = Table(title=f"{spec.name} · pool")
    table.add_column("Domain", style="cyan")
    table.add_column("Questions", justify="right")
    table.add_column("Exam share", justify="right")
    for number, count in pool.domain_counts().items():
        domain = spec.domain(number)
        table.add_row(f"{number}. {domain.name}", str(count), f"{domain.weight:.0%}")
    console.print(table)
    multi = sum(1 for q in pool if q.type == "multi")
    explained = sum(1 for q in pool if q.explanation)
    console.print(f"\n{len(pool)} unique questions · {multi} multi-answer · {explained} with explanations")
