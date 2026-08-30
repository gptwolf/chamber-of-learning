"""Starting and stopping a local Ollama server.

certdojo only ever kills a process it started itself: the pid is recorded when we spawn the
daemon, and :func:`stop` refuses to touch anything else. If the server was already running —
a systemd unit, or one you launched — the polite lever is :func:`unload`, which frees the
VRAM the model is holding without taking the daemon down for everyone.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from certdojo import paths
from certdojo.tune.detect import probe_llm_endpoint

PID_FILE = "ollama.pid"
LOG_FILE = "ollama.log"

#: True once *this process* has spawned a daemon. The pid file says "some certdojo started
#: this"; that is the right test for `tutor serve --stop`, but the wrong one for tidying up on
#: exit — a server you deliberately left running with `certdojo tutor serve` in another
#: terminal should survive a quiz session ending.
_STARTED_HERE = False

#: Set by the ``./start`` launcher when *it* brought the server up, via a short-lived
#: ``certdojo tutor serve``. That process exits immediately, so the app that follows it would
#: otherwise have no way to know the daemon is its own to clean up.
OWNED_ENV = "CERTDOJO_TUTOR_OWNED"


def started_here() -> bool:
    """Whether this run is responsible for the daemon, directly or via the launcher."""
    return _STARTED_HERE or os.environ.get(OWNED_ENV, "") == "1"


def disown() -> None:
    """Give up responsibility for the daemon without stopping it.

    ``certdojo tutor serve`` exists precisely to leave a server running after the command
    exits, so it must opt out of the exit-time cleanup that every other entry point wants.
    """
    global _STARTED_HERE
    _STARTED_HERE = False
    os.environ.pop(OWNED_ENV, None)


class ServerError(RuntimeError):
    pass


@dataclass
class ServerStatus:
    running: bool
    endpoint: str
    models: list[str]
    binary: str | None
    #: True when this pid was started by certdojo, so we are allowed to stop it.
    owned: bool
    pid: int | None
    gpu: bool | None = None

    @property
    def loaded_model(self) -> str | None:
        return self.models[0] if self.models else None

    def describe(self) -> str:
        if not self.running:
            if self.binary:
                return "stopped (ollama is installed)"
            return "not installed"
        who = "started by certdojo" if self.owned else "already running"
        models = f"{len(self.models)} model(s)" if self.models else "no models pulled"
        return f"running · {who} · {models}"


def _pid_path() -> Path:
    return paths.config_dir() / PID_FILE


def _log_path() -> Path:
    return paths.cache_dir() / LOG_FILE


def _read_pid() -> int | None:
    path = _pid_path()
    if not path.is_file():
        return None
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return pid if _alive(pid) else None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


def _port_busy(base_url: str) -> bool:
    """True when the endpoint's host:port accepts a TCP connection."""
    from urllib.parse import urlparse

    parsed = urlparse(base_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1.0)
        return probe.connect_ex((host, port)) == 0


def binary() -> str | None:
    return os.environ.get("CERTDOJO_OLLAMA_BIN") or shutil.which("ollama")


def status(base_url: str = "http://localhost:11434/v1") -> ServerStatus:
    endpoint, models = probe_llm_endpoint(base_url)
    pid = _read_pid()
    return ServerStatus(
        running=bool(endpoint),
        endpoint=endpoint or base_url,
        models=models,
        binary=binary(),
        owned=pid is not None,
        pid=pid,
    )


def preferred_cpu_only(settings: Any) -> bool:
    """Whether this machine should run the model on the CPU.

    A missing or reserved GPU is a reason to run slower, never a reason to run without a
    tutor: the model still loads, it just loads into system RAM.

    Only two things put the model on the CPU: Gaming Mode, which reserves the card
    deliberately, and a machine with no usable GPU at all. Everything else gets the GPU.

    **The voice device is deliberately not consulted.** It used to be — ``tts_device == "cpu"``
    was read as "the GPU is spoken for" — and it was wrong in the common case: Kokoro is
    perfectly happy on the CPU, and the tuner parks ``CERTDOJO_TTS_DEVICE=cpu`` in ``.env``
    even when voice is switched off entirely. That one line exiled a 14B model to the CPU on a
    machine with 13 GB of idle VRAM: 4.5 tok/s instead of 36-62, so a 250-word lesson took 80
    seconds to appear and read as a hang. Voice and the tutor pick their devices separately.
    """
    if getattr(settings, "mode", "full") == "gaming":
        return True
    try:
        from certdojo.tune.detect import detect

        return not detect(probe_llm=False).has_gpu
    except Exception:  # detection is best-effort; assume a GPU rather than crippling the model
        return False


def start(
    base_url: str = "http://localhost:11434/v1",
    *,
    cpu_only: bool = False,
    num_ctx: int = 0,
    timeout_s: float = 20.0,
) -> ServerStatus:
    """Spawn ``ollama serve`` detached and wait for the API to answer."""
    current = status(base_url)
    if current.running:
        return current
    # Port bound but the API silent usually means a service manager is mid-start. Spawning a
    # second daemon would just fail with "address already in use", so wait for the first one.
    if _port_busy(base_url):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            current = status(base_url)
            if current.running:
                return current
            time.sleep(0.5)
        raise ServerError(
            f"something is already listening on {base_url} but not answering — "
            "check `systemctl status ollama`"
        )
    exe = binary()
    if not exe:
        raise ServerError("ollama is not installed — see https://ollama.com/download")

    env = dict(os.environ)
    if num_ctx > 0:
        # The OpenAI-compatible shim silently drops `options.num_ctx` from a request — verified
        # on 0.33.2: `ollama ps` still reported CONTEXT 4096 afterwards. The daemon-level
        # variable is the only lever that takes effect for /v1 traffic.
        env["OLLAMA_CONTEXT_LENGTH"] = str(num_ctx)
    if cpu_only:
        # OLLAMA_LLM_LIBRARY is the only one of these ollama actually honours, and it is the
        # one that works: the server then reports `inference compute id=cpu library=cpu` and
        # `ollama ps` shows 100% CPU.
        #
        # The two obvious alternatives do not work, verified on ollama 0.33.2:
        #   OLLAMA_NUM_GPU      is not a server variable at all — it is absent from
        #                       `ollama serve --help`; num_gpu is a per-request model option.
        #   CUDA_VISIBLE_DEVICES  ollama runs its own `ollama gpu-discover` pass that finds
        #                       the card regardless, with the variable set to "" or to "-1".
        # Both were set here before and the model still loaded 78% onto the GPU.
        env["OLLAMA_LLM_LIBRARY"] = "cpu"
        # Kept as belt and braces: harmless, and they do take effect on builds that leave
        # discovery to the CUDA/ROCm runtime.
        env["CUDA_VISIBLE_DEVICES"] = "-1"
        env["HIP_VISIBLE_DEVICES"] = "-1"

    log = _log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        with log.open("ab") as handle:
            process = subprocess.Popen(
                [exe, "serve"],
                stdout=handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=env,
            )
    except OSError as exc:
        raise ServerError(f"cannot start ollama: {exc}") from exc

    global _STARTED_HERE
    _STARTED_HERE = True
    _pid_path().parent.mkdir(parents=True, exist_ok=True)
    _pid_path().write_text(str(process.pid), encoding="utf-8")

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        current = status(base_url)
        if current.running:
            current.gpu = not cpu_only
            return current
        if process.poll() is not None:
            raise ServerError(f"ollama exited immediately — see {log}")
        time.sleep(0.4)
    raise ServerError(f"ollama did not answer within {timeout_s:.0f}s — see {log}")


def stop(base_url: str = "http://localhost:11434/v1", *, timeout_s: float = 10.0) -> str:
    """Stop the server, but only if certdojo started it."""
    pid = _read_pid()
    if pid is None:
        current = status(base_url)
        if current.running:
            return (
                "that server was not started by certdojo, so it is left alone. "
                "Use 'unload' to free the VRAM, or stop it however you started it."
            )
        return "no server running"

    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except (OSError, ProcessLookupError):
        # No process group (or already gone) — fall back to the bare pid.
        with contextlib.suppress(OSError, ProcessLookupError):
            os.kill(pid, signal.SIGTERM)

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and _alive(pid):
        time.sleep(0.2)
    if _alive(pid):
        with contextlib.suppress(OSError, ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    _pid_path().unlink(missing_ok=True)
    return "stopped"


def stop_if_ours(base_url: str = "http://localhost:11434/v1") -> str | None:
    """Shut down a daemon *this process* started. Returns None when there is nothing to do.

    Called when the app exits, so the next launch starts from a clean slate. That matters
    because the GPU/CPU choice is baked into the daemon's environment at spawn time: a server
    left running from a GPU session would be silently reused by the next ``--nogpu`` run, and
    the flag would appear not to work.

    Deliberately narrower than :func:`stop`, which goes by the pid file alone. A server you
    started on purpose with ``certdojo tutor serve`` is yours, and quitting a quiz should not
    take it down.
    """
    global _STARTED_HERE
    if not started_here():
        return None
    _STARTED_HERE = False
    os.environ.pop(OWNED_ENV, None)
    with contextlib.suppress(Exception):  # exiting must never fail because cleanup did
        return stop(base_url)
    return None


def unload(model: str) -> str:
    """Evict a model from memory without stopping the daemon — the way to reclaim VRAM."""
    exe = binary()
    if not exe:
        raise ServerError("ollama is not installed")
    try:
        result = subprocess.run([exe, "stop", model], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ServerError(f"could not unload {model}: {exc}") from exc
    if result.returncode != 0:
        raise ServerError((result.stderr or result.stdout).strip() or f"could not unload {model}")
    return f"unloaded {model} — VRAM released"


@dataclass
class PullProgress:
    status: str
    completed: int = 0
    total: int = 0

    @property
    def fraction(self) -> float:
        return self.completed / self.total if self.total else 0.0

    @property
    def done(self) -> bool:
        return self.status.lower() in {"success", "done"}


def native_url(base_url: str) -> str:
    """Ollama's own API lives at the root; our config points at the /v1 shim."""
    return base_url.rstrip("/").removesuffix("/v1")


def pull_stream(model: str, base_url: str = "http://localhost:11434/v1") -> Iterator[PullProgress]:
    """Download a model, yielding progress as it goes.

    Uses ollama's own streaming API rather than shelling out, so one generator drives both
    the CLI progress bar and the TUI download screen.
    """
    import httpx

    url = f"{native_url(base_url)}/api/pull"
    try:
        with httpx.stream(
            "POST",
            url,
            json={"model": model, "stream": True},
            timeout=httpx.Timeout(None, connect=15.0),
        ) as response:
            if response.status_code == 404:
                raise ServerError(f"{model} is not in the ollama library")
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if payload.get("error"):
                    raise ServerError(str(payload["error"]))
                yield PullProgress(
                    status=str(payload.get("status", "")),
                    completed=int(payload.get("completed", 0) or 0),
                    total=int(payload.get("total", 0) or 0),
                )
    except httpx.HTTPError as exc:
        raise ServerError(f"pull failed: {exc}") from exc
