"""``certdojo tune`` — detect the machine, pick a tier, write ``.env``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.panel import Panel
from rich.table import Table

from certdojo import paths
from certdojo.cli.render import console
from certdojo.config import settings as get_settings
from certdojo.tune import HardwareState, detect, load_state, save_state
from certdojo.tune.detect import probe_llm_endpoint
from certdojo.tune.envwriter import diff, env_values, write_env
from certdojo.tune.profiles import TIERS, ProfileSelector, parse_models, suggest_tier

app = typer.Typer(help="Hardware detection and model tiering.", no_args_is_help=False)


@app.callback(invoke_without_command=True)
def tune(
    ctx: typer.Context,
    tier: Annotated[
        Optional[str], typer.Option("--tier", help="Force low|mid|high instead of auto-detecting.")
    ] = None,
    mode: Annotated[
        Optional[str],
        typer.Option("--mode", help="full (machine is yours) or gaming (leave headroom)."),
    ] = None,
    redetect: Annotated[
        bool, typer.Option("--redetect", help="Re-probe the hardware, ignoring the saved state.")
    ] = False,
    bench: Annotated[
        bool, typer.Option("--bench", help="Time the TTS engine and the LLM before deciding.")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would change without writing .env.")
    ] = False,
    env_path: Annotated[
        Optional[Path], typer.Option("--env-path", help="Where to write .env (default: ./.env).")
    ] = None,
) -> None:
    """Detect this machine, choose a tier, and write the matching .env."""
    if ctx.invoked_subcommand:
        return

    settings = get_settings(reload=True)
    saved = load_state()

    if saved and not redetect and saved.hardware:
        hardware = saved.hw
        # Cores and VRAM do not change between runs, but an LLM server comes and goes —
        # so re-probe just that, cheaply, rather than reusing a stale "no tutor" answer.
        hardware.llm_endpoint, hardware.llm_models = probe_llm_endpoint(settings.tutor_base_url)
        console.print("[dim]using saved hardware profile (--redetect to re-probe)[/dim]")
    else:
        with console.status("probing hardware…"):
            hardware = detect(llm_base_url=settings.tutor_base_url)

    if tier and tier not in TIERS and tier != "auto":
        console.print(f"[red]--tier must be one of: auto, {', '.join(TIERS)}[/red]")
        raise typer.Exit(1)
    if mode and mode not in {"full", "gaming"}:
        console.print("[red]--mode must be full or gaming[/red]")
        raise typer.Exit(1)

    chosen_mode = mode or (saved.mode if saved else "full")
    manual = bool(tier and tier != "auto") or bool(saved and saved.manual and not tier)
    requested_tier = tier or (saved.tier if saved and saved.manual else "auto")

    selector = ProfileSelector()
    auto_tier = suggest_tier(hardware, selector.data)
    profile = selector.profile(hardware, tier=requested_tier, mode=chosen_mode)

    console.print(Panel(hardware.summary(), title="Detected hardware", border_style="cyan"))

    table = Table(box=None, padding=(0, 2))
    table.add_column(style="dim", justify="right")
    table.add_column()
    table.add_row("Auto tier", auto_tier + (" [dim](overridden)[/dim]" if manual else ""))
    table.add_row(
        "Mode",
        chosen_mode + (" [dim](one tier below full)[/dim]" if chosen_mode == "gaming" else ""),
    )
    table.add_row("Chosen tier", f"[bold]{profile.tier}[/bold] — {profile.description}")
    table.add_row(
        "TTS",
        f"{profile.tts_engine} · {profile.tts_model} · {profile.tts_device} · {profile.tts_threads} threads",
    )
    table.add_row("Tutor", ", ".join(profile.tutor_models[:3]) if profile.tutor_enabled else "[dim]off[/dim]")
    if profile.notes:
        table.add_row("Note", profile.notes)
    console.print(table)

    benchmark: dict = {}
    if bench:
        from certdojo.tune.bench import bench_llm, bench_tts

        with console.status("timing text-to-speech…"):
            tts = bench_tts(settings, profile.tts_engine)
        if tts.ok:
            console.print(
                f"  TTS {tts.engine}: {tts.synth_s:.2f}s for {tts.audio_s:.1f}s of audio "
                f"→ RTF {tts.rtf:.2f} ({tts.realtime_x:.1f}x realtime)"
            )
            if tts.rtf > 0.9:
                console.print(
                    "  [yellow]slower than realtime — consider a smaller model or a lower tier[/yellow]"
                )
        else:
            console.print(f"  [yellow]TTS benchmark skipped: {tts.detail}[/yellow]")
        benchmark["tts"] = tts.to_dict()

        if hardware.llm_endpoint:
            with console.status("timing the tutor…"):
                llm = bench_llm(settings)
            console.print(
                f"  LLM {llm.model}: first token {llm.first_token_s:.2f}s, ~{llm.tokens_per_s:.0f} words/s"
                if llm.ok
                else f"  [yellow]LLM benchmark skipped: {llm.detail}[/yellow]"
            )
            benchmark["llm"] = llm.to_dict()

    tutor_model = selector.pick_tutor_model(profile, hardware.llm_models)
    if profile.tutor_enabled and tutor_model == "auto" and hardware.llm_models:
        console.print(
            f"[yellow]none of {profile.tutor_models[:3]} are pulled on your LLM server.[/yellow]\n"
            f"[dim]try: ollama pull {profile.tutor_models[0]}[/dim]"
        )

    values = env_values(profile, tutor_model=tutor_model, tutor_base_url=hardware.llm_endpoint)
    target = env_path or (Path.cwd() / ".env")
    changes = diff(target, values)

    console.print()
    if not changes:
        console.print(f"[green]{target} is already up to date.[/green]")
    else:
        console.print(f"[bold]{target}[/bold]")
        for key, old, new in changes:
            marker = "+" if old is None else "~"
            was = f"  [dim](was {old})[/dim]" if old else ""
            console.print(f"  [dim]{marker}[/dim] {key}={new}{was}")

    if dry_run:
        console.print("\n[dim]--dry-run: nothing written[/dim]")
    elif changes:
        write_env(target, values)
        console.print(f"\n[green]✓ wrote {target}[/green]")

    state = HardwareState(
        tier=requested_tier if manual else "auto",
        mode=chosen_mode,
        manual=manual,
        hardware=hardware.to_dict(),
        benchmark=benchmark,
    )
    if not dry_run:
        console.print(f"[dim]saved hardware profile → {save_state(state)}[/dim]")

    if not profile.tutor_enabled:
        console.print(
            "\n[dim]Tutor is off. Start a local server (e.g. `ollama serve`) and re-run "
            "`certdojo tune` to switch it on.[/dim]"
        )
    console.print(
        f"[dim]Voice is off by default — enable per session with `--voice`, or set "
        f"CERTDOJO_TTS_ENABLED=true. Model: `certdojo models pull {profile.tts_model}`.[/dim]"
    )


@app.command("show")
def show() -> None:
    """Print the saved tier/mode and where it came from."""
    state = load_state()
    if state is None:
        console.print("[yellow]no saved profile — run `certdojo tune`[/yellow]")
        raise typer.Exit(1)
    console.print(f"tier   {state.tier} ({'manual' if state.manual else 'auto'})")
    console.print(f"mode   {state.mode}")
    console.print(f"probed {state.detected_at}")
    console.print(f"host   {state.hw.summary()}")
    console.print(f"file   {paths.hardware_state_path()}")


@app.command("profiles")
def profiles() -> None:
    """Show the tier→model table, and where to override it."""
    selector = ProfileSelector()
    table = Table(title="Tier profiles")
    table.add_column("Tier", style="cyan")
    table.add_column("TTS")
    table.add_column("Tutor candidates", overflow="fold")
    table.add_column("Description", overflow="fold", style="dim")
    for tier in TIERS:
        raw = selector.data.get("tiers", {}).get(tier, {})
        table.add_row(
            tier,
            f"{raw.get('tts_engine', '?')} · {raw.get('tts_model', '?')}",
            ", ".join(m.name for m in parse_models(raw.get("tutor_models", []))) or "—",
            str(raw.get("description", "")),
        )
    console.print(table)
    console.print(f"\n[dim]defaults: {Path(__file__).parents[1] / 'tune' / 'profiles.toml'}[/dim]")
    console.print(f"[dim]override: {paths.user_profiles_path()} (merged over the defaults)[/dim]")
