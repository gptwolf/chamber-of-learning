"""``certdojo models`` — download, verify and remove TTS model weights."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.markup import escape
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TaskID,
    TextColumn,
    TransferSpeedColumn,
)
from rich.table import Table

from certdojo.cli.render import console
from certdojo.config import settings as get_settings
from certdojo.modelhub import MODELS, get_model, model_status
from certdojo.modelhub.download import DownloadError, ensure_model, remove_model, verify_model
from certdojo.speech.factory import probe_engines

app = typer.Typer(help="TTS model weights and engine availability.", no_args_is_help=True)


@app.command("list")
def list_models() -> None:
    """Catalogue of downloadable voices, plus which engines work on this machine."""
    table = Table(title="TTS models")
    table.add_column("Id", style="cyan")
    table.add_column("Engine")
    table.add_column("Size", justify="right")
    table.add_column("CPU RTF", justify="right")
    table.add_column("Licence")
    table.add_column("State")
    for spec in sorted(MODELS.values(), key=lambda m: (m.engine, m.id)):
        status = model_status(spec)
        state = (
            f"[green]installed[/green] ({status['bytes'] / 2**20:.0f} MB)"
            if status["installed"]
            else "[dim]not downloaded[/dim]"
        )
        table.add_row(spec.id, spec.engine, f"{spec.size_mb} MB", f"{spec.cpu_rtf:.2f}", spec.license, state)
    console.print(table)

    engines = Table(title="Engines")
    engines.add_column("Engine", style="cyan")
    engines.add_column("Usable")
    engines.add_column("Detail", overflow="fold")
    for name, ok, reason in probe_engines(get_settings()):
        engines.add_row(name, "[green]yes[/green]" if ok else "[red]no[/red]", escape(reason))
    console.print(engines)
    console.print("[dim]RTF = seconds of compute per second of audio; 0.50 means roughly 2x realtime.[/dim]")


@app.command("pull")
def pull(
    model_id: Annotated[str, typer.Argument(help="Model id from `certdojo models list`.")],
    force: Annotated[bool, typer.Option("--force", help="Re-download even if present.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip prompts.")] = False,
) -> None:
    """Download a model into the cache directory."""
    try:
        spec = get_model(model_id)
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    if spec.license_notice:
        console.print(f"[yellow]Licence notice — {spec.license}[/yellow]\n{spec.license_notice}\n")
    console.print(f"{spec.title} · about {spec.size_mb} MB · {spec.license}")
    if not yes and not typer.confirm("Download now?", default=True):
        raise typer.Exit(0)

    with Progress(
        TextColumn("[cyan]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        console=console,
    ) as progress:
        tasks: dict[str, TaskID] = {}

        def report(filename: str, done: int, total: int) -> None:
            if filename not in tasks:
                tasks[filename] = progress.add_task(filename, total=total or None)
            progress.update(tasks[filename], completed=done, total=total or None)

        try:
            directory = ensure_model(model_id, progress=report, force=force)
        except DownloadError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

    console.print(f"[green]✓[/green] {model_id} → {directory}")
    console.print(f"[dim]use it: CERTDOJO_TTS_ENGINE={spec.engine} CERTDOJO_TTS_MODEL={spec.id}[/dim]")


@app.command("verify")
def verify(model_id: Annotated[str, typer.Argument()]) -> None:
    """Re-hash an installed model against the manifest written at download time."""
    ok, problems = verify_model(model_id)
    if ok:
        console.print(f"[green]✓ {model_id} intact[/green]")
        return
    for problem in problems:
        console.print(f"[red]✗ {problem}[/red]")
    raise typer.Exit(1)


@app.command("rm")
def rm(
    model_id: Annotated[str, typer.Argument()],
    yes: Annotated[bool, typer.Option("--yes", "-y")] = False,
) -> None:
    """Delete an installed model and reclaim the disk."""
    status = model_status(get_model(model_id))
    if not status["installed"]:
        console.print(f"[yellow]{model_id} is not installed[/yellow]")
        raise typer.Exit(0)
    console.print(f"{model_id} occupies {status['bytes'] / 2**20:.0f} MB at {status['path']}")
    if not yes and not typer.confirm("Delete it?", default=False):
        raise typer.Exit(0)
    freed = remove_model(model_id)
    console.print(f"[green]freed {freed / 2**20:.0f} MB[/green]")


@app.command("voices")
def voices(
    engine: Annotated[str, typer.Option("--engine", "-e", help="Engine to query.")] = "auto",
) -> None:
    """List the voices the configured engine offers."""
    from certdojo.speech.engine import SpeechError
    from certdojo.speech.factory import build_engine

    try:
        speech = build_engine(get_settings(), None if engine == "auto" else engine)
    except SpeechError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    names = speech.voices()
    console.print(f"[bold]{speech.name}[/bold] · default [cyan]{speech.default_voice()}[/cyan]")
    if not names:
        console.print("[dim]this engine does not enumerate voices[/dim]")
        return
    for row in range(0, len(names), 6):
        console.print("  " + "  ".join(f"{n:16}" for n in names[row : row + 6]))


@app.command("cache")
def cache(
    clear: Annotated[bool, typer.Option("--clear", help="Delete all cached audio.")] = False,
) -> None:
    """Show or clear the synthesized-audio cache."""
    from certdojo.speech.cache import AudioCache

    audio = AudioCache()
    if clear:
        console.print(f"[green]removed {audio.clear()} cached clips[/green]")
        return
    stats = audio.stats()
    console.print(f"{int(stats['files'])} clips · {stats['bytes'] / 2**20:.1f} MB · {audio.root}")
