"""Concrete TTS backends. Import registers them; none of them import heavy deps at module level."""

from certdojo.speech.engines import (  # noqa: F401
    chatterbox,
    http_engine,
    kokoro,
    piper,
    sherpa,
    system,
)
