"""Persisted tuner decision.

Detection runs once. After that the tier and mode live in ``~/.config/certdojo/hardware.toml``
and are simply read, so startup costs nothing. ``certdojo tune --redetect`` refreshes it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

try:  # py311+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - py310
    import tomli as tomllib  # type: ignore[no-redef]

from certdojo import paths
from certdojo.tune.detect import Hardware


@dataclass
class HardwareState:
    tier: str = "auto"
    mode: str = "full"
    #: True when the user chose the tier by hand — auto-detection must not overwrite it.
    manual: bool = False
    detected_at: str = ""
    hardware: dict = field(default_factory=dict)
    benchmark: dict = field(default_factory=dict)

    @property
    def hw(self) -> Hardware:
        return Hardware(**{k: v for k, v in self.hardware.items() if k in Hardware.__annotations__})


def state_path() -> Path:
    return paths.hardware_state_path()


def load_state(path: Path | None = None) -> HardwareState | None:
    target = path or state_path()
    if not target.is_file():
        return None
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return HardwareState(
        tier=str(data.get("tier", "auto")),
        mode=str(data.get("mode", "full")),
        manual=bool(data.get("manual", False)),
        detected_at=str(data.get("detected_at", "")),
        hardware=dict(data.get("hardware", {})),
        benchmark=dict(data.get("benchmark", {})),
    )


def save_state(state: HardwareState, path: Path | None = None) -> Path:
    target = path or state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    state.detected_at = state.detected_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    target.write_text(_dump(asdict(state)), encoding="utf-8")
    return target


def _dump(data: dict) -> str:
    """Tiny TOML writer — enough for the flat/one-level structure we store."""
    lines = ["# Written by `certdojo tune`. Edit freely, or re-run the command.", ""]
    for key, value in data.items():
        if isinstance(value, dict):
            continue
        lines.append(f"{key} = {_value(value)}")
    for key, value in data.items():
        if not isinstance(value, dict) or not value:
            continue
        lines.extend(["", f"[{key}]"])
        for sub, subvalue in value.items():
            if subvalue is None or isinstance(subvalue, dict):
                continue
            lines.append(f"{sub} = {_value(subvalue)}")
    return "\n".join(lines) + "\n"


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
