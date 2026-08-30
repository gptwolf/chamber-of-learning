# Hardware tuning

The point of the tuner is that a stranger with unknown hardware can run one command and get
sensible model choices, and that those choices are **data, not code** — so they stay current
as better models ship.

## What happens

```bash
certdojo tune
```

1. **Detect** — physical/logical cores, total and free RAM, GPU vendor + VRAM (`nvidia-smi`,
   `rocm-smi`, Apple unified memory), OS, `onnxruntime.get_available_providers()`, and
   whether an OpenAI-compatible LLM server answers.
2. **Suggest a tier** — `low`, `mid` or `high`, by the first matching rule in
   `[[thresholds]]`.
3. **Apply the mode** — `full` or `gaming`.
4. **Optionally benchmark** (`--bench`) — synthesize one fixed sentence, measure the real-time
   factor, and time the first tokens from the LLM.
5. **Write `.env`** — showing a diff first, preserving any keys it does not manage.
6. **Save the decision** to `~/.config/certdojo/hardware.toml`.

Detection does not run again on later launches. Use `--redetect` after a hardware change.

## Tiers

| Tier | Triggered by | Voice | Tutor |
|---|---|---|---|
| `low` | anything smaller | Kokoro int8 on CPU, 2 threads | off by default |
| `mid` | ≥6 cores + ≥12 GB RAM, or ≥6 GB VRAM | Kokoro on CPU, 4 threads | 4B-class |
| `high` | ≥12 cores + ≥32 GB RAM, or ≥12 GB VRAM | Kokoro on CUDA where available, 8 threads | 8–20B-class |

## Gaming Mode

`certdojo tune --mode gaming` assumes a game (or any heavy process) already owns the machine.
It:

- drops exactly one tier below what Full Mode would choose (`high` → `mid`, `mid` → `low`);
- reserves 4 physical cores, 8 GB RAM and 6 GB VRAM;
- caps TTS threads at 2 and prefetch at 1;
- forces CPU inference so nothing competes for the GPU.

On a 16-core / 64 GB / 16 GB-VRAM desktop, Full Mode picks `high` and Gaming Mode picks `mid`.

## Overriding

```bash
certdojo tune --tier high        # manual; auto-detection will not overwrite it
certdojo tune --mode gaming
certdojo tune --redetect
certdojo tune show               # what is saved and where it came from
certdojo tune profiles           # the tier → model table
```

Manual choices are recorded with `manual = true` and survive later runs.

## Changing which models a tier uses

Never edit Python for this. Copy the shipped defaults and edit them:

```bash
cp "$(python -c 'import certdojo.tune, pathlib; print(pathlib.Path(certdojo.tune.__file__).parent / "profiles.toml")')" \
   ~/.config/certdojo/profiles.toml
```

Your file is merged **over** the defaults key by key, so you can override one value:

```toml
[tiers.high]
tts_model = "some-better-model-2027"
tutor_models = ["whatever-is-best-now:12b", "qwen3:14b"]
```

`ProfileSelector` reads this; nothing in the codebase branches on model names. The test suite
asserts that editing `profiles.toml` changes the resolved model with no code change.

To add a downloadable voice, add an entry to `src/certdojo/modelhub/registry.py` — a dict of
URLs, size, licence and an approximate real-time factor — and reference its id from a tier.

## Reading the benchmark

`--bench` reports RTF: seconds of compute per second of audio.

- **RTF 0.16** ≈ 6x realtime. Prefetch hides it completely.
- **RTF 0.5** ≈ 2x realtime. Still fine.
- **RTF > 0.9** — slower than speech. certdojo warns and suggests a smaller model or a lower
  tier.

## What ends up in `.env`

`.env.example` documents every key. The tuner writes the hardware-dependent subset:
`CERTDOJO_TIER`, `CERTDOJO_MODE`, the `CERTDOJO_TTS_*` group and the `CERTDOJO_TUTOR_*` group.
Real environment variables always win over the file, so
`CERTDOJO_TTS_ENGINE=system certdojo listen` overrides it for one run.
