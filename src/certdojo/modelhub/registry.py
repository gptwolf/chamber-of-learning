"""Catalogue of downloadable TTS assets.

Nothing here ships inside the wheel: these are URLs plus enough metadata for the tuner to
reason about size, speed and licence before pulling 100 to 350 MB onto someone's disk.

Adding a model is a dict entry. That is deliberate: the tier profiles in
``tune/profiles.toml`` refer to models by id, so a better model can be adopted without
touching any code path.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Asset:
    filename: str
    url: str
    #: sha256 recorded on first successful download when unknown up front.
    sha256: str | None = None
    #: Untar into the model directory instead of storing the archive.
    extract: bool = False


@dataclass(frozen=True)
class ModelSpec:
    id: str
    engine: str
    title: str
    license: str
    #: Approximate on-disk size in megabytes, for the "this will download X MB" prompt.
    size_mb: int
    #: Rough real-time factor on a modern desktop CPU core set (lower is faster).
    cpu_rtf: float
    gpu: bool
    assets: tuple[Asset, ...]
    default_voice: str = ""
    notes: str = ""
    #: Extra warning shown before download when the licence restricts use.
    license_notice: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)


MODELS: dict[str, ModelSpec] = {
    "kokoro-v1.0": ModelSpec(
        id="kokoro-v1.0",
        engine="kokoro",
        title="Kokoro-82M v1.0 (ONNX)",
        license="Apache-2.0",
        size_mb=326,
        cpu_rtf=0.48,
        gpu=True,
        default_voice="af_heart",
        notes="54 voices, en/es/fr/hi/it/ja/pt/zh. Balanced quality and CPU cost.",
        assets=(
            Asset(
                filename="kokoro-v1.0.onnx",
                url="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
            ),
            Asset(
                filename="voices-v1.0.bin",
                url="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
            ),
        ),
        tags=("cpu", "gpu", "balanced", "default"),
    ),
    "kokoro-v1.0-int8": ModelSpec(
        id="kokoro-v1.0-int8",
        engine="kokoro",
        title="Kokoro-82M v1.0 (ONNX, int8 quantized)",
        license="Apache-2.0",
        size_mb=92,
        cpu_rtf=0.35,
        gpu=False,
        default_voice="af_heart",
        notes="Quantized Kokoro: a third of the size, slightly rougher audio. Good low-tier default.",
        assets=(
            Asset(
                filename="kokoro-v1.0.int8.onnx",
                url="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx",
            ),
            Asset(
                filename="voices-v1.0.bin",
                url="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
            ),
        ),
        tags=("cpu", "small"),
    ),
    "sherpa-kokoro-multi-v1.0": ModelSpec(
        id="sherpa-kokoro-multi-v1.0",
        engine="sherpa",
        title="Kokoro v1.0 multi-language (sherpa-onnx bundle)",
        license="Apache-2.0",
        size_mb=340,
        cpu_rtf=0.50,
        gpu=False,
        default_voice="0",
        notes="Self-contained bundle: no espeak-ng install needed, lexicons included.",
        assets=(
            Asset(
                filename="kokoro-multi-lang-v1_0.tar.bz2",
                url="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_0.tar.bz2",
                extract=True,
            ),
        ),
        tags=("cpu", "no-espeak"),
    ),
    "sherpa-piper-en-us-amy": ModelSpec(
        id="sherpa-piper-en-us-amy",
        engine="sherpa",
        title="Piper en_US amy (medium, sherpa-onnx bundle)",
        license="MIT model weights (Piper voice); runtime Apache-2.0",
        size_mb=64,
        cpu_rtf=0.12,
        gpu=False,
        default_voice="0",
        notes="Tiny and very fast. Lower fidelity than Kokoro; ideal for low-tier or Gaming Mode.",
        assets=(
            Asset(
                filename="vits-piper-en_US-amy-medium.tar.bz2",
                url="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_US-amy-medium.tar.bz2",
                extract=True,
            ),
        ),
        tags=("cpu", "fast", "small"),
    ),
    "sherpa-supertonic": ModelSpec(
        id="sherpa-supertonic",
        engine="sherpa",
        title="Supertonic (int8, sherpa-onnx bundle)",
        license="MIT code / OpenRAIL-M weights",
        size_mb=180,
        cpu_rtf=0.13,
        gpu=False,
        default_voice="0",
        license_notice=(
            "Supertonic weights are OpenRAIL-M: commercial use is allowed but carries "
            "use-based restrictions (no impersonation, no harm) and an attribution "
            "requirement. Read the licence before shipping anything built on it."
        ),
        notes="Fastest CPU option measured — roughly 8x realtime.",
        assets=tuple(
            Asset(
                filename=name,
                url=f"https://huggingface.co/csukuangfj2/sherpa-onnx-supertonic-tts-int8-2026-03-06/resolve/main/{name}",
            )
            for name in (
                "text_encoder.int8.onnx",
                "duration_predictor.int8.onnx",
                "vector_estimator.int8.onnx",
                "vocoder.int8.onnx",
                "unicode_indexer.bin",
                "voice.bin",
                "tts.json",
                "LICENSE",
            )
        ),
        tags=("cpu", "fastest"),
    ),
}


def get_model(model_id: str) -> ModelSpec:
    try:
        return MODELS[model_id]
    except KeyError:
        raise KeyError(f"unknown model {model_id!r}; known: {', '.join(sorted(MODELS))}") from None


def models_for_engine(engine: str) -> list[ModelSpec]:
    return [m for m in MODELS.values() if m.engine == engine]
