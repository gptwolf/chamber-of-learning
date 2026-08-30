"""``certdojo stats`` — progress, readiness, weak spots."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Annotated, Optional

import typer

from certdojo.cli.render import console
from certdojo.cli.stats_view import full_report
from certdojo.store import Repo

app = typer.Typer(help="Progress and readiness.", no_args_is_help=False)


@app.callback(invoke_without_command=True)
def stats(
    ctx: typer.Context,
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
    days: Annotated[Optional[int], typer.Option("--days", help="Only count the last N days.")] = None,
) -> None:
    """Show accuracy per domain, coverage, and a readiness estimate."""
    if ctx.invoked_subcommand:
        return

    repo = Repo()
    try:
        if not repo.total_attempts(cert):
            console.print("[yellow]no attempts recorded yet — run `certdojo practice`[/yellow]")
            raise typer.Exit(0)
        console.print(full_report(cert, repo, days=days))
    finally:
        repo.close()


@app.command("export")
def export(
    out: Annotated[Path, typer.Argument(help="Destination file (.json or .csv).")],
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
) -> None:
    """Export every attempt for external analysis."""
    repo = Repo()
    try:
        rows = [
            dict(r)
            for r in repo.conn.execute("SELECT * FROM attempts WHERE cert=? ORDER BY answered_at", (cert,))
        ]
    finally:
        repo.close()
    if not rows:
        console.print("[yellow]nothing to export[/yellow]")
        raise typer.Exit(1)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".csv":
        with out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    else:
        out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    console.print(f"[green]✓[/green] {len(rows)} attempts → {out}")


@app.command("reset")
def reset(
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
    yes: Annotated[bool, typer.Option("--yes", "-y")] = False,
) -> None:
    """Delete all recorded progress for a certification."""
    repo = Repo()
    try:
        total = repo.total_attempts(cert)
        if not total:
            console.print("[yellow]nothing recorded[/yellow]")
            raise typer.Exit(0)
        if not yes and not typer.confirm(f"Delete {total} attempts for {cert}?", default=False):
            raise typer.Exit(0)
        repo.conn.execute("DELETE FROM attempts WHERE cert=?", (cert,))
        repo.conn.execute("DELETE FROM cards WHERE cert=?", (cert,))
        repo.conn.execute("DELETE FROM sessions WHERE cert=?", (cert,))
        repo.conn.execute("DELETE FROM flags WHERE cert=?", (cert,))
        console.print(f"[green]cleared {total} attempts[/green]")
    finally:
        repo.close()
