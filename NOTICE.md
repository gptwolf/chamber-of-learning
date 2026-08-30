# Third-party content and licences

certdojo itself is MIT licensed (see `LICENSE`). This file records everything else, because
"open source" is only useful if you can tell what you are allowed to do with each piece.

## Question banks bundled in the package

Both bundled third-party banks are MIT licensed, which permits redistribution with
attribution. Their licence text and provenance travel with every question via the `source`
field, so it survives merging, filtering and export.

| Bank | Upstream | Licence | Questions |
|---|---|---|---|
| `cloudcertprep` | https://github.com/nastaso/cloudcertprep | MIT — © 2026 Alex Santonastaso | 1,050 |
| `kananinirav` | https://github.com/kananinirav/AWS-Certified-Cloud-Practitioner-Notes | MIT — © Nirav Kanani | 1,142 |
| `certdojo-seed` | this repository | MIT — certdojo contributors | 40 |

The study-notes corpus under `src/certdojo/data/notes/clf-c02/` also comes from
`kananinirav` (MIT) and is used to ground the tutor.

## Question banks that are NOT bundled

| Source | Why not |
|---|---|
| Ditectrev practice-test repositories | No `LICENSE` file upstream; GitHub's licence API returns 404. Absent a licence grant, the content is all-rights-reserved, so certdojo does not redistribute it. `certdojo bank add ditectrev` fetches it to your own machine at your request. |

AWS's official exam guides, sample questions and Skill Builder content are **not** included
and must not be added to this repository.

## Text-to-speech models

Model weights are never committed to this repository. They are downloaded on request into
`~/.cache/certdojo/models/` and hashed into a manifest for later verification.

| Model | Licence | Notes |
|---|---|---|
| Kokoro-82M v1.0 (ONNX) | Apache-2.0 | Default voice model |
| Kokoro v1.0 multi-language (sherpa bundle) | Apache-2.0 | Bundled lexicons; no espeak-ng needed |
| Piper `en_US-amy-medium` voice | MIT (voice weights) | Served through the sherpa-onnx runtime |
| Supertonic (int8) | MIT code / **OpenRAIL-M weights** | Use-based restrictions and an attribution requirement. `certdojo models pull` prints this before downloading. |

## Runtime dependencies with notable licences

| Project | Licence | How certdojo uses it |
|---|---|---|
| Piper (`OHF-Voice/piper1-gpl`) | **GPL-3.0** | Invoked as a separate process only. certdojo never imports, links against, or bundles it, so the MIT licence of this project is unaffected. If you do not install Piper, the engine simply reports itself unavailable. |
| espeak-ng | GPL-3.0 | Optional *system* package used as a grapheme-to-phoneme fallback by some engines. Not vendored. |
| onnxruntime | MIT | TTS inference |
| kokoro-onnx | MIT | Kokoro engine |
| sherpa-onnx | Apache-2.0 | Alternative TTS runtime |
| Chatterbox (`chatterbox-tts`) | MIT | Optional GPU engine; not a declared dependency |
| textual, typer, rich, pydantic, httpx | MIT / Apache-2.0 | Application framework |
| py-fsrs | MIT | FSRS-6 spaced-repetition scheduling |

## Trademarks

"AWS", "Amazon Web Services" and the certification names are trademarks of Amazon.com, Inc.
or its affiliates. certdojo is an independent study tool and is neither affiliated with nor
endorsed by Amazon.
