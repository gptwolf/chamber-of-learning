"""Tier profiles: the data-driven half of the tuner.

Nothing in certdojo hardcodes a model name. The tuner picks a tier, this module reads the
tier's profile from ``profiles.toml``, and the profile names the engine, the model and the
tutor candidates. Users override any of it by dropping their own ``profiles.toml`` into the
config directory.
"""

from __future__ import annotations

import contextlib
import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # py311+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - py310
    import tomli as tomllib  # type: ignore[no-redef]

from certdojo import paths
from certdojo.tune.detect import Hardware

TIERS = ("low", "mid", "high")
DEFAULT_PROFILES = Path(__file__).parent / "profiles.toml"


@dataclass(frozen=True)
class LlmModel:
    """A tutor model candidate, with the download size used to decide whether it fits."""

    name: str
    size_gb: float = 0.0
    note: str = ""

    def fits(self, usable_gb: float) -> bool:
        # Size 0 means "unknown" — never rule those out, just do not promise they fit.
        return self.size_gb <= 0 or usable_gb <= 0 or self.size_gb <= usable_gb


def parse_models(raw: object) -> list[LlmModel]:
    """Accept both `["qwen3:8b"]` and `[{name = ..., size_gb = ...}]` in profiles.toml."""
    models: list[LlmModel] = []
    if not isinstance(raw, list):
        return models
    for entry in raw:
        if isinstance(entry, str):
            models.append(LlmModel(name=entry))
        elif isinstance(entry, dict) and entry.get("name"):
            models.append(
                LlmModel(
                    name=str(entry["name"]),
                    size_gb=float(entry.get("size_gb", 0.0) or 0.0),
                    note=str(entry.get("note", "")),
                )
            )
    return models


#: Left free for the KV cache, the desktop, and anything else sharing the device.
VRAM_HEADROOM_GB = 1.5


def usable_model_gb(hardware: Hardware, gaming: dict | None = None, *, mode: str = "full") -> float:
    """How much memory a tutor model may actually occupy on this machine.

    Prefers VRAM when there is a GPU, because that is where ollama will put the weights;
    falls back to free system RAM for CPU-only inference.
    """
    reserve = float((gaming or {}).get("reserve_vram_gb", 0.0)) if mode == "gaming" else 0.0
    if hardware.gpu_vram_gb > 0:
        return max(0.0, hardware.gpu_vram_gb - VRAM_HEADROOM_GB - reserve)
    ram_reserve = float((gaming or {}).get("reserve_ram_gb", 0.0)) if mode == "gaming" else 0.0
    return max(0.0, (hardware.free_ram_gb or hardware.total_ram_gb) - 2.0 - ram_reserve)


@dataclass
class Profile:
    tier: str
    mode: str
    description: str = ""
    tts_engine: str = "kokoro"
    tts_model: str = "kokoro-v1.0"
    tts_device: str = "cpu"
    tts_threads: int = 4
    tts_prefetch: int = 2
    tts_read_options: bool = True
    tts_read_explanations: bool = False
    tutor_enabled: bool = False
    #: Ordered best-first, already filtered to what fits this machine.
    tutor_candidates: list[LlmModel] = field(default_factory=list)
    #: Everything the tier lists, including models too big for this machine.
    tutor_all: list[LlmModel] = field(default_factory=list)
    tutor_max_tokens: int = 700
    usable_gb: float = 0.0
    notes: str = ""

    @property
    def tutor_models(self) -> list[str]:
        """Candidate names, best first — what the rest of the code consumes."""
        return [model.name for model in self.tutor_candidates]

    @property
    def tutor_model(self) -> str:
        """First candidate, or ``auto`` so the client picks from whatever the server has."""
        return self.tutor_candidates[0].name if self.tutor_candidates else "auto"


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_profiles(user_path: Path | None = None) -> dict[str, Any]:
    data = tomllib.loads(DEFAULT_PROFILES.read_text(encoding="utf-8"))
    override_path = user_path or paths.user_profiles_path()
    if override_path and override_path.is_file():
        # A broken user file must never make certdojo unusable.
        with contextlib.suppress(tomllib.TOMLDecodeError):
            data = _merge(data, tomllib.loads(override_path.read_text(encoding="utf-8")))
    return data


def suggest_tier(hardware: Hardware, profiles: dict[str, Any] | None = None) -> str:
    """First matching threshold rule wins; rules are ordered strongest-first in the TOML."""
    data = profiles or load_profiles()
    for rule in data.get("thresholds", []):
        if hardware.gpu_vram_gb < rule.get("min_vram_gb", 0.0):
            continue
        if hardware.physical_cores < rule.get("min_physical_cores", 0):
            continue
        if hardware.total_ram_gb < rule.get("min_ram_gb", 0.0):
            continue
        tier = str(rule.get("tier", "low"))
        if tier in TIERS:
            return tier
    return "low"


def shift_tier(tier: str, delta: int) -> str:
    index = TIERS.index(tier) if tier in TIERS else 0
    return TIERS[max(0, min(len(TIERS) - 1, index + delta))]


class ProfileSelector:
    """Strategy object turning (hardware, tier, mode) into a concrete Profile.

    Swap this out — or edit ``profiles.toml`` — to change every model choice at once.
    """

    def __init__(self, profiles: dict[str, Any] | None = None) -> None:
        self.data = profiles or load_profiles()

    def resolve_tier(self, hardware: Hardware, *, tier: str = "auto", mode: str = "full") -> str:
        base = tier if tier in TIERS else suggest_tier(hardware, self.data)
        if mode == "gaming":
            base = shift_tier(base, int(self.data.get("gaming", {}).get("tier_shift", -1)))
        return base

    def profile(self, hardware: Hardware, *, tier: str = "auto", mode: str = "full") -> Profile:
        resolved = self.resolve_tier(hardware, tier=tier, mode=mode)
        raw = dict(self.data.get("tiers", {}).get(resolved, {}))
        profile = Profile(
            tier=resolved,
            mode=mode,
            description=str(raw.get("description", "")),
            tts_engine=str(raw.get("tts_engine", "kokoro")),
            tts_model=str(raw.get("tts_model", "kokoro-v1.0")),
            tts_device=str(raw.get("tts_device", "cpu")),
            tts_threads=int(raw.get("tts_threads", 4)),
            tts_prefetch=int(raw.get("tts_prefetch", 2)),
            tts_read_options=bool(raw.get("tts_read_options", True)),
            tts_read_explanations=bool(raw.get("tts_read_explanations", False)),
            tutor_enabled=bool(raw.get("tutor_enabled", False)),
            tutor_all=parse_models(raw.get("tutor_models", [])),
            tutor_max_tokens=int(raw.get("tutor_max_tokens", 700)),
            notes=str(raw.get("notes", "")),
        )
        return self._apply_constraints(profile, hardware, mode)

    def _apply_constraints(self, profile: Profile, hardware: Hardware, mode: str) -> Profile:
        gaming = self.data.get("gaming", {})
        cores = hardware.physical_cores or 4

        # Drop models that cannot fit before anything else looks at the list, so a tier can
        # list ambitious options without ever suggesting one this machine cannot load.
        profile.usable_gb = usable_model_gb(hardware, gaming, mode=mode)
        profile.tutor_candidates = [m for m in profile.tutor_all if m.fits(profile.usable_gb)]

        if mode == "gaming":
            reserved = int(gaming.get("reserve_physical_cores", 4))
            budget = max(1, cores - reserved)
            profile.tts_threads = min(profile.tts_threads, budget, int(gaming.get("max_tts_threads", 2)))
            profile.tts_prefetch = min(profile.tts_prefetch, 1)
            if gaming.get("force_cpu_tts", True):
                profile.tts_device = "cpu"
            # In Gaming Mode prefer the smallest thing that still works.
            profile.tutor_candidates.sort(key=lambda m: m.size_gb or 99.0)
        else:
            profile.tts_threads = max(1, min(profile.tts_threads, cores))

        if profile.tts_device == "auto" and not hardware.has_cuda:
            profile.tts_device = "cpu"
        # A tutor we cannot reach is worse than no tutor. A reachable server with nothing
        # pulled is just as useless, so both conditions have to hold.
        if profile.tutor_enabled and not (hardware.llm_endpoint and hardware.llm_models):
            profile.tutor_enabled = False
        return profile

    def pick_tutor_model(self, profile: Profile, available: list[str]) -> str:
        """Best profile candidate the server actually has, else ``auto``."""
        lowered = {m.lower(): m for m in available}
        for candidate in profile.tutor_models:
            for name, original in lowered.items():
                if name.startswith(candidate.lower()) or candidate.lower() in name:
                    return original
        return "auto"

    def to_pull(self, profile: Profile, available: list[str]) -> LlmModel | None:
        """The model to download when the server has nothing usable. None if it already does."""
        if self.pick_tutor_model(profile, available) != "auto":
            return None
        return profile.tutor_candidates[0] if profile.tutor_candidates else None
