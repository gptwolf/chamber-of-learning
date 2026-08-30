"""``certdojo tutor`` — talk to the optional local LLM outside a quiz."""

from __future__ import annotations

from typing import Annotated, Optional

import typer
from rich.panel import Panel

from certdojo.cli.render import console
from certdojo.config import settings as get_settings
from certdojo.core.models import get_cert
from certdojo.tutor import Tutor, TutorError
from certdojo.tutor.service import DISCLAIMER

app = typer.Typer(help="Local LLM tutor (optional).", no_args_is_help=True)


def _tutor(cert: str) -> Tutor:
    settings = get_settings(reload=True)
    settings.tutor_enabled = True
    try:
        tutor = Tutor.create(settings, get_cert(cert), required=True)
    except TutorError as exc:
        console.print(f"[red]{exc}[/red]")
        console.print("[dim]start a server: `ollama serve`, then `ollama pull qwen3:8b`[/dim]")
        raise typer.Exit(1) from exc
    assert tutor is not None
    return tutor


@app.command("explain")
def explain(
    topic: Annotated[str, typer.Argument(help="Concept or service to explain.")],
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
) -> None:
    """Explain a concept, grounded in the bundled study notes."""
    tutor = _tutor(cert)
    console.print(f"[dim]{tutor.description}[/dim]")
    with console.status("thinking…"):
        answer = tutor.deep_dive(topic)
    console.print(Panel(answer, title=topic, subtitle=DISCLAIMER, border_style="magenta"))


@app.command("serve")
def serve(
    stop_it: Annotated[bool, typer.Option("--stop", help="Stop a server certdojo started.")] = False,
    unload_it: Annotated[
        bool, typer.Option("--unload", help="Evict the model from memory to free VRAM.")
    ] = False,
    cpu: Annotated[
        bool, typer.Option("--cpu", help="Run the model on CPU only, leaving the GPU free.")
    ] = False,
    model: Annotated[Optional[str], typer.Option("--model", help="Model to unload.")] = None,
) -> None:
    """Start, stop or unload the local Ollama server."""
    from certdojo.tutor import server

    settings = get_settings(reload=True)
    base = settings.tutor_base_url

    if unload_it:
        target = model or server.status(base).loaded_model
        if not target:
            console.print("[yellow]nothing loaded to unload[/yellow]")
            raise typer.Exit(0)
        try:
            console.print(f"[green]{server.unload(target)}[/green]")
        except server.ServerError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        return

    if stop_it:
        console.print(server.stop(base))
        return

    state = server.status(base)
    if state.running:
        console.print(f"[green]already running[/green] — {state.describe()}")
        return
    try:
        with console.status("starting ollama…"):
            state = server.start(base, cpu_only=cpu, num_ctx=settings.tutor_num_ctx)
    except server.ServerError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    # This command's whole job is to leave a server up, so it opts out of the exit-time
    # cleanup every other entry point performs. `./start` marks it owned for the app that
    # follows; run by hand, the server is yours until `--stop`.
    server.disown()
    where = "CPU only" if cpu else "GPU if available"
    console.print(f"[green]started[/green] on {state.endpoint} ({where}, pid {state.pid})")


@app.command("status")
def status(
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
) -> None:
    """Check whether the tutor is reachable and what it would use."""
    from certdojo.tutor import server

    settings = get_settings(reload=True)
    state = server.status(settings.tutor_base_url)
    colour = "green" if state.running else "red"
    console.print(f"server    [{colour}]{state.describe()}[/{colour}]")
    console.print(f"endpoint  {state.endpoint}")
    if not state.running:
        hint = "certdojo tutor serve" if state.binary else "install ollama: https://ollama.com/download"
        console.print(f"[dim]start it with: {hint}[/dim]")
        raise typer.Exit(1)
    listed = ", ".join(state.models) if state.models else "[yellow]none pulled[/yellow]"
    console.print(f"models    {listed}")
    console.print(f"configured {settings.tutor_model}")

    from certdojo.tutor.grounding import NotesIndex

    console.print(f"notes     {NotesIndex(cert).build()} passages indexed for {cert}")


@app.command("pull")
def pull(
    model: Annotated[
        Optional[str], typer.Argument(help="Model to download. Defaults to the tier's pick.")
    ] = None,
) -> None:
    """Download a tutor model, with progress."""
    from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn

    from certdojo.tutor import server

    settings = get_settings(reload=True)
    state = server.status(settings.tutor_base_url)
    if not state.running:
        console.print("[red]no LLM server running — start one with `certdojo tutor serve`[/red]")
        raise typer.Exit(1)

    target = model or _suggested_model(settings)
    console.print(f"pulling [bold cyan]{target}[/bold cyan]")
    try:
        with Progress(
            TextColumn("[cyan]{task.description}"),
            BarColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            console=console,
        ) as progress:
            task = progress.add_task(target, total=None)
            for update in server.pull_stream(target, settings.tutor_base_url):
                progress.update(
                    task,
                    description=update.status[:38],
                    completed=update.completed,
                    total=update.total or None,
                )
    except server.ServerError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    console.print(f"[green]✓[/green] {target} ready")
    # Let the tuner notice the new model and switch the tutor on.
    from certdojo.cli.tune_cmd import tune as _tune  # noqa: F401

    console.print("[dim]run `certdojo tune` to make it the configured default[/dim]")


def _suggested_model(settings: object) -> str:
    from certdojo.tune import detect, load_state
    from certdojo.tune.profiles import ProfileSelector

    state = load_state()
    hardware = (
        state.hw if state and state.hardware else detect(llm_base_url=getattr(settings, "tutor_base_url", ""))
    )
    profile = ProfileSelector().profile(
        hardware,
        tier=state.tier if state and state.manual else "auto",
        mode=state.mode if state else "full",
    )
    return profile.tutor_model if profile.tutor_model != "auto" else "qwen3:8b"


@app.command("suggest")
def suggest(
    all_candidates: Annotated[
        bool, typer.Option("--all", help="List every candidate for this tier, best first.")
    ] = False,
    quiet: Annotated[
        bool, typer.Option("--quiet", "-q", help="Print only the model name, for scripts.")
    ] = False,
    pulled: Annotated[
        bool,
        typer.Option(
            "--pulled",
            help="Exit 0 only if a usable model is already installed. For scripts.",
        ),
    ] = False,
) -> None:
    """Print the tutor model this machine's tier calls for.

    Prefers something the server already has; otherwise names the one to pull. Used by the
    `./start` launcher, and by anyone who wants to know what to `ollama pull`.
    """
    from certdojo.tune import detect, load_state
    from certdojo.tune.profiles import ProfileSelector
    from certdojo.tutor.client import ChatClient

    settings = get_settings(reload=True)
    state = load_state()
    hardware = state.hw if state and state.hardware else detect(llm_base_url=settings.tutor_base_url)
    selector = ProfileSelector()
    profile = selector.profile(
        hardware,
        tier=state.tier if state and state.manual else "auto",
        mode=state.mode if state else "full",
    )
    candidates = profile.tutor_models or ["qwen3:8b"]

    client = ChatClient(base_url=settings.tutor_base_url, model="auto")
    available = client.models() if client.available()[0] else []
    already = selector.pick_tutor_model(profile, available)
    choice = already if already != "auto" else candidates[0]

    if pulled:
        if already == "auto":
            raise typer.Exit(1)
        if quiet:
            typer.echo(already)
        return

    if quiet:
        typer.echo(choice)
        return

    console.print(f"tier      [bold]{profile.tier}[/bold] · mode {profile.mode}")
    console.print(f"budget    {profile.usable_gb:.1f} GB usable for model weights")
    have_it = "  [green](already pulled)[/green]" if already != "auto" else ""
    console.print(f"suggested [bold cyan]{choice}[/bold cyan]{have_it}")
    if already == "auto":
        console.print(f"[dim]get it with: certdojo tutor pull {choice}[/dim]")
    if all_candidates:
        console.print("\ncandidates for this tier, best first:")
        for model in profile.tutor_all:
            have = any(model.name.lower() in m.lower() for m in available)
            if have:
                mark, style = "✓", "green"
            elif model in profile.tutor_candidates:
                mark, style = " ", ""
            else:
                mark, style = "✗", "red"
            size = f"{model.size_gb:.1f} GB" if model.size_gb else "size unknown"
            fits = "" if model in profile.tutor_candidates else "  too big for this machine"
            line = f"  {mark} {model.name:22} {size:>11}{fits}   {model.note}"
            console.print(f"[{style}]{line}[/{style}]" if style else line)


@app.command("notes")
def notes(
    query: Annotated[str, typer.Argument(help="Search the bundled study notes directly.")],
    cert: Annotated[str, typer.Option("--cert", "-c")] = "clf-c02",
    limit: Annotated[int, typer.Option("--limit", "-n")] = 3,
) -> None:
    """Search the notes corpus without involving an LLM at all."""
    from certdojo.tutor.grounding import NotesIndex

    index = NotesIndex(cert)
    index.build()
    results = index.search(query, limit=limit)
    if not results:
        console.print("[yellow]no matching passages[/yellow]")
        raise typer.Exit(1)
    for passage in results:
        title = f"{passage.section}" + (f" — {passage.heading}" if passage.heading else "")
        console.print(Panel(passage.text, title=title, border_style="cyan"))
