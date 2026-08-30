# Learn

certdojo could only ever *test* you, which is the wrong tool when you have not met the
material yet. Learn mode is the other half: read the notes, be taught them, then be checked
on them — and have the next topic chosen for you from what you keep getting wrong.

Three menu entries:

| Key | Screen | What it is |
|---|---|---|
| `l` | **Learn** | 27 topics grouped by exam domain, with your accuracy on each |
| `n` | **My plan** | an ordered checklist of what to study next |
| `s` | **Ask the tutor** | the tutor with no question attached — ask anything |

Everything is clickable and everything still has a key. Clicking an answer choice is exactly
the same event as pressing its letter.

## The topic map

Nothing in certdojo used to connect a study note to an exam domain or to the questions that
test it. `src/certdojo/data/topics/clf-c02.toml` is that link, and like `profiles.toml` it is
data — no code branches on a topic id. Drop your own copy in
`~/.config/certdojo/topics/<cert>.toml` to override it.

```toml
[[topics]]
id       = "iam"
title    = "Identity and Access Management"
domain   = 2                     # CLF-C02 exam domain: grouping and plan weighting
claims   = [1, 3, 4]             # optional: other domains it may take questions from
notes    = ["iam.md"]            # files under data/notes/clf-c02/
sections = []                    # optional: specific headings, else the whole file
tags     = ["iam", "roles"]      # matched against Question.tags
keywords = ["IAM", "IAM role", "least privilege", "MFA"]
```

**The file's order is the curriculum order.** Foundations are written first and the plan
follows that sequence until your attempt history says otherwise.

A named section claims everything nested beneath it, so listing an `##` heading pulls in its
`###` children. That is what lets one 34-section note file (`account_management_billing_support.md`)
split cleanly into Organizations, Pricing models, Billing tools and Support plans.

### How a topic finds its questions

Not by tags. The vendored banks carry almost none: 1,142 of the 1,561 questions are tagged
only `exam-<n>` by their upstream numbering. So a topic **scores** each question — 3 points
per matching tag, 1 per matching keyword — and takes everything at or above the threshold,
strongest first. A question may legitimately belong to more than one topic.

Two thresholds, not one:

| | Threshold | Why |
|---|---|---|
| Question filed in the topic's own domain | `MIN_SCORE` = 1 | the keyword lists are already specific |
| Question borrowed from a `claims` domain | `BORROWED_MIN_SCORE` = 2 | one generic hit — "Region", "cost" — must not let a topic reach across the blueprint |

### Why `claims` exists

The banks' domain labels are heuristic. Most come from `banks/classify.py` matching keywords,
not from the exam blueprint, so a CloudFront **pricing** question is filed under Security and
the migration services under Cloud Concepts. Domain-locking the topic map meant mirroring the
classifier's mistakes in the curriculum: 132 questions belonged to no topic and could never
appear in a lesson — disproportionately the plain "what is the benefit of the cloud?" items a
beginner needs most.

`claims` lets a topic reach into those domains for questions that clearly are its subject,
while `domain` still decides where the topic is grouped and how the plan weights it. Ranking
puts a topic's own-domain questions ahead of equally-scoring borrowed ones, so a lesson's
first five stay on the blueprint.

### Coverage is enforced

**Every one of the 1,561 questions is taught by some topic**, across all 19 note files.
`tests/test_topics.py` fails if that ever stops being true, and:

```bash
certdojo learn coverage      # exits non-zero on a gap, naming the questions
```

A question no topic claims is reachable from every quiz mode and from no lesson — exactly the
material someone who doesn't know the subject would never be taught.

## The seven modes

Each mode is a distinct pedagogy with evidence behind it, not a tone of voice. They live in
`MODES` in `tutor/prompts.py`; the mode's instruction goes in the **system** message, so it
keeps applying ten turns into a conversation instead of being diluted by the first user turn.

| Mode | Precedent | Technique |
|---|---|---|
| **Teach** | Khanmigo teacher mode | direct instruction |
| **Guide** | OpenAI Study Mode, Gemini Guided Learning | Socratic questioning — never gives the answer, even if asked |
| **Why?** | — | elaborative interrogation: the mechanism, not a restatement |
| **Simpler** | — | one everyday analogy, plus where the analogy breaks |
| **Explain back** | — | Feynman technique: *you* explain, it names what is missing or wrong |
| **Quiz me** | — | free-form retrieval practice, one open question at a time |
| **Hint** / **Explain** | — | the original two, kept: a nudge before, the reasoning after |

Switching mode mid-conversation keeps the history — telling a model "now do that
Socratically" is far more useful when it can see what it just explained badly.

Sources: [OpenAI Study Mode](https://learnworkecosystemlibrary.com/initiatives/chatgpt-study-mode/) ·
[Khanmigo](https://reruption.com/en/knowledge/industry-cases/khanmigo-khan-academys-gpt-4-ai-tutor-scaling-education) ·
[Implementing Learning Principles with a Personal AI Tutor](https://arxiv.org/pdf/2309.13060) ·
[Designing AI Tutors for Reasoning](https://arxiv.org/pdf/2607.01692) ·
[Evidence-ranked study techniques](https://studytab.ai/blog/which-study-techniques-actually-work)

## The lesson loop

**Learn → a topic → Take the lesson** runs teach-then-test:

1. the tutor teaches the topic from that topic's own note sections;
2. five check questions drawn from that same topic, answered inline;
3. get one wrong and the tutor is handed *your specific mistake*, and the question is
   re-queued so you meet it again before the lesson ends;
4. every answer goes through FSRS exactly as a quiz answer does, so lessons feed the same
   spaced-repetition queue — **Review due** will surface them again on its own;
5. finishing ticks the topic off in your plan.

With no model reachable the lesson falls back to the notes verbatim. Worse, still teaching.

## The plan

`learn/plan.py` orders topics by

```
priority = (0.5 + domain_weight) × (1 − accuracy) × unseen_factor + due_bonus
```

Domain weight is shifted deliberately. Used raw it spans 0.12–0.34, and at that spread a
domain-4 topic you get *every question wrong* still ranks below an untouched domain-3 topic —
the plan would ignore the exact evidence it exists to act on. Shifted, it spans 0.62–0.84: a
tilt, not a verdict. A topic you have never attempted scores 0.6 rather than 1.0, so
demonstrated failure outranks mere unfamiliarity.

There is a hard rule at the front: **if you have never attempted anything, the plan is simply
the curriculum order.** Sending a beginner into Databases first because domain 3 carries 34 %
of the marks is arithmetically defensible and pedagogically useless. Once attempts exist,
weakness leads, the curriculum breaks ties, and domains are interleaved by local swaps —
interleaved practice retains better than blocked practice, but an urgent topic still never
drops far.

Ties break deterministically, so the same history always produces the same plan.

The tutor can *re-order* a plan (`c` on the plan screen, or automatically from a session's
results). It is advisory by construction: `refine_plan` can promote topics that already exist
and nothing else, so a confused model costs you a worse ordering and never a wrong plan.

Rebuilding re-scores from your latest attempts but **keeps your ticks**. What you have
studied is a fact about you; the ordering is only a suggestion.

## From the command line

Every screen is reachable without the TUI.

```bash
certdojo learn list                    # topics per domain, with your accuracy
certdojo learn read iam                # the notes, no model involved
certdojo learn teach iam               # the tutor teaches it
certdojo learn teach iam --mode guide  # ...Socratically instead
certdojo learn done iam                # tick it off
certdojo plan                          # what to study next
certdojo plan --rebuild                # re-score from your latest attempts
certdojo learn coverage                # assert every question has a lesson
```

## Storage

Migration v2 adds `plans`, `plan_items` and `lessons` to the progress database. Lesson checks
are recorded as ordinary attempts under the session mode `lesson`, so they show up in your
stats and your readiness estimate like anything else you have answered.
