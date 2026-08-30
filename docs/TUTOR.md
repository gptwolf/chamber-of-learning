# Tutor

Optional, off by default, and deliberately narrow: the tutor explains, it never grades.
Scoring is always deterministic from the answer key, so a hallucinating model cannot change
your score.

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
not), a server that goes away turns `CERTDOJO_TUTOR_ENABLED` back off rather than leaving the
menu claiming a tutor it cannot reach.

Press `?` during a session: before you answer it gives a Socratic hint; after you answer it
streams a full explanation. `certdojo tutor status` reports what it can reach.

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
static explanation and prints one warning. The tutor is never on the critical path.
