from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test off the developer's real config, data and cache directories."""
    for name in ("CONFIG", "DATA", "CACHE", "MODELS", "BANK"):
        monkeypatch.setenv(f"CERTDOJO_{name}_DIR", str(tmp_path / name.lower()))
    monkeypatch.setenv("CERTDOJO_DB_PATH", str(tmp_path / "progress.db"))
    monkeypatch.setenv("CERTDOJO_ENV_FILE", str(tmp_path / "absent.env"))
    for key in list(os.environ):
        if key.startswith("CERTDOJO_TTS") or key.startswith("CERTDOJO_TUTOR"):
            monkeypatch.delenv(key, raising=False)
    return tmp_path


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "llm_internals: exercises ChatClient/server directly; opts out of the no_llm guard.",
    )


@pytest.fixture(autouse=True)
def no_llm(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may reach a model or spawn a daemon.

    ``tutor_enabled`` defaults to True now, and the app starts the local server when nothing
    answers — behaviour we want in a session and never want in a test run. Tests that need a
    tutor inject a stub into :class:`QuizContext` directly, which bypasses both of these.

    ``@pytest.mark.llm_internals`` opts out, for the tests whose whole subject *is* the client
    or the server lifecycle. Those stub their own transport.
    """
    if request.node.get_closest_marker("llm_internals"):
        return

    from certdojo.tutor import client, server

    monkeypatch.setattr(client.ChatClient, "available", lambda self: (False, "no LLM in tests"), raising=True)

    def _refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test tried to start an LLM server")

    monkeypatch.setattr(server, "start", _refuse, raising=True)


@pytest.fixture
def source():
    from certdojo.core.models import License, Source

    return Source(name="test", license=License.MIT)


@pytest.fixture
def make_question(source):
    from certdojo.core.models import Option, Question

    def _make(qid: str = "q1", *, domain: int = 1, keys: str = "ABCD", answers=("A",), **kw):
        return Question(
            id=qid,
            cert="clf-c02",
            domain=domain,
            type="multi" if len(answers) > 1 else "single",
            stem=kw.pop("stem", f"Stem for {qid}?"),
            options=[Option(key=k, text=f"{qid} option {k}") for k in keys],
            answer_keys=list(answers),
            source=source,
            **kw,
        )

    return _make


@pytest.fixture
def pool(make_question):
    from pathlib import Path as _Path

    from certdojo.core.bank import LoadedBank, QuestionPool

    questions = []
    # Enough per domain that a 65-question exam can be drawn without redistribution.
    for domain in (1, 2, 3, 4):
        for i in range(40):
            questions.append(make_question(f"d{domain}-{i:02d}", domain=domain))
    bank = LoadedBank(
        name="test",
        path=_Path("test.json"),
        cert="clf-c02",
        source=questions[0].source,
        questions=tuple(questions),
    )
    return QuestionPool(cert="clf-c02", questions=tuple(questions), banks=(bank,))
