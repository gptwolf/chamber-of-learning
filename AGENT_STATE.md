# AGENT_STATE

Working state for the `certdojo` build. Rewritten after each phase so work can resume cold.

**Last updated:** 2026-08-30
**Status:** all nine phases complete. Phase 8 (Learn) added teaching, seven tutor modes, a
multi-turn tutor pane, a persisted study plan and a mouse-driven UI.
267 tests, ruff + ruff-format + mypy clean.

## What exists

```
src/certdojo/
  core/       models.py (schema + CertSpec), bank.py (load/merge/dedupe),
              sampler.py (weighted draw + seeded shuffle), scoring.py, session.py
  store/      db.py (sqlite + user_version migrations), repo.py
  banks/      classify.py, importers/{cloudcertprep,ditectrev,kananinirav}.py
  learn/      topics.py (topic map), notes.py (note reader), plan.py (study plan)
  review/     scheduler.py (FSRS-6)
  speech/     engine.py (protocol), cache.py, player.py, factory.py, narrator.py,
              engines/{kokoro,sherpa,piper,chatterbox,http,system}.py
  modelhub/   registry.py (download catalogue), download.py (resume + sha256 manifest)
  tutor/      client.py, grounding.py (FTS5), prompts.py, service.py
  tune/       detect.py, profiles.py + profiles.toml, state.py, bench.py, envwriter.py
  cli/        app.py + {bank,models,tune,stats,tutor,doctor,review,learn}_cmd.py,
              runner.py, render.py
  tui/        app.py (Textual), home.py, learn_screen.py, plan_screen.py, ask_screen.py,
              tutor_pane.py, models_screen.py, widgets.py, styles.tcss
  data/       banks/clf-c02/*.json (2,232 questions), notes/clf-c02/*.md (19 files),
              topics/clf-c02.toml (27 topics, 100% question coverage)
tools/        vendor_banks.py, build_seed_bank.py
tests/        267 tests — no network, no audio device, no model downloads
docs/         CONTENT.md, VOICE.md, TUTOR.md, TUNING.md, LEARN.md
```

## Decisions (locked)

- Stack: Python 3.10–3.13, Typer + Rich (CLI), Textual (TUI), Pydantic v2, stdlib sqlite3, `fsrs`.
- Banks: MIT sources vendored (`cloudcertprep` 1,050 + `kananinirav` 1,142 + 40 first-party
  = **1,561 unique** after dedupe). Ditectrev has **no upstream licence** → importer only.
  `test_importers.py` asserts `vendorable == license.redistributable` so this cannot regress.
- Voice: OFF by default. Default engine Kokoro-82M v1.0 ONNX (Apache-2.0). Piper is GPL-3.0
  and is therefore **subprocess-only**, never imported or bundled.
- Tutor: **ON by default** (changed in phase 8), OpenAI-compatible client, grounded on notes
  via FTS5, never grades. Learn mode teaches and teaching needs a model, so an unreachable
  endpoint is something to fix — certdojo starts the local server itself, on the CPU when
  there is no usable GPU. `CERTDOJO_TUTOR_ENABLED=false` opts out. Quizzing never depends on it.
- **Learn is data.** `data/topics/<cert>.toml` maps note → domain → questions; the file's
  order *is* the curriculum order. No code branches on a topic id, same rule as `profiles.toml`.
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
- [x] 8. Learn — teaching, tutor modes, study plan, mouse. See below and `docs/LEARN.md`.
- [x] 9. The tutor was running on the CPU with the GPU idle. See below.

## Phase 8 — Learn

The app could only *test* you. Every menu entry built a `SessionConfig` and threw questions,
which is useless when you have not met the material. The raw material was already in the
repo and unreachable: 19 study notes used only as invisible FTS5 grounding, a `deep_dive`
prompt reachable only from the CLI, and a `weak_spots` prompt that literally says "produce a
study plan" and **had no caller anywhere**.

**Topic map** (`learn/topics.py` + `data/topics/clf-c02.toml`) — 27 topics, all 19 notes
covered, **all 1,561 questions claimed**. Selection is keyword scored, *not* tags: 1,142 of the
vendored questions are tagged only `exam-<n>` by their upstream numbering, so tags were never
going to work. A named section claims everything nested under it, which is what lets the
34-section `account_management_billing_support.md` split into Organizations / Pricing /
Billing / Support.

`claims` lets a topic take questions from other exam domains. The banks' domain labels are
heuristic (`banks/classify.py` keyword matching, not the blueprint), so CloudFront *pricing*
is filed under Security and the migration services under Cloud Concepts. Domain-locking left
132 questions in no topic at all — disproportionately the plain "what is the benefit of the
cloud?" items a beginner needs most. `domain` still drives grouping and plan weighting; a
borrowed question needs `BORROWED_MIN_SCORE` (2) rather than `MIN_SCORE` (1) so one generic
hit — "Region", "cost" — cannot drag half another domain in, and own-domain questions win
ties so a lesson's first five stay on the blueprint.

Coverage is enforced two ways: `tests/test_topics.py` fails on any orphan, and
`certdojo learn coverage` prints and exits non-zero.

**Seven tutor modes** (`tutor/prompts.py` `MODES`) — teach, guide (Socratic, never gives the
answer), why (elaborative interrogation), simpler (analogy + where it breaks), explain-back
(Feynman), quiz-me (retrieval practice), plus the original hint/explain. The mode instruction
goes in the **system** message so it still applies ten turns in. Verified against `qwen3:14b`:
guide asked a question and revealed nothing, simpler produced an analogy plus its limits.

**Multi-turn** (`tutor/service.py` `Conversation`) — the transport always supported it;
there was simply nowhere to keep history. System prompt + grounding block are pinned and
never trimmed. `switch()` changes pedagogy while keeping the thread.

**Lesson loop** (`tui/learn_screen.py`) — teach → 5 checks from that topic → miss one and the
tutor gets your specific mistake and the question is re-queued → every answer through FSRS →
topic ticked off the plan. Falls back to the notes verbatim with no model.

**Study plan** (`learn/plan.py`, migration v2) — `(0.5 + domain weight) × (1 − accuracy) ×
unseen + due bonus`, and **cold start is the curriculum order**, because sending a beginner
into Databases first (34 % of marks) is arithmetically defensible and pedagogically useless.
Rebuilding keeps your ticks. `refine_plan` lets the tutor promote topics that already exist
and nothing else, so a confused model costs a worse ordering and never a wrong plan.

**Mouse** — `tui/widgets.py`: `OptionRow`, `ActionButton`, `Chip`, `SettingRow`. One-line
widgets that post a message and leave focus alone, so every hotkey still works. Each declares
its own `Pressed` message; a shared one would land every click in one handler.

### Bugs found and fixed here

- **Two widgets docked to the same edge occupy the same row.** `#actions` and `#hint` were
  both `dock: bottom`, so the toolbar rendered *under* the hint line and swallowed every
  click — `pilot.click` returned False and nothing happened. `#actions` is now in normal
  flow. Pinned by `test_the_toolbar_does_not_sit_under_the_hint_line`.
- **`OptionList.highlighted` stays None when options are added after mount**, so enter and
  space did nothing on the Learn and plan screens until you pressed an arrow key first.
- **Remounting option rows per question raced its own removal** (`DuplicateIds`): Textual's
  `remove_children()` is deferred. Presented keys are always `A..H`, so the rows are created
  once and hidden per question instead.
- **The tutor pane's error message was overwritten by its own completion handler** — it was
  written to the widget while `_done` re-renders from the transcript.
- **`action_toggle` shadowed Textual's built-in `DOMNode.action_toggle`** (mypy caught the
  signature clash). Renamed `action_toggle_done`.
- **The plan ignored the evidence it exists to act on.** With raw domain weights (0.12–0.34),
  a domain-4 topic you got *every question wrong* still ranked below an untouched domain-3
  topic. Weight is now a tilt (`0.5 + weight`), and never-attempted scores 0.6 rather than
  1.0, so demonstrated failure beats mere unfamiliarity.
- **`tutor_enabled` defaulting to True meant the test suite would talk to a real local
  model.** conftest now stubs `ChatClient.available` and makes `server.start` raise;
  `@pytest.mark.llm_internals` opts out for the tests whose subject *is* the client/server.
- **`--nogpu` never actually put the model on the CPU.** `server.start(cpu_only=True)` set
  `OLLAMA_NUM_GPU=0` and `CUDA_VISIBLE_DEVICES=""`. Measured on ollama 0.33.2 with qwen3:14b:
  the env vars *were* applied to the spawned process and the model still loaded **78 % onto
  the GPU**. `OLLAMA_NUM_GPU` is not a server variable at all (absent from
  `ollama serve --help`; `num_gpu` is a per-request option), and ollama's own
  `ollama gpu-discover` pass finds the card regardless of `CUDA_VISIBLE_DEVICES`, empty or
  `-1`. The lever that works is **`OLLAMA_LLM_LIBRARY=cpu`** → `ollama ps` reports
  `100% CPU`. Fixed and pinned in `tests/test_llm_server.py`.
- **Nothing ever stopped the LLM certdojo started**, so the device got stuck: a GPU session
  left a GPU daemon running, and the next `./start --nogpu` reused it and appeared to ignore
  the flag. `QuizContext.close()` and a `finally` in `cli/app.main()` now call
  `server.stop_if_ours()` — narrower than `stop()`, which goes by the pid file alone: only a
  daemon *this process* (or the `./start` launcher, via `CERTDOJO_TUTOR_OWNED=1`) spawned.
  `certdojo tutor serve` calls `server.disown()` because leaving a server up is its entire
  job. `--keep-llm` / `CERTDOJO_TUTOR_KEEP_ALIVE=true` opts out to keep the model warm.
  Verified: GPU run → quit → daemon gone → `--nogpu` run → `ollama ps` reports `100% CPU`.
- **`--nogpu` also silently did nothing when a server was already running**, because
  `server.start()` returns early rather than restarting a daemon it does not own — while the
  launcher still printed "voice and LLM stay on the CPU". The launcher and the Ask screen's
  Start-LLM button now only claim a device when they actually chose it.
- **Widening the map to full coverage made scoring 8.8 s** — a visible hang on the Learn
  screen, which asks all 27 topics on open and on every return from a lesson. Fixed three
  ways, together 8.8 s → 1.0 s cold and 0.2 s warm: the lowercased haystack is cached per
  question id (it was rebuilt 27×); each keyword carries a prefilter — its longest space-free
  run — tested with `in` before the regex runs, which is a *necessary* condition so no score
  changes (proven: zero false negatives over the whole bank); and each topic's ranked result
  is memoised per pool fingerprint.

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

### Phase 8, verified on this machine

- `certdojo learn list` → 27 topics, all four domains, note and question counts per topic.
- `certdojo learn coverage` → 1561/1561 (100.0%), 1,088 cross-domain claims.
- `certdojo learn teach shared-responsibility` against **qwen3:14b** → a correct, grounded
  explanation split by service model, ending on what the exam actually tests.
- `--mode guide` on the same setup → asked a question and revealed nothing;
  `--mode simpler` → one analogy plus an explicit line on where the analogy breaks.
  The modes are genuinely different pedagogies, not different tones.
- Full lesson driven headlessly: 5 checks, 5 FSRS cards created, `lesson_stats` recorded,
  topic ticked off the plan.
- Quiz pane: clicked an answer, clicked the tutor button, clicked through mode chips, typed a
  follow-up — history carried across the mode switch, pane reset on the next question.
- `certdojo plan` → cold start returns the curriculum; after attempts it re-orders by weakness
  and keeps ticks across `--rebuild`.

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

## Phase 9 — the tutor was never actually using the GPU

Reported as "I said teach me and it didn't do much… it says thinking for a long time and
doesn't respond for a while", plus "it's only using 2 GB of VRAM". Three separate causes,
all measured on this machine before and after.

**1. The voice device was deciding the model's device.** `preferred_cpu_only()` treated
`tts_device == "cpu"` as evidence the GPU was reserved. It is not: Kokoro is fine on the CPU,
and the tuner parks `CERTDOJO_TTS_DEVICE=cpu` in `.env` even with voice switched off — as it
was here. So every launch spawned the daemon with `OLLAMA_LLM_LIBRARY=cpu` and ran a 14B dense
model on the CPU while the card sat idle. `ollama ps` read `100% CPU`; the 2.5 GB of VRAM in
use was the desktop. **4.5 tok/s against 36–62 on the GPU** — a 250-word lesson took ~80
seconds to appear, which reads as a hang, not as slowness. The heuristic is gone; Gaming Mode
and a genuinely absent GPU remain. `home.py` had a second inline copy of the same expression,
now calling the shared function.

**2. The context window was 4096.** Ollama's default, and smaller than what certdojo sends
(a topic's notes alone are ~1250 tokens, before the system prompt, answer key and twelve
turns). Past the window the server drops the oldest messages — the grounding block — which is
a direct quality regression, not just a truncation. New `CERTDOJO_TUTOR_NUM_CTX`, applied as
`OLLAMA_CONTEXT_LENGTH` when we spawn the daemon. It **must** go there: the `/v1` shim
silently ignores a per-request `options.num_ctx` (verified — `ollama ps` still said 4096).

**3. Reasoning output was dropped on the floor.** qwen3 streams its scratchpad in a sibling
`reasoning_content` field; `ChatClient.stream` read only `delta["content"]`, so the entire
thinking phase arrived as zero chunks and the pane sat motionless. Measured at 1,528–2,078
chars of reasoning before the first answer token. Now split out by `_ThinkFilter` — which also
handles the inline `<think>…</think>` form llama.cpp and vLLM use, including tags that
straddle chunk boundaries — kept out of the transcript and out of the history, and fed to the
pane as a live `thinking… (n chars)` counter.

**Not done: an agent harness.** It was the proposed fix, and it would have added orchestration
on top of a 10× device penalty. The GPU was idle; nothing above needed more agents.

### Verified after the fix (RTX 4070 Ti SUPER 16 GB, qwen3:14b)

| | before | after |
|---|---|---|
| `ollama ps` | `10 GB · 100% CPU · CONTEXT 4096` | `11 GB · 100% GPU · CONTEXT 16384` |
| throughput | 4.5 tok/s | 36–62 tok/s |
| `certdojo tutor explain` | ~80 s | **9.7 s**, fully grounded |

Context sizing is a real ceiling, not a guess: 16384 keeps qwen3:14b 100% resident at 11 GB;
24576 pushes it to `8%/92% CPU/GPU`, which costs more than the extra context returns. `.env`
here is set to 16384; the shipped default is a conservative 8192.

## Known gaps / next steps

- GPU voice is implemented but untested here: `onnxruntime-gpu` was not installed (would
  conflict with the CPU wheel). `CERTDOJO_TTS_DEVICE=auto` correctly falls back to CPU.
- ~~no model is pulled yet~~ — resolved. `qwen3:14b` is pulled and serving; Learn mode was
  exercised end to end against it (see the phase 8 verification below).
- Supertonic is catalogued and its OpenRAIL-M notice is wired in, but the sherpa-onnx build
  must support Supertonic; the engine raises a clear error if it does not.
- Only CLF-C02 ships. `CertSpec` + `banks/<cert>/` already generalise; SAA-C03 and AIF-C01
  are available from the cloudcertprep importer whenever a `CertSpec` is added.
- Not committed to git and not published to PyPI — no commits were requested.
