# certdojo

**Terminal trainer for AWS certification exams — it teaches, then it tests.** Guided lessons
over 27 study topics, multiple-choice practice, full-length timed mock exams, spaced
repetition, and a study plan that picks your next topic from what you keep getting wrong.
Plus a local LLM tutor with seven teaching modes and **optional** local neural text-to-speech.
Everything runs on your machine: no account, no telemetry, no cloud service. MIT licensed.

Ships with **1,561 unique CLF-C02 questions** from three MIT-licensed banks and 220 KB of
MIT-licensed study notes — the notes are what Learn mode teaches from and what keeps the
tutor grounded.

The tutor runs locally and is on by default. With no usable GPU it runs on the CPU; with no
model at all, every quiz mode still works and lessons fall back to the notes verbatim.

```
┌ CLF-C02 · practice · Security and Compliance ─ 7/20 ─ answered 6 ─ ⏱ 12:04 ┐
│                                                                            │
│  Under the shared responsibility model, which task belongs to the          │
│  customer for an Amazon EC2 workload?                                      │
│                                                                            │
│  ○ A. Replacing failed physical disks                                      │
│  ● B. Patching the guest operating system                                  │
│  ○ C. Securing the hypervisor                                              │
│  ○ D. Maintaining data-centre access controls                              │
│                                                                            │
└ press a/b/c/d to answer · enter to skip · ? hint ──────────────────────────┘
```

## Install and run

One command. It creates the virtualenv, installs certdojo, detects your hardware, brings up
a local LLM if it reasonably can, and opens the menu:

```bash
./start
```

| Flag | Effect |
|---|---|
| `./start` | install if needed, start the tutor LLM, open the menu |
| `./start --voice` | also install the voice stack and fetch the voice model |
| `./start --nogpu` | keep voice **and** the LLM on the CPU, leaving the GPU free |
| `./start --gaming` | Gaming Mode: one tier down, reserved cores/RAM/VRAM, CPU only |
| `./start --keep-llm` | leave the LLM running on exit (keeps the model warm) |
| `./start --no-llm` | skip the tutor entirely (fastest start) |
| `./start --no-pull` | never download a tutor model, even if none is installed |
| `./start --llm-model=NAME` | use a specific model instead of the tier's pick |
| `./start --yes` | answer yes to the install/download prompts |
| `./start --update` | reinstall dependencies first |
| `./start exam` | pass any certdojo command straight through, skipping the menu |

The LLM step never installs anything without asking and never blocks: no server and no
`ollama` means it prints one line and starts with the tutor off. If `ollama` is installed but
stopped, `./start` starts it in the background and waits for it.

Prefer a normal install?

```bash
uv tool install certdojo          # or: pipx install certdojo
certdojo                          # bare command opens the same menu
```

Optional extras — install only what you want:

```bash
uv tool install "certdojo[voice]"         # local neural TTS on CPU (Kokoro)
uv tool install "certdojo[voice-gpu]"     # same, with the CUDA execution provider
uv tool install "certdojo[voice-sherpa]"  # alternative runtime, no espeak-ng needed
uv tool install "certdojo[tune]"          # richer hardware probing for the tuner
```

## Use

| Command | What it does |
|---|---|
| `certdojo` / `certdojo start` | Open the menu — learn, practice, exam, review, stats, settings |
| `certdojo learn list` | The 27 study topics, with your accuracy on each |
| `certdojo learn read <topic>` | Print a topic's study notes. No model involved |
| `certdojo learn teach <topic>` | Have the tutor teach it (`--mode guide` to be asked instead) |
| `certdojo plan` | What to study next, weakest first (`--rebuild` to re-score) |
| `certdojo practice` | Study with immediate feedback and explanations |
| `certdojo exam` | 65 questions, 90 minutes, domain-weighted, scored 100–1000 |
| `certdojo review` | Re-drill what you missed (`--flagged`, `--due` for spaced repetition) |
| `certdojo drill` | Rapid-fire recall, explanations batched at the end |
| `certdojo listen` | Hands-free: questions read aloud, answered by keypress |
| `certdojo stats` | Accuracy per domain, coverage, readiness estimate |
| `certdojo tune` | Detect your hardware, pick a tier, write `.env` |
| `certdojo doctor` | One screen showing what works and what to install |
| `certdojo bank` | List, validate and import question banks |
| `certdojo models` | Download, verify and remove TTS voices |
| `certdojo tutor` | Ask the LLM, manage the server, pull models, search the notes |

Useful flags: `--domain 2` (filter by exam domain), `--tag s3`, `--search "shared
responsibility"`, `--count 30`, `--seed 42` (reproduce an exact session), `--plain` (skip
the full-screen UI), `--voice`, `--tutor`.

**Exam mode** mirrors the real blueprint: 65 questions apportioned 24 / 30 / 34 / 12 % across
the four CLF-C02 domains by largest remainder, 90-minute clock, scaled score with the pass
mark at 700. Multi-response items are scored all-or-nothing, as AWS scores them.

**Shuffling** is two-layered and seeded: question order and option order both shuffle, with
answer keys remapped so grading stays correct. `--seed 42` reproduces a session byte for byte.
Questions whose options reference each other ("All of the above") are detected and pinned.

## Voice (optional, off by default)

```bash
certdojo models pull kokoro-v1.0     # ~350 MB, Apache-2.0 weights
certdojo listen --count 10
```

Engines are pluggable and chosen with `CERTDOJO_TTS_ENGINE`:

| Engine | Runs on | Licence | Notes |
|---|---|---|---|
| `kokoro` | CPU / CUDA | Apache-2.0 | **Default.** 54 voices. ~6x realtime on a 16-core desktop |
| `sherpa` | CPU | Apache-2.0 runtime | Self-contained bundles; no `espeak-ng` install needed |
| `piper` | CPU | GPL-3.0 | External binary only — never bundled or linked |
| `chatterbox` | GPU | MIT | Higher fidelity, wants ~8 GB VRAM |
| `http` | anywhere | — | Any OpenAI-compatible `/v1/audio/speech` server |
| `system` | CPU | varies | `espeak-ng` / `say` / SAPI. Robotic, zero download |

Latency is hidden by prefetching: while you read question *n*, question *n+1* is already
being synthesized into an on-disk cache. See [docs/VOICE.md](docs/VOICE.md).

## Learn

Practice tests assume you already know the material. Learn mode is for when you do not.

Press `l` on the menu for 27 topics grouped by exam domain, each one backed by the study notes
that ship with certdojo. Pick one and you can **read** it (instant, no model), **take the
lesson** — the tutor teaches it, then asks five questions drawn from that same topic, hands
your specific mistake back to the tutor when you miss one, and schedules everything through
FSRS — or just **practise** it.

Press `n` for your plan: an ordered checklist of what to study next. With no history it is
simply the curriculum, foundations first. Once you have attempted anything it re-orders by
`domain weight × how wrong you are × how little you have seen`, and the tutor can be asked to
re-order it further. Rebuilding keeps your ticks.

```bash
certdojo learn list                    # the topics, with your accuracy on each
certdojo learn teach iam               # the tutor teaches it
certdojo learn teach iam --mode guide  # ...Socratically instead — it asks, you answer
certdojo plan                          # what to study next
```

See [docs/LEARN.md](docs/LEARN.md).

## Tutor (on by default)

Points at any OpenAI-compatible endpoint — Ollama by default, or llama.cpp, vLLM, LM Studio.
`./start` brings the server up for you, and so does certdojo itself when nothing is answering:
no usable GPU means the model runs on the CPU, not that the tutor turns itself off. The menu's
**Settings** screen starts and stops it, frees VRAM without killing the daemon, and flips
voice between GPU and CPU. `CERTDOJO_TUTOR_ENABLED=false` opts out.

Press `?` in a session to open the tutor pane beside the question — **Hint · Explain · Why? ·
Simpler · Quiz me**, switchable mid-conversation without losing the thread, with a box to type
follow-ups. Menu → **Ask the tutor** (`s`) is the same thing with no question attached.

Every answer is grounded in the question, the answer key, the bank's own explanation and the
top matching passages from the bundled notes, and the prompt forbids inventing services.
**The tutor never grades** — scoring is always deterministic from the answer key. If the
server is down, sessions carry on with the static explanations.
See [docs/TUTOR.md](docs/TUTOR.md).

## Hardware tuner

```bash
certdojo tune                  # detect, choose a tier, write .env
certdojo tune --mode gaming    # leave headroom for a game running alongside
certdojo tune --tier low       # manual override
certdojo tune --redetect       # re-probe after a hardware change
certdojo tune --bench          # time TTS and the LLM before deciding
```

Detection runs once and is cached in `~/.config/certdojo/hardware.toml`. It reads core count,
total and free RAM, GPU and VRAM, ONNX Runtime providers, and whether an LLM server answers,
then picks a tier — `low`, `mid` or `high`. **Gaming Mode** assumes something heavy already
owns the machine: it reserves cores, RAM and VRAM, forces CPU inference, and drops exactly
one tier.

**Tier → model mapping lives in `profiles.toml`, not in code.** Adopting a better model is a
config edit; drop your own file at `~/.config/certdojo/profiles.toml` and it is merged over
the defaults. See [docs/TUNING.md](docs/TUNING.md).

## Question banks and licensing

certdojo ships only content whose licence permits redistribution, and says so per question:

| Bank | Questions | Licence | Shipped? |
|---|---|---|---|
| `certdojo-seed` | 40 | MIT (first-party) | yes |
| `cloudcertprep` | 1,050 | MIT | yes |
| `kananinirav` | 1,142 | MIT | yes |
| `ditectrev` | ~1,000 | **no upstream licence** | no — `certdojo bank add ditectrev` |

`certdojo bank sources` shows the same table with the reasoning. Anything not redistributable
is importer-only: fetched to your machine, on your request, never re-published by us.
See [docs/CONTENT.md](docs/CONTENT.md).

## Privacy

Everything runs locally. The only network traffic certdojo ever makes is: downloading a TTS
model when you ask it to, importing a bank when you ask it to, and talking to the LLM endpoint
you configured. There is no analytics, no account, and no phone-home.

## Development

```bash
uv venv --python 3.13 && uv pip install -e ".[dev,voice,tune]"
uv run pytest              # 160 tests, no network, no audio device, no model downloads
uv run ruff check src tests tools
uv run mypy
uv run python tools/vendor_banks.py clf-c02 --notes   # refresh the bundled banks
```

Contributions welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for the question schema.
Adding another certification is mostly a `CertSpec` plus a bank.

## Licence

MIT — see [LICENSE](LICENSE). Third-party content and model licences are catalogued in
[NOTICE.md](NOTICE.md).
