# Contributing

Thanks for helping. Two rules matter more than the rest:

1. **Never add content we are not licensed to redistribute.** No AWS Skill Builder material,
   no official practice questions, no commercial course content, nothing scraped from a
   source without a permissive licence. See [NOTICE.md](NOTICE.md).
2. **Never hardcode a model name in a decision path.** Model choice belongs in
   `src/certdojo/tune/profiles.toml` and `src/certdojo/modelhub/registry.py`.

## Setup

```bash
uv venv --python 3.13
uv pip install -e ".[dev,voice,tune]"
uv run pytest
uv run ruff check src tests tools
uv run ruff format src tests tools
uv run mypy
```

The test suite makes no network calls, needs no audio device and downloads no models.
Importer tests parse captured upstream snippets; speech tests use a fake engine.

## Adding or fixing questions

First-party questions live in `tools/build_seed_bank.py`. Add one and regenerate:

```bash
uv run python tools/build_seed_bank.py
uv run certdojo bank validate
```

Requirements for a good question:

- written in your own words against a published CLF-C02 task statement;
- exactly one defensible answer (or a clearly signposted "Choose TWO");
- an explanation that says why the right answer is right **and** why each distractor is wrong;
- a `references` link to AWS documentation where one exists.

If an existing question is wrong, open an issue with the question id from
`certdojo bank info <id>`.

## Adding an importer

Implement the `Importer` protocol in `src/certdojo/banks/importers/`, normalise into
`Question`, and set `vendorable` to match the upstream licence — the test suite asserts
`vendorable == license.redistributable`, so an unlicensed source cannot be bundled by
accident. Keep parsing in a pure method (`parse` / `parse_domain`) that takes text and
returns questions, so it can be tested without the network.

## Adding a TTS engine

Implement `SpeechEngine` in `src/certdojo/speech/engines/`: `available()`, `voices()`,
`default_voice()`, `synth()`, `warmup()`. Decorate the class with `@register_engine`. Keep
heavy imports inside methods so the CLI stays fast for people who never enable voice. If the
engine needs weights, add them to `modelhub/registry.py` rather than downloading ad hoc.

**Licence discipline:** a GPL engine must be invoked as a subprocess, never imported. See
`engines/piper.py` for the pattern.

## Adding a certification

1. Add a `CertSpec` in `src/certdojo/core/models.py` — domains, weights, question count, time
   limit, pass mark, taken from the official exam guide.
2. Provide a bank under `src/certdojo/data/banks/<code>/` or an importer that can fetch one.

Sampling, scoring, review, stats, voice and the tutor are all cert-agnostic already.

## Style

- Comments explain *why*, not *what*.
- Prefer graceful degradation to exceptions in optional subsystems: voice and tutor failures
  must never end a study session.
- New behaviour needs a test that would fail without it.
