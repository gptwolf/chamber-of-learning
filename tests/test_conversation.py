"""Tutor modes and multi-turn state. No network: the client is a stub."""

from __future__ import annotations

import pytest

from certdojo.core.models import CLF_C02
from certdojo.core.sampler import present
from certdojo.tutor import prompts
from certdojo.tutor.service import HISTORY_TURNS, Conversation, Tutor


class StubClient:
    """Records the messages it was handed, so we can assert on what the model would see."""

    model = "stub"
    base_url = "stub://"

    def __init__(self) -> None:
        self.calls: list[list[dict[str, str]]] = []

    def stream(self, messages, *, on_reasoning=None):
        self.calls.append([dict(m) for m in messages])
        yield "ok"

    def complete(self, messages):
        self.calls.append([dict(m) for m in messages])
        return "ok"

    @property
    def last(self):
        return self.calls[-1]


def _conversation(mode: str = "teach", context: str = "TOPIC: IAM\n\nIAM controls access."):
    client = StubClient()
    base = prompts.conversation(mode_id=mode, context=context, cert_name=CLF_C02.name, cert_code=CLF_C02.code)
    return client, Conversation(client, base, mode=mode, cert=CLF_C02, context=context)


# ------------------------------------------------------------------------ modes


def test_every_mode_is_addressable_and_distinct():
    assert len(prompts.MODES) >= 7
    ids = [m.id for m in prompts.MODES]
    assert len(ids) == len(set(ids))
    tasks = [m.task for m in prompts.MODES]
    assert len(tasks) == len(set(tasks)), "two modes share an instruction"
    for mode_id in ids:
        assert prompts.mode(mode_id).label


def test_the_chip_rows_only_name_real_modes():
    for mode_id in (*prompts.QUESTION_MODES, *prompts.TOPIC_MODES):
        assert prompts.mode(mode_id).id == mode_id


def test_an_unknown_mode_says_what_it_knows():
    with pytest.raises(KeyError) as exc:
        prompts.mode("hypnosis")
    assert "hint" in str(exc.value)


def test_guide_mode_forbids_giving_the_answer():
    assert "Never give the answer" in prompts.mode("guide").task


def test_the_mode_instruction_lives_in_the_system_message():
    """In a user turn it would be diluted ten messages later; in the system message it holds."""
    _client, conversation = _conversation("guide")
    system = conversation.messages[0]
    assert system["role"] == "system"
    assert prompts.mode("guide").task in system["content"]
    # The anti-hallucination rules must survive alongside it.
    assert "Never invent AWS service names" in system["content"]


# -------------------------------------------------------------------- multiturn


def test_history_grows_on_both_sides():
    _client, conversation = _conversation()
    assert conversation.empty
    assert "".join(conversation.ask("what is a role?")) == "ok"
    assert [t.role for t in conversation.turns] == ["user", "assistant"]
    list(conversation.ask("and a policy?"))
    assert [t.text for t in conversation.turns][::2] == ["what is a role?", "and a policy?"]


def test_a_follow_up_can_see_the_earlier_exchange():
    client, conversation = _conversation()
    list(conversation.ask("first"))
    list(conversation.ask("second"))
    contents = [m["content"] for m in client.last]
    assert "first" in contents and "second" in contents


def test_an_empty_message_falls_back_to_the_modes_opener():
    _client, conversation = _conversation("quiz_me")
    list(conversation.ask("   "))
    assert conversation.turns[0].text == prompts.mode("quiz_me").opener


def test_history_is_trimmed_but_the_grounding_never_is():
    client, conversation = _conversation()
    for i in range(HISTORY_TURNS):
        list(conversation.ask(f"turn {i}"))
    sent = client.last
    assert sent[0]["role"] == "system"
    assert "IAM controls access." in sent[1]["content"], "the grounding block was trimmed away"
    assert len(sent) <= 3 + HISTORY_TURNS


def test_switching_mode_keeps_the_conversation():
    client, conversation = _conversation("teach")
    list(conversation.ask("teach me"))
    conversation.switch("guide")
    assert conversation.mode == "guide"
    list(conversation.ask("ok now ask me"))
    system = client.last[0]["content"]
    assert prompts.mode("guide").task in system
    assert prompts.mode("teach").task not in system
    assert any(m["content"] == "teach me" for m in client.last), "history was thrown away"


def test_a_failed_stream_still_closes_the_turn():
    """Otherwise the next question would be answered against a half-written history."""

    class Broken(StubClient):
        def stream(self, messages, *, on_reasoning=None):
            yield "partial"
            raise RuntimeError("connection reset")

    client = Broken()
    base = prompts.conversation(
        mode_id="teach", context="TOPIC: x", cert_name=CLF_C02.name, cert_code=CLF_C02.code
    )
    conversation = Conversation(client, base, mode="teach", cert=CLF_C02, context="TOPIC: x")
    with pytest.raises(RuntimeError):
        list(conversation.ask("go"))
    assert [t.role for t in conversation.turns] == ["user", "assistant"]
    assert conversation.turns[-1].text == "partial"


# ------------------------------------------------------------------ Tutor.converse


def test_converse_on_a_question_carries_the_answer_key(make_question):
    import random

    tutor = Tutor(StubClient(), CLF_C02, notes=None)
    pq = present(make_question("q1", answers=("B",)), random.Random(0))
    conversation = tutor.converse(mode="explain", pq=pq)
    context = conversation.messages[1]["content"]
    assert "CORRECT ANSWER:" in context
    assert pq.stem in context


def test_converse_on_a_topic_carries_the_notes():
    tutor = Tutor(StubClient(), CLF_C02, notes=None)
    conversation = tutor.converse(mode="teach", topic_title="IAM", topic_body="Roles grant access.")
    context = conversation.messages[1]["content"]
    assert "TOPIC: IAM" in context
    assert "Roles grant access." in context
