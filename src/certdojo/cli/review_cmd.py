"""Spaced-repetition review, backed by FSRS-6."""

from __future__ import annotations

import typer

from certdojo.cli.render import console
from certdojo.core.bank import load_pool
from certdojo.core.session import SessionConfig, build_session
from certdojo.review.scheduler import Scheduler
from certdojo.store import Repo


def run_due_review(*, cert: str, count: int, voice: bool, tutor: bool, tui: bool) -> None:
    """Build a session from the FSRS due queue and grade it back into the scheduler."""
    from certdojo.config import settings as get_settings

    settings = get_settings(reload=True)
    if voice:
        settings.tts_enabled = True
    if tutor:
        settings.tutor_enabled = True

    repo = Repo()
    scheduler = Scheduler(repo, cert)
    try:
        pool = load_pool(cert)
        due_ids = scheduler.due(limit=count, pool_ids=set(pool.by_id))
        if not due_ids:
            introduced = scheduler.introduce(pool, limit=count)
            if not introduced:
                console.print("[green]nothing due — you are caught up.[/green]")
                return
            due_ids = introduced
            console.print(f"[dim]nothing was due, so {len(due_ids)} new questions were introduced[/dim]")

        config = SessionConfig(
            cert=cert,
            mode="review",
            count=len(due_ids),
            question_ids=due_ids,
            immediate_feedback=True,
        )
        session = build_session(config, repo)

        narrator = None
        if settings.tts_enabled:
            from certdojo.speech.narrator import Narrator

            narrator = Narrator.create(settings)
        tutor_obj = None
        if settings.tutor_enabled:
            from certdojo.tutor import Tutor

            tutor_obj = Tutor.create(settings, session.cert)

        try:
            if tui:
                from certdojo.tui.app import run_tui

                run_tui(session, repo=repo, narrator=narrator, tutor=tutor_obj, settings=settings)
            else:
                from certdojo.cli.runner import run_session

                run_session(session, repo=repo, narrator=narrator, tutor=tutor_obj)
        finally:
            if narrator is not None:
                narrator.close()

        updated = scheduler.grade_session(session)
        console.print(f"[dim]spaced repetition updated for {updated} question(s)[/dim]")
        counts = repo.card_counts(cert)
        console.print(f"[dim]{counts['due']} due now · {counts['total']} tracked[/dim]")
    finally:
        repo.close()


def _unused() -> None:  # pragma: no cover
    raise typer.Exit(0)
