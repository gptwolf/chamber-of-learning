"""Turning a resolved Profile into ``.env`` lines, and diffing against what is already there."""

from __future__ import annotations

from pathlib import Path

from certdojo.tune.profiles import Profile

HEADER = """# certdojo configuration — written by `certdojo tune`.
# Every value here can also be set as a real environment variable, which wins over this file.
# Re-run `certdojo tune` after changing hardware, or edit by hand; nothing else rewrites it.
"""


def env_values(profile: Profile, *, tutor_model: str = "auto", tutor_base_url: str = "") -> dict[str, str]:
    values = {
        "CERTDOJO_TIER": profile.tier,
        "CERTDOJO_MODE": profile.mode,
        "CERTDOJO_TTS_ENABLED": "false",
        "CERTDOJO_TTS_ENGINE": profile.tts_engine,
        "CERTDOJO_TTS_MODEL": profile.tts_model,
        "CERTDOJO_TTS_VOICE": "",
        "CERTDOJO_TTS_SPEED": "1.0",
        "CERTDOJO_TTS_DEVICE": profile.tts_device,
        "CERTDOJO_TTS_THREADS": str(profile.tts_threads),
        "CERTDOJO_TTS_PREFETCH": str(profile.tts_prefetch),
        "CERTDOJO_TTS_READ_OPTIONS": _b(profile.tts_read_options),
        "CERTDOJO_TTS_READ_EXPLANATIONS": _b(profile.tts_read_explanations),
        "CERTDOJO_TUTOR_ENABLED": _b(profile.tutor_enabled),
        "CERTDOJO_TUTOR_MODEL": tutor_model,
        "CERTDOJO_TUTOR_MAX_TOKENS": str(profile.tutor_max_tokens),
    }
    if tutor_base_url:
        values["CERTDOJO_TUTOR_BASE_URL"] = tutor_base_url
    return values


def _b(value: bool) -> str:
    return "true" if value else "false"


def read_env(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def diff(path: Path, values: dict[str, str]) -> list[tuple[str, str | None, str]]:
    """[(key, old_or_None, new)] for everything that would change."""
    existing = read_env(path)
    changes: list[tuple[str, str | None, str]] = []
    for key, new in values.items():
        old = existing.get(key)
        if old != new:
            changes.append((key, old, new))
    return changes


def write_env(path: Path, values: dict[str, str], *, preserve_unknown: bool = True) -> Path:
    """Write ``.env``, keeping any keys the user added that we do not manage."""
    existing = read_env(path) if preserve_unknown else {}
    merged = {**existing, **values}
    lines = [HEADER]
    for key in sorted(merged):
        lines.append(f"{key}={merged[key]}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
