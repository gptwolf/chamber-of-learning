"""Speech tests use a fake engine: no model downloads, no audio devices, no network."""

from __future__ import annotations

import math
import struct

import pytest

from certdojo.config import Settings
from certdojo.speech.cache import AudioCache
from certdojo.speech.engine import ENGINES, SpeechError, Utterance, pcm_to_wav
from certdojo.speech.factory import build_engine, probe_engines
from certdojo.speech.player import Player


def _tone(seconds: float = 0.2, rate: int = 22050) -> bytes:
    frames = b"".join(struct.pack("<h", int(12000 * math.sin(i / 20))) for i in range(int(rate * seconds)))
    return pcm_to_wav(frames, sample_rate=rate)


class FakeEngine:
    name = "fake"
    license = "test"
    bundled = True

    def __init__(self, **_):
        self.calls = 0

    def available(self):
        return True, "ready"

    def voices(self):
        return ["one", "two"]

    def default_voice(self):
        return "one"

    def warmup(self):
        pass

    def synth(self, utterance: Utterance) -> bytes:
        self.calls += 1
        return _tone()


class BrokenEngine(FakeEngine):
    name = "broken"

    def available(self):
        return False, "deliberately unavailable"


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setitem(ENGINES, "fake", FakeEngine)
    monkeypatch.setitem(ENGINES, "broken", BrokenEngine)
    return FakeEngine


def test_utterance_key_changes_with_every_input():
    base = Utterance(text="hello", voice="a", speed=1.0)
    assert base.key("e") == Utterance(text="hello", voice="a", speed=1.0).key("e")
    assert base.key("e") != Utterance(text="hello", voice="b", speed=1.0).key("e")
    assert base.key("e") != Utterance(text="hello", voice="a", speed=1.5).key("e")
    assert base.key("e") != base.key("other-engine")


def test_cache_roundtrip(tmp_path):
    cache = AudioCache(tmp_path)
    utterance = Utterance(text="hi")
    assert cache.get("fake", utterance) is None
    cache.put("fake", utterance, b"RIFFdata")
    assert cache.get("fake", utterance) == b"RIFFdata"


def test_cache_prunes_to_the_limit(tmp_path):
    cache = AudioCache(tmp_path, max_files=2)
    for i in range(5):
        cache.put("fake", Utterance(text=f"clip {i}"), b"x" * 10)
    cache.prune()
    assert int(cache.stats()["files"]) == 2


def test_unknown_engine_is_rejected():
    with pytest.raises(SpeechError, match="unknown TTS engine"):
        build_engine(Settings(), "not-an-engine")


def test_explicit_unavailable_engine_reports_why(registered):
    with pytest.raises(SpeechError, match="deliberately unavailable"):
        build_engine(Settings(), "broken")


def test_probe_reports_every_registered_engine(registered):
    names = {name for name, _, _ in probe_engines(Settings())}
    assert {"fake", "broken", "kokoro", "system", "http", "piper", "sherpa"} <= names


def test_narrator_caches_and_reuses_audio(registered, tmp_path, monkeypatch):
    from certdojo.speech.narrator import Narrator

    settings = Settings(tts_enabled=True, tts_engine="fake")
    narrator = Narrator.create(settings)
    assert narrator is not None
    monkeypatch.setattr(narrator.player, "play", lambda *a, **k: None)

    assert narrator.say("a question") is True
    assert narrator.engine.calls == 1
    assert narrator.say("a question") is True
    assert narrator.engine.calls == 1, "the second call must come from the cache"
    narrator.close()


def test_narrator_prefetch_fills_the_cache(registered, monkeypatch):
    from certdojo.speech.narrator import Narrator

    narrator = Narrator.create(Settings(tts_enabled=True, tts_engine="fake"))
    assert narrator is not None
    monkeypatch.setattr(narrator.player, "play", lambda *a, **k: None)
    narrator.prefetch("next question")
    narrator.say("next question")
    assert narrator.engine.calls == 1
    narrator.close()


def test_narrator_is_none_when_voice_is_off():
    from certdojo.speech.narrator import Narrator

    assert Narrator.create(Settings(tts_enabled=False)) is None


def test_narrator_survives_a_failing_engine(monkeypatch):
    from certdojo.speech.narrator import Narrator

    class Failing(FakeEngine):
        name = "failing"

        def synth(self, utterance):
            raise SpeechError("no audio for you")

    monkeypatch.setitem(ENGINES, "failing", Failing)
    narrator = Narrator.create(Settings(tts_enabled=True, tts_engine="failing"))
    assert narrator is not None
    assert narrator.say("anything") is False  # degrades, does not raise
    assert narrator.last_error == "no audio for you"
    narrator.close()


def test_duration_of_a_known_clip():
    assert Player.duration_s(_tone(0.5)) == pytest.approx(0.5, abs=0.01)
    assert Player.duration_s(b"not a wav") == 0.0


def test_speech_text_includes_options_and_choose_count(make_question):
    import random

    from certdojo.cli.render import question_speech_text
    from certdojo.core.sampler import present

    pq = present(make_question("q", answers=("A", "B")), random.Random(0))
    spoken = question_speech_text(pq)
    assert "Choose 2." in spoken
    assert "Option A." in spoken and "Option D." in spoken
    assert "Option A." not in question_speech_text(pq, include_options=False)
