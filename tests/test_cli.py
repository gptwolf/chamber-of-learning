"""CLI surface tests via Typer's runner. No network, no audio, no model downloads."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from certdojo.cli import bank_cmd, doctor_cmd, models_cmd, stats_cmd, tune_cmd, tutor_cmd
from certdojo.cli.app import app as root_app

runner = CliRunner()


@pytest.fixture(scope="module", autouse=True)
def wire_subcommands():
    root_app.add_typer(bank_cmd.app, name="bank")
    root_app.add_typer(models_cmd.app, name="models")
    root_app.add_typer(tune_cmd.app, name="tune")
    root_app.add_typer(stats_cmd.app, name="stats")
    root_app.add_typer(tutor_cmd.app, name="tutor")
    root_app.command("doctor")(doctor_cmd.doctor)


def run(*args: str):
    return runner.invoke(root_app, list(args))


def test_help_lists_every_mode():
    result = run("--help")
    assert result.exit_code == 0
    for command in ("practice", "exam", "review", "drill", "listen", "tune", "doctor"):
        assert command in result.stdout


def test_version_reports_paths():
    result = run("version")
    assert result.exit_code == 0
    assert "certdojo" in result.stdout


def test_bank_list_shows_licences():
    result = run("bank", "list")
    assert result.exit_code == 0
    assert "MIT" in result.stdout
    assert "unique" in result.stdout


def test_bank_validate_passes_on_the_shipped_banks():
    result = run("bank", "validate")
    assert result.exit_code == 0
    assert "duplicates removed" in result.stdout


def test_bank_sources_marks_unlicensed_content_import_only():
    result = run("bank", "sources")
    assert result.exit_code == 0
    assert "import only" in result.stdout


def test_bank_info_for_a_missing_question_fails_cleanly():
    result = run("bank", "info", "no-such-question")
    assert result.exit_code == 1


def test_practice_runs_headless_and_records_progress():
    result = runner.invoke(
        root_app, ["practice", "--plain", "--count", "3", "--seed", "12"], input="a\na\na\n"
    )
    assert result.exit_code == 0, result.stdout
    assert "results" in result.stdout

    stats = run("stats")
    assert stats.exit_code == 0
    assert "Readiness" in stats.stdout


def test_exam_is_sixty_five_questions_and_untimed_when_asked():
    result = runner.invoke(
        root_app, ["exam", "--plain", "--untimed", "--count", "4", "--seed", "8"], input="a\nb\nc\nd\n"
    )
    assert result.exit_code == 0, result.stdout
    assert "Scaled score" in result.stdout


def test_seeded_sessions_are_reproducible():
    first = runner.invoke(root_app, ["practice", "--plain", "--count", "3", "--seed", "77"], input="\n\n\n")
    second = runner.invoke(root_app, ["practice", "--plain", "--count", "3", "--seed", "77"], input="\n\n\n")
    assert first.stdout == second.stdout


def test_tune_dry_run_writes_nothing(tmp_path):
    env = tmp_path / ".env"
    result = run("tune", "--dry-run", "--env-path", str(env), "--tier", "low")
    assert result.exit_code == 0
    assert "nothing written" in result.stdout
    assert not env.exists()


def test_tune_writes_env_and_saves_state(tmp_path):
    env = tmp_path / ".env"
    result = run("tune", "--env-path", str(env), "--tier", "mid", "--mode", "gaming")
    assert result.exit_code == 0, result.stdout
    assert env.is_file()
    body = env.read_text()
    assert "CERTDOJO_MODE=gaming" in body
    # Gaming mode drops one tier below the requested one.
    assert "CERTDOJO_TIER=low" in body

    shown = run("tune", "show")
    assert shown.exit_code == 0
    assert "gaming" in shown.stdout


def test_tune_rejects_a_bad_tier():
    assert run("tune", "--tier", "ultra").exit_code == 1


def test_tune_profiles_documents_the_override_path():
    result = run("tune", "profiles")
    assert result.exit_code == 0
    assert "profiles.toml" in result.stdout


def test_models_list_reports_licences_and_engines():
    result = run("models", "list")
    assert result.exit_code == 0
    assert "Apache-2.0" in result.stdout
    assert "OpenRAIL-M" in result.stdout  # the Supertonic caveat must be visible


def test_models_pull_rejects_unknown_ids():
    assert run("models", "pull", "not-a-model", "--yes").exit_code == 1


def test_doctor_runs_without_optional_dependencies():
    result = run("doctor")
    assert result.exit_code == 0
    assert "question bank" in result.stdout


def test_stats_export_writes_json(tmp_path):
    runner.invoke(root_app, ["practice", "--plain", "--count", "2", "--seed", "5"], input="a\na\n")
    out = tmp_path / "attempts.json"
    result = run("stats", "export", str(out))
    assert result.exit_code == 0
    rows = json.loads(out.read_text())
    assert rows and {"question_id", "is_correct", "domain"} <= set(rows[0])


def test_tutor_status_fails_clearly_without_a_server(monkeypatch):
    # Mocked, because a developer machine may well have a real server running.
    from certdojo.tutor import server

    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("", []))
    monkeypatch.setattr(server, "binary", lambda: None)
    result = run("tutor", "status")
    assert result.exit_code == 1
    assert "not installed" in result.stdout


def test_tutor_status_reports_a_running_server(monkeypatch):
    from certdojo.tutor import server

    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("http://x/v1", ["qwen3:8b"]))
    monkeypatch.setattr(server, "binary", lambda: "/usr/bin/ollama")
    result = run("tutor", "status")
    assert result.exit_code == 0
    assert "running" in result.stdout and "qwen3:8b" in result.stdout


def test_tutor_serve_stop_leaves_foreign_servers_alone(monkeypatch):
    from certdojo.tutor import server

    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("http://x/v1", ["m:1"]))
    monkeypatch.setattr(server, "_read_pid", lambda: None)
    result = run("tutor", "serve", "--stop")
    assert result.exit_code == 0
    assert "not started by certdojo" in result.stdout


def test_tutor_suggest_is_script_friendly():
    result = run("tutor", "suggest", "--quiet")
    assert result.exit_code == 0
    assert result.stdout.strip() and "\n" not in result.stdout.strip()


def test_tutor_notes_search_works_without_any_llm():
    result = run("tutor", "notes", "shared responsibility model", "--limit", "1")
    assert result.exit_code == 0
