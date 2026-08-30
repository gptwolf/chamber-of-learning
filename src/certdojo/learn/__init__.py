"""Teaching, as opposed to testing.

The quiz side of certdojo assumes you already know the material. This package is the other
half: a topic map over the bundled study notes, a reader, and a study plan that decides what
to learn next from what you keep getting wrong.
"""

from __future__ import annotations

from certdojo.learn.notes import NoteDoc, Section
from certdojo.learn.plan import Plan, PlanItem, build_plan, refine_plan
from certdojo.learn.topics import Topic, load_topics, topic_by_id, topics_for_domain

__all__ = [
    "NoteDoc",
    "Plan",
    "PlanItem",
    "Section",
    "Topic",
    "build_plan",
    "load_topics",
    "refine_plan",
    "topic_by_id",
    "topics_for_domain",
]
