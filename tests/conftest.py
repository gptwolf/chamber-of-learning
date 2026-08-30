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
