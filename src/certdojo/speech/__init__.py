"""Optional text-to-speech. Nothing here is imported unless voice is switched on."""

from certdojo.speech.engine import SpeechEngine, SpeechError, Utterance

__all__ = ["SpeechEngine", "SpeechError", "Utterance"]
