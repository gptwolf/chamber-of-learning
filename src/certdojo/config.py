"""Runtime settings, sourced from the environment and an optional ``.env`` file.

Precedence: explicit CLI flags > real environment variables > ``.env`` > built-in defaults.
``.env`` is written by ``certdojo tune``; nothing here ever writes it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_LOADED: set[Path] = set()


def load_dotenv(path: Path | None = None, *, override: bool = False) -> dict[str, str]:
    """Minimal ``.env`` reader: ``KEY=value``, ``#`` comments, optional quotes.

    Real environment variables win unless ``override`` is set, so
    ``CERTDOJO_TTS_ENGINE=piper certdojo practice`` behaves as expected.
    """
    target = path or _find_dotenv()
    values: dict[str, str] = {}
    if target is None or not target.is_file():
        return values
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        values[key] = value
        if override or key not in os.environ:
            os.environ[key] = value
    _LOADED.add(target)
    return values


def _find_dotenv() -> Path | None:
    explicit = os.environ.get("CERTDOJO_ENV_FILE")
    if explicit:
        return Path(explicit).expanduser()
    from certdojo import paths

    for candidate in (Path.cwd() / ".env", paths.config_dir() / ".env"):
        if candidate.is_file():
            return candidate
    return None


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int | None) -> int | None:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


@dataclass
class Settings:
    # --- hardware profile -------------------------------------------------
    tier: str = "auto"  # auto | low | mid | high
    mode: str = "full"  # full | gaming

    # --- speech -----------------------------------------------------------
    tts_enabled: bool = False
    tts_engine: str = "auto"  # auto | kokoro | supertonic | piper | chatterbox | system | http
    tts_voice: str = ""
    tts_speed: float = 1.0
    tts_device: str = "auto"  # auto | cpu | cuda
    tts_threads: int | None = None
    tts_prefetch: int = 2
    tts_read_options: bool = True
    tts_read_explanations: bool = False
    tts_http_url: str = "http://localhost:8880/v1/audio/speech"

    # --- tutor ------------------------------------------------------------
    # On by default: Learn mode teaches, and teaching needs a model. When nothing answers,
    # certdojo starts the local server itself (CPU if there is no usable GPU) rather than
    # quietly turning the feature off. Set CERTDOJO_TUTOR_ENABLED=false to opt out.
    tutor_enabled: bool = True
    tutor_base_url: str = "http://localhost:11434/v1"
    tutor_model: str = "auto"
    tutor_api_key: str = ""
    tutor_temperature: float = 0.2
    tutor_max_tokens: int = 700
    tutor_timeout_s: int = 120
    #: Context window for a daemon certdojo spawns, in tokens. Ollama defaults to 4096, which
    #: is not enough for what we send: a topic's notes run to ~1250 tokens before the system
    #: prompt, the answer key and twelve turns of conversation are added. Past the window the
    #: server silently drops the oldest messages — the grounding block — and an ungrounded
    #: tutor is exactly the one that invents AWS services. The `/v1` shim ignores a per-request
    #: `options.num_ctx`, so this is applied as OLLAMA_CONTEXT_LENGTH when we spawn the daemon.
    #: 8192 is chosen to be safe on a small card; raise it when there is VRAM to spare.
    tutor_num_ctx: int = 8192
    # When certdojo starts the LLM itself, it stops it again on exit. The GPU/CPU choice is
    # fixed when the daemon spawns, so a server left running from a GPU session would be
    # silently reused by the next `--nogpu` run. Set true to leave it up and keep the model
    # warm instead; a server you started yourself is never touched either way.
    tutor_keep_alive: bool = False

    # --- content / storage -------------------------------------------------
    cert: str = "clf-c02"
    seed: int | None = None
    banks: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def load(cls, dotenv: Path | None = None) -> Settings:
        load_dotenv(dotenv)
        banks = os.environ.get("CERTDOJO_BANKS", "").strip()
        return cls(
            tier=os.environ.get("CERTDOJO_TIER", "auto").lower(),
            mode=os.environ.get("CERTDOJO_MODE", "full").lower(),
            tts_enabled=_bool("CERTDOJO_TTS_ENABLED", False),
            tts_engine=os.environ.get("CERTDOJO_TTS_ENGINE", "auto").lower(),
            tts_voice=os.environ.get("CERTDOJO_TTS_VOICE", ""),
            tts_speed=_float("CERTDOJO_TTS_SPEED", 1.0),
            tts_device=os.environ.get("CERTDOJO_TTS_DEVICE", "auto").lower(),
            tts_threads=_int("CERTDOJO_TTS_THREADS", None),
            tts_prefetch=_int("CERTDOJO_TTS_PREFETCH", 2) or 2,
            tts_read_options=_bool("CERTDOJO_TTS_READ_OPTIONS", True),
            tts_read_explanations=_bool("CERTDOJO_TTS_READ_EXPLANATIONS", False),
            tts_http_url=os.environ.get("CERTDOJO_TTS_HTTP_URL", "http://localhost:8880/v1/audio/speech"),
            tutor_enabled=_bool("CERTDOJO_TUTOR_ENABLED", True),
            tutor_base_url=os.environ.get("CERTDOJO_TUTOR_BASE_URL", "http://localhost:11434/v1"),
            tutor_model=os.environ.get("CERTDOJO_TUTOR_MODEL", "auto"),
            tutor_api_key=os.environ.get("CERTDOJO_TUTOR_API_KEY", ""),
            tutor_temperature=_float("CERTDOJO_TUTOR_TEMPERATURE", 0.2),
            tutor_max_tokens=_int("CERTDOJO_TUTOR_MAX_TOKENS", 700) or 700,
            tutor_timeout_s=_int("CERTDOJO_TUTOR_TIMEOUT_S", 120) or 120,
            tutor_num_ctx=_int("CERTDOJO_TUTOR_NUM_CTX", 8192) or 8192,
            tutor_keep_alive=_bool("CERTDOJO_TUTOR_KEEP_ALIVE", False),
            cert=os.environ.get("CERTDOJO_CERT", "clf-c02").lower(),
            seed=_int("CERTDOJO_SEED", None),
            banks=tuple(b.strip() for b in banks.split(",") if b.strip()),
        )


_settings: Settings | None = None


def settings(reload: bool = False) -> Settings:
    global _settings
    if _settings is None or reload:
        _settings = Settings.load()
    return _settings
