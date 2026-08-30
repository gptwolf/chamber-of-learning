# Tutor

**On by default, and deliberately narrow: the tutor explains, it never grades.** Scoring is
always deterministic from the answer key, so a hallucinating model cannot change your score.
That guarantee is precisely why the tutor can be trusted with a bigger job than it used to
have — see [LEARN.md](LEARN.md).

The tutor used to be opt-in, on the theory that certdojo should work with nothing installed.
It still does — every quiz mode runs with no model at all — but Learn mode *teaches*, and
teaching needs a model. So the default flipped:

- `CERTDOJO_TUTOR_ENABLED` defaults to **true**.
- If nothing answers at the endpoint, certdojo starts the local server itself rather than
  quietly turning the feature off.
- **No usable GPU is a reason to run slower, not a reason to run without a tutor.** The model
  loads into system RAM instead. Gaming Mode, `--nogpu`, or a machine with no card all take
  the same path: `preferred_cpu_only()` in `tutor/server.py` decides, and `profiles.toml`
  already sizes candidate models against free RAM when there is no VRAM to size against.
  CPU mode is forced with `OLLAMA_LLM_LIBRARY=cpu` — see below for why that specific variable.
- Set `CERTDOJO_TUTOR_ENABLED=false` to opt out entirely.

### Only three things put the model on the CPU

Gaming Mode, `--nogpu`, and a machine with no usable GPU. **The voice device is not one of
them**, and used to be: `preferred_cpu_only()` read `tts_device == "cpu"` as "the GPU is
spoken for". It is not — Kokoro runs happily on the CPU, and the tuner writes
`CERTDOJO_TTS_DEVICE=cpu` into `.env` even when voice is switched off entirely. Measured cost
of that one line, on a 16 GB card sitting idle:

| | qwen3:14b |
|---|---|
| exiled to the CPU by the voice setting | 4.5 tok/s — ~80 s before a 250-word lesson appeared |
| on the GPU where it belonged | 36–62 tok/s |

It did not look like a slow tutor. It looked like a hung one. Voice and the tutor choose their
devices independently now, and `tests/test_llm_server.py` pins that they do.

### Context window

Ollama defaults to **4096 tokens**, and certdojo sends more than that: a topic's notes run to
roughly 1250 tokens before the system prompt, the answer key and up to twelve conversation
turns are added. Past the window the server silently drops the oldest messages — which is the
grounding block — and an ungrounded tutor is exactly the one that invents AWS services.

`CERTDOJO_TUTOR_NUM_CTX` (default 8192) is applied as `OLLAMA_CONTEXT_LENGTH` on the daemon
certdojo spawns. It has to be set there: the OpenAI-compatible shim **silently ignores a
per-request `options.num_ctx`** — verified on 0.33.2, where `ollama ps` still reported
`CONTEXT 4096` afterwards.

Size it to your card and confirm with `ollama ps`; the `PROCESSOR` column must still say
`100% GPU`. On a 16 GB card with qwen3:14b, 16384 gives 11 GB fully resident, and 24576 spills
back onto the CPU — which costs far more than the extra context is worth.

### Reasoning models

qwen3 and friends emit a private scratchpad before answering, and they do it two different
ways: Ollama returns it in a sibling `reasoning_content` field, while llama.cpp and vLLM inline
it as `<think>…</think>`. certdojo handles both — the thinking is kept out of the transcript
and out of the conversation history, but it drives the pane's `thinking… (n chars)` counter so
a model that is working never looks like a model that has died. Measured on a real qwen3:14b:
up to 2,078 characters of reasoning before the first word of the answer.

### `--nogpu` only reaches a server certdojo starts

CPU-only mode works by setting `OLLAMA_LLM_LIBRARY=cpu` **on the daemon process certdojo
spawns**. A server that was already running — a systemd unit, or one you started yourself —
keeps whatever device it was started with, and certdojo will not restart it (it does not kill
servers it did not start).

So `./start --nogpu` on a machine with ollama already running leaves the LLM on the GPU. It
says so rather than pretending otherwise. Voice is unaffected: that is certdojo's own process
and goes to the CPU either way.

To genuinely force the model onto the CPU, either stop the existing server first:

```bash
sudo systemctl stop ollama     # if it is a systemd unit
./start --nogpu                # certdojo now spawns its own, CPU-only
```

or set the variable on the unit itself:

```bash
sudo systemctl edit ollama     # [Service] / Environment="OLLAMA_LLM_LIBRARY=cpu"
```

### Why that variable and not the obvious ones

Measured against ollama 0.33.2 with a 14B model on a 16 GB card:

| Setting | Result |
|---|---|
| `OLLAMA_LLM_LIBRARY=cpu` | **`ollama ps` → 100% CPU.** The server logs `inference compute id=cpu library=cpu`. |
| `OLLAMA_NUM_GPU=0` | No effect — it is **not a server variable**; it does not appear in `ollama serve --help`. `num_gpu` is a per-request model option. |
| `CUDA_VISIBLE_DEVICES=` or `=-1` | No effect — ollama runs its own `ollama gpu-discover` pass that finds the card either way. |

certdojo shipped the middle two until this was tested, so `--nogpu` loaded the model 78 % onto
the GPU while reporting CPU. `tests/test_llm_server.py` now pins the working variable.

### certdojo stops what it starts

Because the device is fixed when the daemon spawns, a server left running from a GPU session
would be silently reused by the next `--nogpu` run — and the flag would look broken again. So
**certdojo stops an LLM it started when it exits**, whether you quit the menu, press ctrl-c,
or the command dies on a usage error.

What it will *not* touch:

- a server you started yourself with `certdojo tutor serve` — that command disowns the daemon
  on purpose, so it outlives the process that spawned it, until `certdojo tutor serve --stop`;
- a systemd unit or anything else certdojo did not spawn.

`./start` brings the LLM up through a separate short-lived `certdojo tutor serve`, so it
exports `CERTDOJO_TUTOR_OWNED=1` to hand ownership to the app that follows.

To keep the model warm between runs instead, use `./start --keep-llm` or set
`CERTDOJO_TUTOR_KEEP_ALIVE=true`.

## Setup

The launcher does all of this for you:

```bash
./start
```

It checks `CERTDOJO_TUTOR_BASE_URL`, starts `ollama serve` in the background if ollama is
installed but stopped, offers to install ollama if it is missing, offers to pull the model
your tier calls for, and re-runs `certdojo tune` so `.env` matches reality. Nothing is
installed or downloaded without a prompt, and every step is skippable — `./start --no-llm`
bypasses it entirely.

By hand, the same thing is:

```bash
ollama serve &
ollama pull "$(certdojo tutor suggest --quiet)"
certdojo tune                   # notices the server, writes CERTDOJO_TUTOR_* into .env
certdojo practice --tutor
```

`certdojo tutor suggest` names the model your tier wants, preferring one the server already
has; `--all` lists every candidate and marks which are pulled.

Because the tuner re-probes the endpoint on every run (hardware is stable, a running LLM is
not), `certdojo tune` writes `CERTDOJO_TUTOR_ENABLED=false` when a server has gone away, so
the menu never claims a tutor it cannot reach. Starting one — from the Settings screen, from
**Ask the tutor**, or by opening any Learn screen — brings it back.

## Talking to it

Press `?` or `t` during a session to open the **tutor pane** beside the question. It is a
conversation, not a paragraph: pick a mode from the chips (Hint · Explain · Why? · Simpler ·
Quiz me), type a follow-up, switch mode mid-thread without losing the history. Below about
100 columns the pane stacks under the question instead of beside it.

Menu → **Ask the tutor** (`s`) is the same thing with no question attached, and it offers to
start the server when nothing is answering.

The seven teaching modes and the pedagogy behind each are documented in
[LEARN.md](LEARN.md#the-seven-modes). `certdojo tutor status` reports what it can reach.

Any OpenAI-compatible endpoint works — llama.cpp `llama-server`, vLLM, LM Studio, or a remote
service if you set `CERTDOJO_TUTOR_BASE_URL` and `CERTDOJO_TUTOR_API_KEY`. There is no vendor
SDK in the dependency tree; the client is one POST.

## Grounding

An ungrounded model confidently invents AWS services. Every request carries:

- the question, its options, and **the authoritative answer key**;
- the bank's own explanation, where one exists;
- the top matching passages from the bundled study notes, retrieved by SQLite FTS5.

The system prompt states that the answer key is authoritative, that the model must say so
rather than guess when the context does not cover something, and that it must never invent
service names, limits or prices. Output is labelled AI-generated.

The notes index is built once into your data directory and rebuilt only when the shipped
notes change. You can query it with no model at all:

```bash
certdojo tutor notes "shared responsibility model"
certdojo tutor explain "Savings Plans vs Reserved Instances"
```

## Model selection, and what actually fits

Every candidate in `profiles.toml` carries its real download size, and the selector removes
anything that will not fit before it recommends or downloads:

```
usable = VRAM - 1.5 GB headroom - (Gaming Mode reserve)
```

with a fallback to free system RAM on machines without a GPU. On a 16 GB card that leaves
14.5 GB, so a 17 GB model is filtered out rather than suggested and then failing to load.

```bash
certdojo tutor suggest --all     # the whole tier list, with sizes and what fits
certdojo tutor pull              # download the tier's pick, with progress
certdojo tutor pull gpt-oss      # or a specific one
```

The **Models** screen in the menu (`m`) does the same thing interactively: tutor models and
voices side by side, with size, installed state, and whether each fits. Enter downloads what
you do not have and switches to what you do; the choice is written to `.env`.

Sizes below are from the Ollama library, checked 2026-08-29. **Treat them as defaults, not
requirements** — edit `profiles.toml` when something better ships.

| Tier | Candidates (size) |
|---|---|
| `low` | `phi4-mini` (2.5 GB), `qwen3:1.7b` (1.4 GB), `gemma4:e2b-it-qat` (4.3 GB) |
| `mid` | `qwen3.5:4b` (3.4 GB), `qwen3:8b` (5.2 GB), `gemma4:e2b` (7.2 GB) |
| `high` | `qwen3:14b` (9.3 GB), `gpt-oss` (14 GB), `gemma4:12b` (7.6 GB), `qwen3.5:27b` (17 GB, needs 20 GB+) |

`CERTDOJO_TUTOR_MODEL=auto` asks the server what it has and picks the best match from that
list. Matching is loose, so `qwen3:4b` also matches `qwen3:4b-instruct-q4_K_M`.

## Failure behaviour

If the endpoint is unreachable, slow, or returns nonsense, the session continues on the bank's
static explanation and prints one warning. **Quizzing is never on the tutor's critical path.**

Learn mode degrades rather than failing: a lesson with no model shows the topic's notes
verbatim and still runs its check questions, still grades them, still schedules them through
FSRS. The study plan is arithmetic over your own attempts, so it exists whether or not a model
does; the tutor can only re-order it, never author it.
