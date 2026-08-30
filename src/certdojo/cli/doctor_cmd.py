"""``certdojo doctor`` — one screen that says what works and what to do about it."""

from __future__ import annotations

import platform
import sys

from rich.markup import escape
from rich.table import Table

from certdojo import __version__, paths
from certdojo.cli.render import console
from certdojo.config import settings as get_settings
from certdojo.core.bank import BankError, load_pool
from certdojo.speech.factory import probe_engines
from certdojo.speech.player import Player
from certdojo.store import Repo
from certdojo.tune import detect, load_state
from certdojo.tune.profiles import ProfileSelector


def doctor() -> None:
    """Check banks, storage, audio, voice engines, tutor and hardware tier."""
    settings = get_settings(reload=True)
    table = Table(title=f"certdojo {__version__} · self-check", show_lines=False)
    table.add_column("Check", style="cyan", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Detail", overflow="fold")

    def row(name: str, ok: bool | None, detail: str) -> None:
        mark = "[green]ok[/green]" if ok else ("[yellow]off[/yellow]" if ok is None else "[red]no[/red]")
        table.add_row(name, mark, escape(detail))

    row("python", True, f"{sys.version.split()[0]} on {platform.system()} {platform.machine()}")

    try:
        pool = load_pool(settings.cert)
        row("question bank", True, f"{len(pool)} unique questions from {len(pool.banks)} bank(s)")
    except BankError as exc:
        row("question bank", False, str(exc))

    try:
        repo = Repo()
        row("progress db", True, f"{repo.total_attempts(settings.cert)} attempts · {paths.db_path()}")
        repo.close()
    except Exception as exc:  # pragma: no cover - filesystem dependent
        row("progress db", False, str(exc))

    player = Player()
    row("audio output", player.available, f"backend: {player.backend}")

    for name, ok, reason in probe_engines(settings):
        row(f"tts:{name}", ok, reason)

    from certdojo.tutor.client import ChatClient

    client = ChatClient(base_url=settings.tutor_base_url, model=settings.tutor_model)
    ok, reason = client.available()
    detail = reason if not ok else f"{reason} · {', '.join(client.models()[:4]) or 'no models pulled'}"
    row("tutor", ok if settings.tutor_enabled else None, detail)

    state = load_state()
    if state:
        row(
            "tier",
            True,
            f"{state.tier} ({'manual' if state.manual else 'auto'}) · "
            f"mode {state.mode} · probed {state.detected_at}",
        )
    else:
        hardware = detect(probe_llm=False)
        suggested = ProfileSelector().resolve_tier(hardware)
        row("tier", None, f"not saved — `certdojo tune` would choose '{suggested}'")

    console.print(table)
    console.print(
        "[dim]Voice and tutor are optional; 'off'/'no' rows only matter if you want those "
        "features. `certdojo tune` configures both.[/dim]"
    )
