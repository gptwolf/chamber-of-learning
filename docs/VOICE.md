# Voice

Voice is **off by default** and entirely optional — certdojo is a complete quiz tool with no
audio installed at all.

## Quick start

```bash
uv tool install "certdojo[voice]"     # kokoro-onnx + onnxruntime + sounddevice
certdojo models pull kokoro-v1.0      # ~350 MB, Apache-2.0
certdojo listen --count 10            # hands-free session
certdojo practice --voice             # or narrate a normal session
```

`certdojo doctor` tells you exactly which engines work and what is missing.

## How it stays responsive

Kokoro synthesizes faster than realtime, but not instantly, and a half-second pause before
every question would be intolerable. Two mechanisms hide it:

1. **Prefetch.** While question *n* is on screen, question *n+1* is synthesized on a
   background worker. By the time you press a key, its audio already exists.
2. **Disk cache.** Every clip is stored under `~/.cache/certdojo/audio/`, keyed by
   `sha256(engine + voice + speed + text)`. Repeats, replays and re-runs are instant.
   `certdojo models cache` shows the size; `--clear` empties it.

Measured on a 16-core desktop CPU: 2.87 s of compute for 17.8 s of audio — RTF 0.16, about
6x realtime. A Raspberry Pi will be far slower; use `kokoro-v1.0-int8` or the Piper voice.

## Choosing an engine

```bash
export CERTDOJO_TTS_ENGINE=kokoro     # auto|kokoro|sherpa|piper|chatterbox|http|system
certdojo models list                  # catalogue + what works here
certdojo models voices                # voices the current engine offers
```

`auto` tries kokoro → sherpa → http → system and uses the first that is ready.

### kokoro (default)

Apache-2.0 weights and code, 54 voices, good quality. Uses `onnxruntime`, so it picks up the
CUDA execution provider automatically when one is available.

```bash
CERTDOJO_TTS_VOICE=af_heart CERTDOJO_TTS_SPEED=1.15 certdojo listen
```

### sherpa

`pip install sherpa-onnx`, then `certdojo models pull sherpa-kokoro-multi-v1.0`. The bundles
carry their own lexicons and phoneme data, so **no `espeak-ng` system package is needed** —
usually the smoothest path on Windows or a locked-down machine. It also hosts the Piper voice
bundle (`sherpa-piper-en-us-amy`, ~64 MB, extremely fast) without any GPL code.

### piper

Piper relicensed from MIT to GPL-3.0 at v1.3.0. certdojo is MIT, so it treats Piper as an
external tool: it shells out to a binary you installed, exactly as a shell script would, and
never imports, links against or ships any Piper code.

```bash
export CERTDOJO_PIPER_BIN=/usr/bin/piper
export CERTDOJO_PIPER_VOICE=~/voices/en_US-amy-medium.onnx
CERTDOJO_TTS_ENGINE=piper certdojo listen
```

### chatterbox (GPU)

MIT, higher fidelity, wants roughly 8 GB of VRAM and a working PyTorch install. Not a
declared dependency: `pip install chatterbox-tts` yourself, then set
`CERTDOJO_TTS_ENGINE=chatterbox`.

### http

Any OpenAI-compatible `/v1/audio/speech` server — Kokoro-FastAPI, speaches, openedai-speech.

```bash
export CERTDOJO_TTS_ENGINE=http
export CERTDOJO_TTS_HTTP_URL=http://localhost:8880/v1/audio/speech
```

### system

`espeak-ng`, macOS `say`, or Windows SAPI. Robotic, but needs no download and always works.

## GPU

```bash
uv tool install "certdojo[voice-gpu]"   # onnxruntime-gpu instead of onnxruntime
export CERTDOJO_TTS_DEVICE=cuda
```

**Never install `onnxruntime` and `onnxruntime-gpu` in the same environment** — they conflict
and the resulting failure is confusing. ONNX Runtime ≥1.27 GPU wheels are built against CUDA
13 by default; older ones use CUDA 12.8. `CERTDOJO_TTS_DEVICE=auto` uses CUDA only when the
provider is genuinely present, and `certdojo tune` reports which providers it found.

For a 12–16 GB card, Kokoro on CUDA is more than fast enough and leaves the GPU almost free;
Chatterbox is the reason to spend real VRAM.

## Audio output

Playback prefers `sounddevice`; without it certdojo falls back to `paplay`, `aplay`,
`afplay`, `ffplay` or `play`. `certdojo doctor` prints which backend is in use. If it says
`none`, install `sounddevice` or any of those players.

## Relevant settings

| Variable | Meaning |
|---|---|
| `CERTDOJO_TTS_ENABLED` | Master switch (`--voice` overrides per session) |
| `CERTDOJO_TTS_ENGINE` | `auto` or an engine name |
| `CERTDOJO_TTS_MODEL` | Model id from `certdojo models list` |
| `CERTDOJO_TTS_VOICE` | Voice name; blank uses the model default |
| `CERTDOJO_TTS_SPEED` | 1.0 is normal; 1.2–1.4 is a common review speed |
| `CERTDOJO_TTS_DEVICE` | `auto`, `cpu` or `cuda` |
| `CERTDOJO_TTS_THREADS` | ONNX intra-op threads; the tuner sets this per tier |
| `CERTDOJO_TTS_PREFETCH` | How many questions ahead to synthesize |
| `CERTDOJO_TTS_READ_OPTIONS` | Read the options aloud as well as the stem |
| `CERTDOJO_TTS_READ_EXPLANATIONS` | Read the explanation after each answer |
