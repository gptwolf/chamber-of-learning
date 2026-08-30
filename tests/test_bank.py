from __future__ import annotations

import pytest

from certdojo.core.bank import BankError, BankFile, dedupe, load_file, load_pool, write_bank
from certdojo.core.models import get_cert


def test_bundled_banks_load_and_validate():
    pool = load_pool("clf-c02")
    assert len(pool) > 500, "the vendored banks should ship hundreds of questions"
    assert {b.name for b in pool.banks} >= {"certdojo-seed"}
    for question in pool:
        assert question.cert == "clf-c02"
        assert 1 <= question.domain <= 4
        assert question.answer_keys


def test_every_bundled_bank_declares_a_redistributable_licence():
    """The whole point of the vendoring rule: nothing unlicensed ships in the wheel."""
    for bank in load_pool("clf-c02").banks:
        assert bank.source.license.redistributable, f"{bank.name} is not redistributable"
        assert bank.source.attribution, f"{bank.name} must carry attribution"


def test_bundled_pool_covers_every_exam_domain():
    counts = load_pool("clf-c02").domain_counts()
    spec = get_cert("clf-c02")
    for domain in spec.domains:
        # Enough to draw a full exam's worth for that domain without repeats.
        assert counts.get(domain.number, 0) >= round(spec.exam_questions * domain.weight)


def test_dedupe_keeps_the_first_of_a_duplicate_pair(make_question):

    a = make_question("first")
    b = a.model_copy(update={"id": "second"})
    result = dedupe([a, b])
    assert [q.id for q in result] == ["first"]


def test_missing_bank_directory_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("CERTDOJO_BANK_DIR", str(tmp_path / "empty"))
    with pytest.raises(BankError, match="no question banks"):
        load_pool("does-not-exist")


def test_bank_roundtrips_through_disk(tmp_path, make_question, source):
    bank = BankFile(
        cert="clf-c02",
        name="roundtrip",
        source=source,
        questions=[make_question("a"), make_question("b", answers=("A", "C"))],
    )
    path = tmp_path / "roundtrip.json"
    assert write_bank(path, bank) == 2
    loaded = load_file(path)
    assert loaded.count == 2
    assert loaded.questions[1].type == "multi"


def test_corrupt_bank_reports_the_path(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(BankError, match="cannot read bank"):
        load_file(path)


def test_filter_by_domain_and_search(pool):
    only_two = pool.filter(domains=[2])
    assert only_two and all(q.domain == 2 for q in only_two)
    hits = pool.filter(search="d3-01")
    assert all("d3-01" in q.stem or any("d3-01" in o.text for o in q.options) for q in hits)
