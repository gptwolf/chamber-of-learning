"""Filesystem locations. Every path is overridable by environment variable."""

from __future__ import annotations

import os
from pathlib import Path

from platformdirs import PlatformDirs

_dirs = PlatformDirs(appname="certdojo", appauthor=False, roaming=False)

#: Questions that ship with the package.
PACKAGE_DATA = Path(__file__).parent / "data"
PACKAGE_BANKS = PACKAGE_DATA / "banks"
PACKAGE_NOTES = PACKAGE_DATA / "notes"


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name)
    return Path(raw).expanduser() if raw else default


def config_dir() -> Path:
    """Where hardware.toml / profiles.toml overrides live."""
    return _env_path("CERTDOJO_CONFIG_DIR", Path(_dirs.user_config_dir))


def data_dir() -> Path:
    """Where the progress database lives."""
    return _env_path("CERTDOJO_DATA_DIR", Path(_dirs.user_data_dir))


def cache_dir() -> Path:
    """Where synthesized audio is cached."""
    return _env_path("CERTDOJO_CACHE_DIR", Path(_dirs.user_cache_dir))


def models_dir() -> Path:
    """Where downloaded TTS model weights live. Never inside the repo."""
    return _env_path("CERTDOJO_MODELS_DIR", cache_dir() / "models")


def user_banks_dir() -> Path:
    """Where imported (non-vendored) question banks land."""
    return _env_path("CERTDOJO_BANK_DIR", data_dir() / "banks")


def db_path() -> Path:
    return _env_path("CERTDOJO_DB_PATH", data_dir() / "progress.db")


def audio_cache_dir() -> Path:
    return cache_dir() / "audio"


def hardware_state_path() -> Path:
    return config_dir() / "hardware.toml"


def user_profiles_path() -> Path:
    return config_dir() / "profiles.toml"


def ensure_dirs() -> None:
    for path in (config_dir(), data_dir(), cache_dir(), models_dir(), user_banks_dir(), audio_cache_dir()):
        path.mkdir(parents=True, exist_ok=True)
