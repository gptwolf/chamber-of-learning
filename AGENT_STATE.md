# AGENT_STATE

Working state for the `certdojo` build. Rewritten after each phase so work can resume cold.

**Last updated:** 2026-08-29
**Status:** all seven phases complete, plus the home menu, the `./start` launcher and
LLM process control. 152 tests, ruff + ruff-format + mypy clean.

## What exists

```
src/certdojo/
  core/       models.py (schema + CertSpec), bank.py (load/merge/dedupe),
              sampler.py (weighted draw + seeded shuffle), scoring.py, session.py
  store/      db.py (sqlite + user_version migrations), repo.py
  banks/      classify.py, importers/{cloudcertprep,ditectrev,kananinirav}.py
  review/     scheduler.py (FSRS-6)
  speech/     engine.py (protocol), cache.py, player.py, factory.py, narrator.py,
              engines/{kokoro,sherpa,piper,chatterbox,http,system}.py
  modelhub/   registry.py (download catalogue), download.py (resume + sha256 manifest)
  tutor/      client.py, grounding.py (FTS5), prompts.py, service.py
  tune/       detect.py, profiles.py + profiles.toml, state.py, bench.py, envwriter.py
  cli/        app.py + {bank,models,tune,stats,tutor,doctor,review}_cmd.py, runner.py, render.py
  tui/        app.py (Textual), styles.tcss
  data/       banks/clf-c02/*.json (2,232 questions), notes/clf-c02/*.md (19 files)
tools/        vendor_banks.py, build_seed_bank.py
tests/        117 tests — no network, no audio device, no model downloads
docs/         CONTENT.md, VOICE.md, TUTOR.md, TUNING.md
```

## Decisions (locked)

- Stack: Python 3.10–3.13, Typer + Rich (CLI), Textual (TUI), Pydantic v2, stdlib sqlite3, `fsrs`.
- Banks: MIT sources vendored (`cloudcertprep` 1,050 + `kananinirav` 1,142 + 40 first-party
  = **1,561 unique** after dedupe). Ditectrev has **no upstream licence** → importer only.
  `test_importers.py` asserts `vendorable == license.redistributable` so this cannot regress.
- Voice: OFF by default. Default engine Kokoro-82M v1.0 ONNX (Apache-2.0). Piper is GPL-3.0
  and is therefore **subprocess-only**, never imported or bundled.
- Tutor: OFF by default, OpenAI-compatible client, grounded on notes via FTS5, never grades.
- Tuner: auto-detect on first run → tier `low|mid|high` × mode `full|gaming`
  (gaming = exactly one tier below full, plus reserved cores/RAM/VRAM and forced CPU).
  Persisted to `~/.config/certdojo/hardware.toml`; `--redetect` / `--tier` / `--mode` override.
- **Model choice is data.** `tune/profiles.toml` + `modelhub/registry.py`; no code branches on
  model names. A test asserts a user `profiles.toml` override changes the resolved model.

## Phases

- [x] 1. Core — schema, bank loader/validator, seed questions, importers, SQLite store,
      sampler, deterministic scoring, `practice` + `exam`.
- [x] 2. TUI — Textual quiz screen, results, keybindings, `drill`.
- [x] 3. Voice — SpeechEngine protocol, 6 engines, model download manager, WAV cache +
      prefetch worker, `listen` mode.
- [x] 4. Tuner — detect, tiers, modes, profiles.toml, ProfileSelector, `.env` writer.
- [x] 5. Tutor — client, grounded prompts, FTS5 notes index, graceful degrade.
- [x] 6. Review & stats — FSRS-6 scheduling, readiness estimate, weak domains, export.
- [x] 7a. Home menu — `certdojo` / `certdojo start` open a TUI menu; sessions return to it
      instead of exiting. Domain picker, stats and settings screens. `cli/stats_view.py` is
      shared by the CLI and the TUI so the numbers cannot diverge.
- [x] 7b. `./start` launcher — install + tune + LLM + voice + menu in one command.
- [x] 7. Polish — README, NOTICE, 4 docs, CONTRIBUTING, CI matrix, pre-commit, .env.example.

## Verified on this machine (Ryzen 9 9950X3D · 64 GB · RTX 4070 Ti SUPER 16 GB)

- `certdojo bank list` → 3 banks, 2,232 loaded, 1,561 unique, all four domains covered.
- `certdojo exam --seed 42` → 65 questions split 16/19/22/8 = the 24/30/34/12 % blueprint;
  identical output on a re-run with the same seed.
- `certdojo tune` → tier `high` (Full) / `mid` (Gaming); `.env` diff shown before writing.
- Kokoro CPU benchmark → **2.87 s of compute for 17.8 s of audio, RTF 0.16 (~6x realtime)**,
  54 voices available.
- Narrator pipeline end-to-end: engine built (`kokoro:af_heart via sounddevice`), three full
  questions (stem + options) prefetched and cached in 9.3 s, replayed from cache instantly.
- `certdojo review --due` → FSRS cards created, graded and rescheduled.
- Fresh wheel installed into a clean venv with **no optional extras**: 1,561 questions,
  practice session and `doctor` all work offline.
- `certdojo doctor` → reports every engine's status and what to install.

## Launcher

`./start` is the single entry point: creates `.venv`, installs (stamped, so it reinstalls only
when `pyproject.toml` or the extras change), runs `certdojo tune` on first use, brings up the
tutor LLM, optionally fetches the voice model, then opens the menu. Cold start on a warm uv
cache is under a second. Flags: `--voice`, `--no-llm`, `--yes`, `--update`, `--llm-model=`.

LLM bootstrap covers three cases: server already running (use it), ollama installed but stopped
(background `ollama serve`, wait up to 15 s), ollama absent (offer the official installer,
default no). It always ends by re-running `certdojo tune`, so `.env` tracks reality in both
directions — verified by starting a stub server (`tutor_enabled=true`, model `qwen3:14b`) and
killing it (`tutor_enabled=false`, model `auto`).

`certdojo tune` now re-probes the LLM endpoint even when the hardware profile is cached, via
`tune.probe_llm_endpoint`; hardware is stable, a running LLM is not.

## LLM control

- `certdojo/tutor/server.py` owns the Ollama daemon: `status/start/stop/unload/pull`.
  It records the pid when it spawns one and **refuses to kill a server it did not start**
  (systemd, or one you launched) — the polite lever there is `unload`, which frees VRAM
  without taking the daemon down.
- `start()` detects "port bound but API silent" (a service manager mid-start) and waits for
  it instead of spawning a second daemon that would die on the bound port.
- CLI: `certdojo tutor serve [--cpu|--stop|--unload]`, `tutor status`, `tutor suggest [-q|--all]`.
- Menu → Settings: `v` voice, `g` GPU/CPU for voice, `e` explanations, `t` tutor,
  `l` start/stop the LLM, `u` free VRAM, `s` save to `.env`.
- `./start --nogpu` keeps voice *and* the LLM on the CPU; `./start --gaming` adds
  `tune --mode gaming` on top.

### Model sizing

`profiles.toml` tutor candidates are now `[[tiers.<t>.tutor_models]]` tables with
`name` / `size_gb` / `note` (plain strings still parse, for compatibility). Sizes are the real
Ollama library download sizes checked 2026-08-29. `usable_model_gb()` = VRAM − 1.5 GB headroom
− gaming reserve, falling back to free RAM with no GPU; `ProfileSelector` filters candidates
through it, so a tier can list aspirational models without ever suggesting one that will not
load. On the 16 GB card here: 14.5 GB usable, `qwen3.5:27b` (17 GB) correctly excluded,
`qwen3:14b` (9.3 GB) chosen.

`certdojo tutor pull` streams ollama's `/api/pull` (not a subprocess) so one generator drives
both the CLI progress bar and the TUI download screen. `./start` pulls automatically when
nothing usable is installed (`--no-pull` opts out, `--llm-model=` overrides).

Menu → **Models** (`m`): tutor models and TTS voices in one list with size, installed state
and fit; enter downloads or switches; the choice is persisted to `.env`.

### Bug found and fixed here

A running Ollama with **no models pulled** answers `/v1/models` with `{"data": null}`.
`probe_llm_endpoint` and `ChatClient.models` both iterated that `None`, so a healthy server
read as "down" — and the tutor could never bootstrap on a fresh install. Both now coerce
`data or []` and skip non-dict entries. Regression tests in `tests/test_llm_server.py`.
Related: the tuner now requires a reachable endpoint **and** at least one pulled model before
it writes `CERTDOJO_TUTOR_ENABLED=true`; a server with nothing on it is not a working tutor.

## Known gaps / next steps

- GPU voice is implemented but untested here: `onnxruntime-gpu` was not installed (would
  conflict with the CPU wheel). `CERTDOJO_TTS_DEVICE=auto` correctly falls back to CPU.
- Ollama 0.33.2 is now installed and running as a systemd unit on this box, detected
  correctly, but **no model is pulled yet** — so the tutor is still off. `ollama pull
  qwen3:14b` (the tier's pick, ~9 GB) is the last step to exercise it end to end.
- Supertonic is catalogued and its OpenRAIL-M notice is wired in, but the sherpa-onnx build
  must support Supertonic; the engine raises a clear error if it does not.
- Only CLF-C02 ships. `CertSpec` + `banks/<cert>/` already generalise; SAA-C03 and AIF-C01
  are available from the cloudcertprep importer whenever a `CertSpec` is added.
- Not committed to git and not published to PyPI — no commits were requested.
