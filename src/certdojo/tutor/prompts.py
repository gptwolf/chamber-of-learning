"""Prompt construction. Every prompt is grounded and every one forbids inventing services."""

from __future__ import annotations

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


def _question_block(pq: PresentedQuestion, verdict: Verdict | None) -> str:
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


def _context_block(passages: list[Passage]) -> str:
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
            "content": f"{_question_block(pq, verdict)}\n\n{_context_block(passages)}\n\nTASK: {task}",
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
            "content": f"{_question_block(pq, None)}\n\n{_context_block(passages)}\n\nTASK: {task}",
        },
    ]


def deep_dive(topic: str, passages: list[Passage], cert_name: str, cert_code: str) -> list[dict[str, str]]:
    task = (
        f"Explain '{topic}' at the level this exam tests: what it is, when it is the right "
        "choice, and the one or two services it is most often confused with. Under 200 words."
    )
    return [
        {"role": "system", "content": SYSTEM.format(cert_name=cert_name, cert_code=cert_code)},
        {"role": "user", "content": f"{_context_block(passages)}\n\nTASK: {task}"},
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
