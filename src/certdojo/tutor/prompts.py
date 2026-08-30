"""Prompt construction. Every prompt is grounded and every one forbids inventing services."""

from __future__ import annotations

from dataclasses import dataclass

from certdojo.core.sampler import PresentedQuestion
from certdojo.core.scoring import ScoreReport, Verdict
from certdojo.tutor.grounding import Passage

SYSTEM = (
    "You are a concise AWS certification tutor helping someone prepare for the "
    "{cert_name} ({cert_code}) exam.\n"
    "Rules:\n"
    "- Ground every claim in the provided context. If the context does not cover something, "
    "say so plainly rather than guessing.\n"
    "- Never invent AWS service names, limits, prices or exam statistics.\n"
    "- The answer key given to you is authoritative. Never contradict it; if you believe it "
    "is wrong, say that explicitly instead of quietly answering differently.\n"
    "- Be brief: short paragraphs or tight bullets, no preamble, no sign-off.\n"
    "- Plain text only. No markdown headings, no emoji."
)


def question_block(pq: PresentedQuestion, verdict: Verdict | None) -> str:
    lines = [f"QUESTION: {pq.stem}"]
    for opt in pq.options:
        mark = "*" if opt.key in pq.correct_keys else " "
        lines.append(f"  {mark}{opt.key}. {opt.text}")
    lines.append(f"CORRECT ANSWER: {', '.join(sorted(pq.correct_keys))}")
    if verdict is not None and verdict.selected:
        lines.append(f"LEARNER CHOSE: {', '.join(sorted(verdict.selected))}")
    if pq.question.explanation:
        lines.append(f"BANK EXPLANATION: {pq.question.explanation}")
    return "\n".join(lines)


def context_block(passages: list[Passage]) -> str:
    if not passages:
        return "CONTEXT: (none available)"
    parts = ["CONTEXT (study notes, use these facts):"]
    for i, passage in enumerate(passages, 1):
        head = f"{passage.section} — {passage.heading}" if passage.heading else passage.section
        parts.append(f"[{i}] {head}\n{passage.text}")
    return "\n\n".join(parts)


def explain(
    pq: PresentedQuestion,
    verdict: Verdict | None,
    passages: list[Passage],
    cert_name: str,
    cert_code: str,
) -> list[dict[str, str]]:
    task = (
        "Explain why the correct answer is correct, then say in one line each why the other "
        "options are wrong. If the learner picked something else, address their specific "
        "mistake first. Aim for under 150 words."
    )
    return [
        {"role": "system", "content": SYSTEM.format(cert_name=cert_name, cert_code=cert_code)},
        {
            "role": "user",
            "content": f"{question_block(pq, verdict)}\n\n{context_block(passages)}\n\nTASK: {task}",
        },
    ]


def hint(
    pq: PresentedQuestion, passages: list[Passage], cert_name: str, cert_code: str
) -> list[dict[str, str]]:
    task = (
        "Give ONE short Socratic hint that points at the concept being tested. "
        "Do not name the correct option, do not eliminate options, do not reveal the answer. "
        "Two sentences maximum."
    )
    return [
        {"role": "system", "content": SYSTEM.format(cert_name=cert_name, cert_code=cert_code)},
        {
            "role": "user",
            "content": f"{question_block(pq, None)}\n\n{context_block(passages)}\n\nTASK: {task}",
        },
    ]


def deep_dive(topic: str, passages: list[Passage], cert_name: str, cert_code: str) -> list[dict[str, str]]:
    task = (
        f"Explain '{topic}' at the level this exam tests: what it is, when it is the right "
        "choice, and the one or two services it is most often confused with. Under 200 words."
    )
    return [
        {"role": "system", "content": SYSTEM.format(cert_name=cert_name, cert_code=cert_code)},
        {"role": "user", "content": f"{context_block(passages)}\n\nTASK: {task}"},
    ]


@dataclass(frozen=True)
class Mode:
    """One way of being taught.

    Each is a distinct pedagogy with evidence behind it, not a tone of voice: direct
    instruction, Socratic guidance, elaborative interrogation, simplification, the Feynman
    technique, and free-form retrieval practice. See docs/LEARN.md.
    """

    id: str
    label: str
    hint: str
    task: str
    #: Sent automatically when the mode is opened with nothing typed yet.
    opener: str
    #: True when the mode is only meaningful once the answer has been revealed.
    needs_answer: bool = False
    #: True when the mode is waiting on the learner to write something first.
    wants_learner_text: bool = False


MODES: tuple[Mode, ...] = (
    Mode(
        id="hint",
        label="Hint",
        hint="a nudge, not the answer",
        task=(
            "Give ONE short Socratic hint that points at the concept being tested. "
            "Do not name the correct option, do not eliminate options, do not reveal the "
            "answer. Two sentences maximum."
        ),
        opener="Give me a hint.",
    ),
    Mode(
        id="explain",
        label="Explain",
        hint="why the answer is the answer",
        task=(
            "Explain why the correct answer is correct, then say in one line each why the "
            "other options are wrong. If the learner picked something else, address their "
            "specific mistake first. Aim for under 150 words."
        ),
        opener="Explain this one.",
        needs_answer=True,
    ),
    Mode(
        id="teach",
        label="Teach",
        hint="direct instruction on the topic",
        task=(
            "Teach this topic at the level the exam tests. Cover what it is, when it is the "
            "right choice, and the one or two things it is most often confused with. Use "
            "short paragraphs or tight bullets. Under 250 words. End with one sentence "
            "naming what an exam question on this usually hinges on."
        ),
        opener="Teach me this topic.",
    ),
    Mode(
        id="guide",
        label="Guide",
        hint="Socratic — you do the thinking",
        task=(
            "Guide the learner to the answer instead of stating it. Ask ONE question at a "
            "time that moves them a single step forward, starting from what they already "
            "seem to know. Never give the answer, even if asked directly; if they are stuck, "
            "narrow the question rather than resolving it. Confirm briefly when they are "
            "right, then take the next step. Three sentences maximum per turn."
        ),
        opener="Walk me through this, one step at a time.",
    ),
    Mode(
        id="why",
        label="Why?",
        hint="the reasoning underneath",
        task=(
            "Answer the question 'why is that true?' about the point at hand. Give the "
            "mechanism or the design reason, not a restatement of the fact. If AWS made a "
            "trade-off here, name both sides of it. Under 150 words."
        ),
        opener="Why is that true?",
    ),
    Mode(
        id="simpler",
        label="Simpler",
        hint="plain language and an analogy",
        task=(
            "Re-explain this in plain language for someone who has never used AWS. Use one "
            "concrete everyday analogy, then say in one line exactly where the analogy stops "
            "being accurate. No jargon unless you define it in the same sentence. "
            "Under 150 words."
        ),
        opener="Explain that more simply.",
    ),
    Mode(
        id="explain_back",
        label="Explain back",
        hint="you explain it, I find the gaps",
        task=(
            "The learner is explaining this topic back to you in their own words. Do not "
            "praise generally. Say specifically: what they got right, what is missing, and "
            "what is stated wrongly — in that order, one or two lines each. Finish with a "
            "single question aimed at the biggest gap. Under 180 words."
        ),
        opener="",
        wants_learner_text=True,
    ),
    Mode(
        id="quiz_me",
        label="Quiz me",
        hint="free-form recall practice",
        task=(
            "Quiz the learner on this material. Ask ONE open question at a time — no multiple "
            "choice — and wait for their answer before asking the next. When they answer, say "
            "whether it is right in one line, correct anything wrong, then ask the next "
            "question. Stay inside the provided context. Never ask more than one question in "
            "a turn."
        ),
        opener="Quiz me on this.",
    ),
)

MODES_BY_ID: dict[str, Mode] = {m.id: m for m in MODES}

#: Offered in the tutor pane during a quiz, in chip order.
QUESTION_MODES = ("hint", "explain", "why", "simpler", "quiz_me")
#: Offered while learning a topic.
TOPIC_MODES = ("teach", "guide", "why", "simpler", "explain_back", "quiz_me")


def mode(mode_id: str) -> Mode:
    try:
        return MODES_BY_ID[mode_id]
    except KeyError:
        raise KeyError(f"unknown tutor mode {mode_id!r}; known: {sorted(MODES_BY_ID)}") from None


def topic_block(title: str, body: str, limit: int = 5000) -> str:
    text = body.strip()[:limit]
    return f"TOPIC: {title}\n\nSTUDY NOTES (use these facts):\n{text}"


def conversation(
    *,
    mode_id: str,
    context: str,
    cert_name: str,
    cert_code: str,
) -> list[dict[str, str]]:
    """The opening system + context messages for a multi-turn session.

    The task instruction lives in the system message rather than in the first user turn, so it
    keeps applying as the conversation grows and is not diluted ten turns later.
    """
    spec = mode(mode_id)
    system = (
        SYSTEM.format(cert_name=cert_name, cert_code=cert_code)
        + "\n\nTEACHING MODE — follow this for every reply in this conversation:\n"
        + spec.task
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": context},
        {
            "role": "assistant",
            "content": "Understood. I have the material and I will stay inside it.",
        },
    ]


def weak_spots(
    score: ScoreReport, misses: list[tuple[str, str]], cert_name: str, cert_code: str
) -> list[dict[str, str]]:
    lines = [f"SESSION: {score.correct}/{score.total} correct."]
    for number, (correct, asked) in score.by_domain().items():
        spec = score.cert.domain(number)
        lines.append(f"  Domain {number} ({spec.name}): {correct}/{asked}")
    if misses:
        lines.append("MISSED QUESTIONS:")
        lines.extend(f"  - {stem[:160]} (answer: {answer})" for stem, answer in misses[:25])
    task = (
        "From this session, produce a study plan: the three concepts to review first, one "
        "line each explaining what the learner appears to be confusing, and a single "
        "concrete next action. Under 200 words."
    )
    return [
        {"role": "system", "content": SYSTEM.format(cert_name=cert_name, cert_code=cert_code)},
        {"role": "user", "content": "\n".join(lines) + f"\n\nTASK: {task}"},
    ]
