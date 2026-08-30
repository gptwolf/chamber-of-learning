"""``certdojo`` command line entry point."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Annotated, Optional

import typer

from certdojo import __version__, paths
from certdojo.cli.render import console
from certdojo.config import settings as get_settings
from certdojo.core.bank import BankError, load_pool
from certdojo.core.session import SessionConfig, build_session
from certdojo.store import Repo

app = typer.Typer(
    name="certdojo",
    help="Offline-first terminal trainer for AWS certification exams.",
    no_args_is_help=False,
    add_completion=True,
    rich_markup_mode="rich",
)

CertOpt = Annotated[str, typer.Option("--cert", "-c", help="Certification code, e.g. clf-c02.")]
DomainOpt = Annotated[
    Optional[list[int]],
    typer.Option("--domain", "-d", help="Restrict to exam domain(s) 1-4. Repeatable."),
]
TagOpt = Annotated[
    Optional[list[str]],
    typer.Option("--tag", "-t", help="Restrict to questions carrying a tag. Repeatable."),
]
CountOpt = Annotated[Optional[int], typer.Option("--count", "-n", help="How many questions.")]
SeedOpt = Annotated[Optional[int], typer.Option("--seed", help="Reproduce an exact session.")]
SearchOpt = Annotated[
    Optional[str], typer.Option("--search", "-s", help="Only questions containing this text.")
]
BankOpt = Annotated[
    Optional[list[str]], typer.Option("--bank", "-b", help="Limit to named bank(s). Repeatable.")
]
VoiceOpt = Annotated[
    bool,
    typer.Option("--voice/--no-voice", help="Read questions aloud (overrides CERTDOJO_TTS_ENABLED)."),
]
TutorOpt = Annotated[bool, typer.Option("--tutor/--no-tutor", help="Enable the local LLM tutor.")]
TuiOpt = Annotated[
    bool, typer.Option("--tui/--plain", help="Full-screen interface, or the simple prompt loop.")
]


@app.callback(invoke_without_command=True)
def main_callback(
    ctx: typer.Context,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Show warnings from the voice/tutor subsystems.")
    ] = False,
    env_file: Annotated[
        Optional[Path],
        typer.Option("--env-file", help="Load settings from this .env instead of the default lookup."),
    ] = None,
) -> None:
    logging.basicConfig(
        level=logging.WARNING if verbose else logging.ERROR,
        format="%(levelname)s %(name)s: %(message)s",
    )
    if env_file:
        import os

        os.environ["CERTDOJO_ENV_FILE"] = str(env_file)
    paths.ensure_dirs()
    # Bare `certdojo` opens the menu on a terminal, and prints help when piped.
    if ctx.invoked_subcommand is None:
        if sys.stdout.isatty():
            start()
        else:
            console.print(ctx.get_help())


# ---------------------------------------------------------------------- quiz
def _run_quiz(
    *,
    mode: str,
    cert: str,
    count: int | None,
    seed: int | None,
    domains: list[int] | None,
    tags: list[str] | None,
    search: str | None,
    banks: list[str] | None,
    voice: bool | None,
    tutor: bool | None,
    tui: bool,
    immediate: bool,
    time_limit_s: int | None = None,
    missed_only: bool = False,
    flagged_only: bool = False,
    autoplay: bool = True,
) -> None:
    settings = get_settings(reload=True)
    if voice is not None:
        settings.tts_enabled = voice
    if tutor is not None:
        settings.tutor_enabled = tutor

    config = SessionConfig(
        cert=cert or settings.cert,
        mode=mode,  # type: ignore[arg-type]
        count=count,
        seed=seed if seed is not None else settings.seed,
        domains=domains or None,
        tags=tags or None,
        search=search,
        banks=banks or (list(settings.banks) or None),
        immediate_feedback=immediate,
        time_limit_s=time_limit_s,
        missed_only=missed_only,
        flagged_only=flagged_only,
    )

    repo = Repo()
    try:
        session = build_session(config, repo)
    except (BankError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    narrator = None
    if settings.tts_enabled:
        from certdojo.speech.narrator import Narrator

        narrator = Narrator.create(settings)
        if narrator is None:
            console.print(
                "[yellow]voice requested but no engine is available — continuing silently.[/yellow]"
            )
            console.print("[dim]try: certdojo models pull kokoro-v1.0   (or certdojo doctor)[/dim]")

    tutor_obj = None
    if settings.tutor_enabled:
        from certdojo.tutor import Tutor

        tutor_obj = Tutor.create(settings, session.cert)
        if tutor_obj is None:
            console.print(
                "[yellow]tutor requested but no LLM server answered — continuing without it.[/yellow]"
            )

    try:
        if tui and sys.stdout.isatty():
            from certdojo.tui.app import run_tui

            run_tui(session, repo=repo, narrator=narrator, tutor=tutor_obj, settings=settings)
        else:
            from certdojo.cli.runner import run_session

            run_session(
                session,
                repo=repo,
                narrator=narrator,
                tutor=tutor_obj,
                autoplay=autoplay,
                read_explanations=settings.tts_read_explanations,
            )
    finally:
        if narrator is not None:
            narrator.close()
        repo.close()


@app.command()
def practice(
    cert: CertOpt = "clf-c02",
    domain: DomainOpt = None,
    tag: TagOpt = None,
    count: CountOpt = None,
    seed: SeedOpt = None,
    search: SearchOpt = None,
    bank: BankOpt = None,
    voice: VoiceOpt = False,
    tutor: TutorOpt = False,
    tui: TuiOpt = True,
) -> None:
    """Study with immediate feedback and explanations."""
    _run_quiz(
        mode="practice",
        cert=cert,
        count=count,
        seed=seed,
        domains=domain,
        tags=tag,
        search=search,
        banks=bank,
        voice=voice or None,
        tutor=tutor or None,
        tui=tui,
        immediate=True,
    )


@app.command()
def exam(
    cert: CertOpt = "clf-c02",
    count: CountOpt = None,
    seed: SeedOpt = None,
    bank: BankOpt = None,
    voice: VoiceOpt = False,
    tui: TuiOpt = True,
    timed: Annotated[bool, typer.Option("--timed/--untimed", help="Enforce the real time limit.")] = True,
) -> None:
    """Sit a full-length, domain-weighted mock exam. No feedback until the end."""
    from certdojo.core.models import get_cert

    spec = get_cert(cert)
    _run_quiz(
        mode="exam",
        cert=cert,
        count=count,
        seed=seed,
        domains=None,
        tags=None,
        search=None,
        banks=bank,
        voice=voice or None,
        tutor=False,
        tui=tui,
        immediate=False,
        time_limit_s=spec.exam_minutes * 60 if timed else None,
    )


@app.command()
def review(
    cert: CertOpt = "clf-c02",
    count: CountOpt = 20,
    seed: SeedOpt = None,
    voice: VoiceOpt = False,
    tutor: TutorOpt = False,
    tui: TuiOpt = True,
    flagged: Annotated[
        bool, typer.Option("--flagged", help="Review flagged questions instead of missed ones.")
    ] = False,
    due: Annotated[bool, typer.Option("--due", help="Use the spaced-repetition due queue.")] = False,
) -> None:
    """Re-drill what you got wrong, flagged, or what spaced repetition says is due."""
    if due:
        from certdojo.cli.review_cmd import run_due_review

        run_due_review(cert=cert, count=count or 20, voice=voice, tutor=tutor, tui=tui)
        return
    _run_quiz(
        mode="review",
        cert=cert,
        count=count,
        seed=seed,
        domains=None,
        tags=None,
        search=None,
        banks=None,
        voice=voice or None,
        tutor=tutor or None,
        tui=tui,
        immediate=True,
        missed_only=not flagged,
        flagged_only=flagged,
    )


@app.command()
def drill(
    cert: CertOpt = "clf-c02",
    domain: DomainOpt = None,
    tag: TagOpt = None,
    count: CountOpt = 30,
    seed: SeedOpt = None,
    tui: TuiOpt = True,
) -> None:
    """Rapid-fire: no explanations until the end. Good for recall speed."""
    _run_quiz(
        mode="drill",
        cert=cert,
        count=count,
        seed=seed,
        domains=domain,
        tags=tag,
        search=None,
        banks=None,
        voice=None,
        tutor=False,
        tui=tui,
        immediate=False,
    )


@app.command()
def listen(
    cert: CertOpt = "clf-c02",
    domain: DomainOpt = None,
    count: CountOpt = 10,
    seed: SeedOpt = None,
    engine: Annotated[
        Optional[str], typer.Option("--engine", help="Force a TTS engine for this session.")
    ] = None,
) -> None:
    """Hands-free mode: questions are read aloud, you answer by keypress."""
    import os

    os.environ["CERTDOJO_TTS_ENABLED"] = "true"
    if engine:
        os.environ["CERTDOJO_TTS_ENGINE"] = engine
    os.environ.setdefault("CERTDOJO_TTS_READ_EXPLANATIONS", "true")
    _run_quiz(
        mode="listen",
        cert=cert,
        count=count,
        seed=seed,
        domains=domain,
        tags=None,
        search=None,
        banks=None,
        voice=True,
        tutor=None,
        tui=False,
        immediate=True,
    )


@app.command()
def start(
    cert: CertOpt = "clf-c02",
) -> None:
    """Open the certdojo menu. This is what plain `certdojo` does."""
    from certdojo.core.models import get_cert
    from certdojo.tui.app import run_menu

    settings = get_settings(reload=True)
    spec = get_cert(cert or settings.cert)
    if not sys.stdout.isatty():
        console.print("[yellow]certdojo start needs an interactive terminal.[/yellow]")
        console.print("[dim]try `certdojo practice --plain` for a pipe-friendly session[/dim]")
        raise typer.Exit(1)

    try:
        pool_check = load_pool(spec.code)
    except BankError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    del pool_check

    repo = Repo()
    try:
        run_menu(settings, spec, repo)
    finally:
        repo.close()


@app.command()
def version() -> None:
    """Show the installed version and where certdojo keeps its files."""
    console.print(f"[bold]certdojo[/bold] {__version__}")
    console.print(f"  config  {paths.config_dir()}")
    console.print(f"  data    {paths.data_dir()}")
    console.print(f"  cache   {paths.cache_dir()}")
    console.print(f"  models  {paths.models_dir()}")


def main() -> None:
    from certdojo.cli import (
        bank_cmd,
        doctor_cmd,
        learn_cmd,
        models_cmd,
        stats_cmd,
        tune_cmd,
        tutor_cmd,
    )

    app.add_typer(bank_cmd.app, name="bank")
    app.add_typer(models_cmd.app, name="models")
    app.add_typer(tune_cmd.app, name="tune")
    app.add_typer(stats_cmd.app, name="stats")
    app.add_typer(tutor_cmd.app, name="tutor")
    app.add_typer(learn_cmd.app, name="learn")
    # `certdojo plan` is the one Learn command you reach for daily, so it gets a top-level
    # name as well as `certdojo learn plan`.
    app.command("plan")(learn_cmd.show_plan)
    app.command("doctor")(doctor_cmd.doctor)
    try:
        app()
    finally:
        _release_llm()


def _release_llm() -> None:
    """Stop an LLM this run started, whatever the command was and however it ended.

    The TUI releases it through ``QuizContext.close``, but plain commands never build one —
    and a command that dies on a usage error never reaches any cleanup of its own. This is
    the backstop, and it is a no-op unless this process (or the ``./start`` launcher that
    invoked it) actually spawned the daemon. ``certdojo tutor serve`` disowns it on purpose.
    """
    try:
        from certdojo.tutor import server

        if get_settings().tutor_keep_alive:
            return
        server.stop_if_ours(get_settings().tutor_base_url)
    except Exception:  # exiting must never fail because cleanup did
        pass


if __name__ == "__main__":
    main()
