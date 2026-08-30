"""Hardware detection.

Runs once on first launch and then only on demand (``certdojo tune --redetect``), because
probing the GPU costs a subprocess and nobody's hardware changes between questions.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field


@dataclass
class Hardware:
    os: str = ""
    arch: str = ""
    cpu_model: str = ""
    physical_cores: int = 0
    logical_cores: int = 0
    total_ram_gb: float = 0.0
    free_ram_gb: float = 0.0
    gpu_vendor: str = ""
    gpu_name: str = ""
    gpu_vram_gb: float = 0.0
    onnx_providers: list[str] = field(default_factory=list)
    llm_endpoint: str = ""
    llm_models: list[str] = field(default_factory=list)

    @property
    def has_gpu(self) -> bool:
        return self.gpu_vram_gb > 0

    @property
    def has_cuda(self) -> bool:
        return "CUDAExecutionProvider" in self.onnx_providers

    def to_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        gpu = f"{self.gpu_name} ({self.gpu_vram_gb:.0f} GB)" if self.has_gpu else "no GPU detected"
        return (
            f"{self.cpu_model or 'unknown CPU'} · {self.physical_cores}C/{self.logical_cores}T · "
            f"{self.total_ram_gb:.0f} GB RAM ({self.free_ram_gb:.0f} free) · {gpu}"
        )


def _cpu_model() -> str:
    system = platform.system()
    try:
        if system == "Linux":
            with open("/proc/cpuinfo", encoding="utf-8", errors="ignore") as handle:
                text = handle.read()
            match = re.search(r"^model name\s*:\s*(.+)$", text, re.MULTILINE)
            if match:
                return match.group(1).strip()
        elif system == "Darwin":
            return subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.strip()
        elif system == "Windows":
            return os.environ.get("PROCESSOR_IDENTIFIER", "")
    except Exception:
        pass
    return platform.processor() or ""


def _cores() -> tuple[int, int]:
    logical = os.cpu_count() or 1
    physical = logical
    try:
        import psutil

        physical = psutil.cpu_count(logical=False) or logical
        logical = psutil.cpu_count(logical=True) or logical
    except ImportError:
        if platform.system() == "Linux":
            try:
                with open("/proc/cpuinfo", encoding="utf-8", errors="ignore") as handle:
                    text = handle.read()
                ids = set(re.findall(r"^core id\s*:\s*(\d+)", text, re.MULTILINE))
                pkgs = set(re.findall(r"^physical id\s*:\s*(\d+)", text, re.MULTILINE))
                if ids:
                    physical = len(ids) * max(1, len(pkgs))
            except OSError:
                pass
    return physical, logical


def _memory_gb() -> tuple[float, float]:
    try:
        import psutil

        vm = psutil.virtual_memory()
        return vm.total / 2**30, vm.available / 2**30
    except ImportError:
        pass
    if platform.system() == "Linux":
        try:
            info = {}
            with open("/proc/meminfo", encoding="utf-8") as handle:
                for line in handle:
                    key, _, value = line.partition(":")
                    info[key] = float(value.strip().split()[0]) * 1024
            total = info.get("MemTotal", 0) / 2**30
            free = info.get("MemAvailable", info.get("MemFree", 0)) / 2**30
            return total, free
        except (OSError, ValueError, IndexError):
            pass
    try:  # portable fallback
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
        return total, total * 0.5
    except (ValueError, AttributeError, OSError):
        return 0.0, 0.0


def _gpu() -> tuple[str, str, float]:
    if shutil.which("nvidia-smi"):
        try:
            out = (
                subprocess.run(
                    ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                .stdout.strip()
                .splitlines()
            )
            if out:
                name, _, mem = out[0].partition(",")
                return "nvidia", name.strip(), float(mem.strip()) / 1024
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if shutil.which("rocm-smi"):
        try:
            raw = subprocess.run(
                ["rocm-smi", "--showmeminfo", "vram", "--json"],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
            data = json.loads(raw)
            for card in data.values():
                for key, value in card.items():
                    if "total" in key.lower():
                        return "amd", "AMD GPU", float(value) / 2**30
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        total, _ = _memory_gb()
        # Apple Silicon shares memory with the GPU; treat roughly two thirds as usable.
        return "apple", "Apple Silicon (unified memory)", round(total * 0.66, 1)
    return "", "", 0.0


def _onnx_providers() -> list[str]:
    try:
        import onnxruntime as ort

        return list(ort.get_available_providers())
    except Exception:
        return []


def probe_llm_endpoint(base_url: str) -> tuple[str, list[str]]:
    """(endpoint, model ids) if an OpenAI-compatible server answers, else ("", []).

    Kept separate from :func:`detect` because it is the one fact worth re-checking every run:
    hardware is stable, a locally running LLM is not.
    """
    try:
        import httpx

        response = httpx.get(f"{base_url.rstrip('/')}/models", timeout=3.0)
        response.raise_for_status()
        # A freshly installed server answers 200 with "data": null. That is up, with nothing
        # pulled — not down. Treat the two cases differently or the tutor can never bootstrap.
        payload = response.json()
    except Exception:
        return "", []
    entries = payload.get("data") or []
    models = sorted(
        str(entry.get("id", "")) for entry in entries if isinstance(entry, dict) and entry.get("id")
    )
    return base_url, models


def detect(*, llm_base_url: str = "http://localhost:11434/v1", probe_llm: bool = True) -> Hardware:
    physical, logical = _cores()
    total, free = _memory_gb()
    vendor, name, vram = _gpu()
    endpoint, models = probe_llm_endpoint(llm_base_url) if probe_llm else ("", [])
    return Hardware(
        os=f"{platform.system()} {platform.release()}",
        arch=platform.machine(),
        cpu_model=_cpu_model(),
        physical_cores=physical,
        logical_cores=logical,
        total_ram_gb=round(total, 1),
        free_ram_gb=round(free, 1),
        gpu_vendor=vendor,
        gpu_name=name,
        gpu_vram_gb=round(vram, 1),
        onnx_providers=_onnx_providers(),
        llm_endpoint=endpoint,
        llm_models=models,
    )
