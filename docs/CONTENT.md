# Question banks

## The canonical schema

Every importer normalises into one shape. Nothing downstream — sampler, scoring, TUI, speech,
tutor — knows where a question came from.

```json
{
  "id": "ccp-clf-c02-d2-q017",
  "cert": "clf-c02",
  "domain": 2,
  "task_statement": "2.1",
  "type": "single",
  "stem": "Under the shared responsibility model, which task belongs to the customer?",
  "options": [{ "key": "A", "text": "Patching the guest operating system" }],
  "answer_keys": ["A"],
  "explanation": "AWS is responsible for security *of* the cloud …",
  "references": ["https://aws.amazon.com/compliance/shared-responsibility-model/"],
  "tags": ["shared-responsibility"],
  "difficulty": null,
  "shuffle_options": true,
  "source": { "name": "cloudcertprep", "url": "…", "license": "MIT", "attribution": "…" }
}
```

Validation is enforced by Pydantic at load time, not by convention:

- every `answer_key` must name an existing option;
- `single` means exactly one key, `multi` means two or more;
- a question where *every* option is correct is rejected;
- `shuffle_options: false` pins option order for items whose text references other options
  ("All of the above"), which importers detect automatically.

## De-duplication

Banks overlap heavily — the community question sets share ancestry. Questions are deduped on
`content_hash`: the normalised stem plus the sorted, normalised option texts. Case,
punctuation and option order do not affect it, so the same question written slightly
differently in two banks collapses to one. Loading all three bundled CLF-C02 banks gives
2,232 rows and **1,561 unique questions**.

## Provenance and what we ship

certdojo bundles only content whose licence permits redistribution. `Importer.vendorable` is
asserted in the test suite to equal `License.redistributable`, so an unlicensed source cannot
be vendored by accident.

```bash
certdojo bank sources     # what exists, and which ones we may ship
certdojo bank list        # what is installed, with licences and counts
certdojo bank validate    # re-parse everything against the schema
certdojo bank add <name>  # import a third-party bank to your machine
certdojo bank info <id>   # dump one question as JSON
```

Imported banks land in your data directory (`certdojo version` prints the path) and are
merged with the bundled ones automatically.

## Refreshing the bundled banks

```bash
uv run python tools/vendor_banks.py clf-c02 --notes
```

This re-fetches every `vendorable` source, normalises it, and rewrites
`src/certdojo/data/banks/clf-c02/*.json`. Non-vendorable sources are skipped with a message
explaining why. Commit the result.

## Adding a certification

1. Add a `CertSpec` to `src/certdojo/core/models.py` with the domains and weights from the
   official exam guide.
2. Point an importer at a bank for it, or write questions into
   `src/certdojo/data/banks/<code>/`.
3. Everything else — sampling, scoring, review, voice, tutor — already works, because they
   only ever see `Question` and `CertSpec`.

## Adding questions by hand

First-party questions live in `tools/build_seed_bank.py` and are regenerated with:

```bash
uv run python tools/build_seed_bank.py
```

Write them in your own words against the published task statements. Do not paste content from
AWS Skill Builder, official practice exams, or any commercial course.
