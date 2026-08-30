"""Learn mode: read it, be taught it, then be tested on it.

certdojo could only ever test you. That is the wrong tool when you do not know the material
yet — and the material was already in the box: nineteen study notes shipped with the package
and used only as invisible grounding for tutor prompts. These screens are the front door.

Three depths, each one step further in:

* :class:`LearnScreen` — the topic map, with your accuracy against each topic.
* :class:`ReadScreen` — the study notes themselves. No model, instant, works on a plane.
* :class:`LessonScreen` — teach, then check, then schedule. The tutor explains the topic from
  its own notes, then asks questions drawn from that same topic, and every answer goes
  through FSRS exactly as a quiz answer would.

Everything is clickable and everything still has a key.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any, cast

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from certdojo.core.bank import BankError, QuestionPool, load_pool
from certdojo.core.sampler import DISPLAY_KEYS, PresentedQuestion, present
from certdojo.core.scoring import grade
from certdojo.learn.topics import Topic, TopicError, load_map
from certdojo.tui.tutor_pane import TutorPane
from certdojo.tui.widgets import ActionButton, OptionRow
from certdojo.tutor import prompts

if TYPE_CHECKING:
    from certdojo.tui.home import HomeScreen

#: Questions asked at the end of a lesson. Enough to catch a misunderstanding, few enough
#: that the lesson stays a lesson rather than turning into another quiz.
CHECKS = 5


def _pool(cert: str) -> QuestionPool | None:
    try:
        return load_pool(cert)
    except BankError:
        return None


def _bar(fraction: float, width: int = 12) -> str:
    filled = round(fraction * width)
    colour = "green" if fraction >= 0.8 else "yellow" if fraction >= 0.6 else "red"
    return f"[{colour}]{'█' * filled}{'░' * (width - filled)}[/{colour}]"


class LearnScreen(Screen):
    """Every topic, grouped by exam domain, with how you are doing on each."""

    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("q", "back", "back", show=False),
        Binding("n", "plan", "my plan", show=False),
    ]

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx
        self.pool = _pool(ctx.cert.code)
        self._topics: list[Topic] = []

    def compose(self) -> ComposeResult:
        yield Static("Learn", id="status")
        with VerticalScroll(id="body"):
            yield Static("", id="learn-summary")
            yield OptionList(id="learn-list")
        with Horizontal(id="actions"):
            yield ActionButton("n", "My plan", "plan", id="act-plan")
            yield ActionButton("esc", "Back", "back", id="act-back")
        yield Static("[dim]↑↓ and enter, or click a topic · escape to go back[/dim]", id="hint")

    def on_mount(self) -> None:
        self.refresh_list()
        self.query_one("#learn-list", OptionList).focus()

    def on_screen_resume(self) -> None:
        self.refresh_list()

    # -------------------------------------------------------------- rendering
    def refresh_list(self) -> None:
        listing = self.query_one("#learn-list", OptionList)
        listing.clear_options()
        self._topics = []
        try:
            topic_map = load_map(self.ctx.cert.code)
        except TopicError as exc:
            self.query_one("#learn-summary", Static).update(f"[yellow]{exc}[/yellow]")
            return

        stats = self.ctx.repo.attempt_stats(self.ctx.cert.code) if self.ctx.repo else {}
        done = self.ctx.repo.completed_topics(self.ctx.cert.code) if self.ctx.repo else {}

        options: list[Option] = []
        for number, topics in topic_map.by_domain().items():
            spec = self.ctx.cert.domain(number)
            options.append(
                Option(f"[bold]{number}. {spec.name}[/bold]  [dim]{spec.weight:.0%}[/dim]", disabled=True)
            )
            for topic in topics:
                options.append(Option(self._row(topic, stats, done), id=str(len(self._topics))))
                self._topics.append(topic)
        listing.add_options(options)
        # Land on the first real topic, not the disabled domain caption above it. Without this
        # `highlighted` stays None until an arrow key is pressed and enter does nothing.
        if self._topics:
            listing.highlighted = 1

        taught = sum(1 for t in self._topics if t.id in done)
        self.query_one("#learn-summary", Static).update(
            f"[bold]{len(self._topics)}[/bold] topics · [bold]{taught}[/bold] studied · "
            f"every one is backed by the notes that ship with certdojo"
        )

    def _row(self, topic: Topic, stats: dict, done: dict) -> str:
        ids = topic.question_ids(self.pool) if self.pool else []
        correct = sum(stats[q][0] for q in ids if q in stats)
        asked = sum(stats[q][1] for q in ids if q in stats)
        mark = "[green]✓[/green]" if topic.id in done else " "
        grip = f"{_bar(correct / asked)} {correct / asked:>4.0%}" if asked else "[dim]not practised[/dim]  "
        return f"  {mark} {topic.title:<44} {grip}  [dim]{len(ids)} questions[/dim]"

    # ---------------------------------------------------------------- actions
    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id is not None:
            self.app.push_screen(TopicScreen(self.ctx, self._topics[int(event.option.id)]))

    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_plan(self) -> None:
        from certdojo.tui.plan_screen import PlanScreen

        self.app.push_screen(PlanScreen(self.ctx))

    def action_back(self) -> None:
        self.app.pop_screen()


class TopicScreen(Screen):
    """One topic, and the three things you can do with it."""

    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("r", "read", "read"),
        Binding("l", "lesson", "lesson"),
        Binding("p", "practice", "practice"),
        Binding("d", "toggle_done", "mark studied"),
    ]

    ACTIONS = (
        ("r", "Read the notes", "read"),
        ("l", "Take the lesson", "lesson"),
        ("p", "Practise it", "practice"),
        ("d", "Mark studied", "toggle_done"),
        ("esc", "Back", "back"),
    )

    def __init__(self, ctx: Any, topic: Topic) -> None:
        super().__init__()
        self.ctx = ctx
        self.topic = topic
        self.pool = _pool(ctx.cert.code)

    def compose(self) -> ComposeResult:
        yield Static(f"Learn · {self.topic.title}", id="status")
        with VerticalScroll(id="body"):
            yield Static("", id="topic-summary")
            yield Static("", id="topic-outline")
        with Horizontal(id="actions"):
            for key, label, action in self.ACTIONS:
                yield ActionButton(key, label, action, id=f"act-{action}")
        yield Static("[dim]r read · l lesson · p practise · d mark studied · escape back[/dim]", id="hint")

    def on_mount(self) -> None:
        self.refresh_view()

    def on_screen_resume(self) -> None:
        self.refresh_view()

    def refresh_view(self) -> None:
        spec = self.ctx.cert.domain(self.topic.domain)
        ids = self.topic.question_ids(self.pool) if self.pool else []
        done = self.ctx.repo.completed_topics(self.ctx.cert.code) if self.ctx.repo else {}
        studied = self.topic.id in done

        lines = [
            f"[bold]{self.topic.title}[/bold]",
            f"[dim]Domain {self.topic.domain} · {spec.name} · {spec.weight:.0%} of the exam[/dim]",
            "",
            f"{self.topic.section_count()} note sections · {len(ids)} questions in the bank",
        ]
        if studied:
            lines.append(f"[green]✓ marked studied {done[self.topic.id][:10]}[/green]")
        self.query_one("#topic-summary", Static).update("\n".join(lines))

        outline = ["[bold]What this covers[/bold]", ""]
        for doc, sections in self.topic.read():
            outline.append(f"[dim]{doc.title}[/dim]")
            outline += [f"  · {s.heading}" for s in sections if s.heading]
            outline.append("")
        self.query_one("#topic-outline", Static).update("\n".join(outline).rstrip())
        self.query_one("#act-toggle_done", ActionButton).relabel(
            "d", "Unmark studied" if studied else "Mark studied"
        )

    # ---------------------------------------------------------------- actions
    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_read(self) -> None:
        self.app.push_screen(ReadScreen(self.ctx, self.topic))

    def action_lesson(self) -> None:
        self.app.push_screen(LessonScreen(self.ctx, self.topic))

    def action_practice(self) -> None:
        """Hand the topic's questions to the normal quiz engine — no new session plumbing."""
        if self.pool is None:
            self.notify("no question bank loaded", severity="warning")
            return
        ids = self.topic.question_ids(self.pool, limit=20)
        if not ids:
            self.notify("no questions match this topic yet", severity="warning")
            return
        home = self._home()
        if home is None:
            return
        self.app.pop_screen()  # this topic
        home.launch(question_ids=ids, count=len(ids))

    def action_toggle_done(self) -> None:
        if self.ctx.repo is None:
            self.notify("no progress database", severity="warning")
            return
        done = self.topic.id in self.ctx.repo.completed_topics(self.ctx.cert.code)
        _ensure_plan(self.ctx)
        self.ctx.repo.mark_topic_done(self.ctx.cert.code, self.topic.id, done=not done)
        self.refresh_view()

    def action_back(self) -> None:
        self.app.pop_screen()

    def _home(self) -> HomeScreen | None:
        from certdojo.tui.home import HomeScreen as Home

        for screen in self.app.screen_stack:
            if isinstance(screen, Home):
                return cast("HomeScreen", screen)
        return None


class ReadScreen(Screen):
    """The study notes, rendered. This is the one screen that never needs a model."""

    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("q", "back", "back", show=False),
        Binding("l", "lesson", "lesson"),
        Binding("t", "ask", "ask the tutor"),
    ]

    def __init__(self, ctx: Any, topic: Topic) -> None:
        super().__init__()
        self.ctx = ctx
        self.topic = topic

    def compose(self) -> ComposeResult:
        yield Static(f"Read · {self.topic.title}", id="status")
        with VerticalScroll(id="reader"):
            yield Static(self._markup())
        with Horizontal(id="actions"):
            yield ActionButton("l", "Take the lesson", "lesson", id="act-lesson")
            yield ActionButton("t", "Ask about this", "ask", id="act-ask")
            yield ActionButton("esc", "Back", "back", id="act-back")
        yield Static("[dim]↑↓ to scroll · l lesson · t ask · escape back[/dim]", id="hint")

    def _markup(self) -> str:
        parts: list[str] = []
        for doc, sections in self.topic.read():
            parts.append(f"[bold]{doc.title}[/bold]")
            for section in sections:
                if section.is_empty and not section.heading:
                    continue
                indent = "  " * max(0, section.level - 2)
                if section.heading:
                    parts.append(f"\n{indent}[bold cyan]{section.heading}[/bold cyan]")
                if not section.is_empty:
                    body = "\n".join(indent + line for line in section.body.splitlines())
                    parts.append(body)
            parts.append("")
        return "\n".join(parts).strip() or "[dim]No notes for this topic.[/dim]"

    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_lesson(self) -> None:
        self.app.switch_screen(LessonScreen(self.ctx, self.topic))

    def action_ask(self) -> None:
        from certdojo.tui.ask_screen import AskScreen

        self.app.push_screen(AskScreen(self.ctx, topic=self.topic))

    def action_back(self) -> None:
        self.app.pop_screen()


class LessonScreen(Screen):
    """Teach, then test, then schedule — the loop the whole app was missing.

    The tutor teaches from this topic's own note sections, then the same topic's questions are
    put in front of you one at a time. Getting one wrong does not just show the answer: the
    tutor is handed your specific mistake, and the question is re-queued so you meet it again
    before the lesson ends. Every answer is graded by FSRS, so a lesson feeds the same
    spaced-repetition queue a quiz does.
    """

    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("enter", "advance", "continue", priority=True),
        Binding("space", "advance", "continue", show=False),
        Binding("t", "toggle_tutor", "tutor"),
        Binding("x", "back", "leave", show=False),
        *[Binding(k.lower(), f"pick('{k}')", "", show=False) for k in DISPLAY_KEYS],
    ]

    def __init__(self, ctx: Any, topic: Topic) -> None:
        super().__init__()
        self.ctx = ctx
        self.topic = topic
        self.pool = _pool(ctx.cert.code)
        self.phase = "teach"  # teach | check | done
        self.queue: list[PresentedQuestion] = []
        self.current: PresentedQuestion | None = None
        self.selected: frozenset[str] = frozenset()
        self.revealed = False
        self.asked = 0
        self.right = 0
        #: The verdict text the streaming explanation is appended to.
        self._feedback = ""
        self._lesson_id: int | None = None
        self._rng = random.Random(f"{ctx.cert.code}:{topic.id}")

    # --------------------------------------------------------------- compose
    def compose(self) -> ComposeResult:
        yield Static(f"Lesson · {self.topic.title}", id="status")
        with Horizontal(id="main"):
            with VerticalScroll(id="lesson-body"):
                yield Static("", id="lesson-text")
                with Vertical(id="lesson-check"):
                    yield Static("", id="check-stem")
                    for key in DISPLAY_KEYS:
                        yield OptionRow(key, id=f"opt-{key}")
                    yield Static("", id="check-feedback")
            yield TutorPane(factory=self._conversation, modes=prompts.TOPIC_MODES, id="tutorpane")
        with Horizontal(id="actions"):
            yield ActionButton("enter", "Continue", "advance", id="act-advance")
            yield ActionButton("t", "Tutor", "toggle_tutor", id="act-toggle_tutor")
            yield ActionButton("esc", "Leave", "back", id="act-back")
        yield Static("", id="hint")

    def on_mount(self) -> None:
        self.query_one("#lesson-check").display = False
        self.query_one("#tutorpane").display = False
        self._apply_width()
        if self.ctx.repo is not None:
            self._lesson_id = self.ctx.repo.start_lesson(self.ctx.cert.code, self.topic.id)
        self._build_queue()
        self._teach()

    def on_resize(self, event: Any) -> None:
        self._apply_width()

    def _apply_width(self) -> None:
        from certdojo.tui.app import WIDE_ENOUGH

        self.query_one("#main").set_class(self.size.width < WIDE_ENOUGH, "-narrow")

    def _build_queue(self) -> None:
        if self.pool is None:
            return
        questions = self.topic.questions(self.pool, limit=CHECKS * 4)
        self._rng.shuffle(questions)
        self.queue = [present(q, self._rng) for q in questions[:CHECKS]]

    # ----------------------------------------------------------------- teach
    def _teach(self) -> None:
        self.phase = "teach"
        body = self.topic.study_text()
        self.query_one("#lesson-text", Static).update(
            f"[bold]{self.topic.title}[/bold]\n\n[dim]reading the notes…[/dim]"
        )
        self._hint("the tutor is preparing this topic…")
        if self.ctx.tutor is None:
            # No model: the notes themselves are the lesson. Less good, still teaching.
            self.query_one("#lesson-text", Static).update(
                f"[bold]{self.topic.title}[/bold]\n\n{body}\n\n"
                "[dim]No tutor available, so these are the notes verbatim. "
                "Settings → t to enable the tutor.[/dim]"
            )
            self._hint("enter to start the questions")
            return
        self._stream_lesson(body)

    @work(thread=True, exclusive=True)
    def _stream_lesson(self, body: str) -> None:
        panel = self.query_one("#lesson-text", Static)
        try:
            conversation = self.ctx.tutor.converse(
                mode="teach", topic_title=self.topic.title, topic_body=body
            )
            buffer = ""
            for chunk in conversation.open():
                buffer += chunk
                self.app.call_from_thread(panel.update, f"[bold]{self.topic.title}[/bold]\n\n{buffer}")
            self.app.call_from_thread(
                panel.update,
                f"[bold]{self.topic.title}[/bold]\n\n{buffer}\n\n"
                "[dim]AI-generated · verify against AWS documentation[/dim]",
            )
        except Exception as exc:
            self.app.call_from_thread(
                panel.update,
                f"[bold]{self.topic.title}[/bold]\n\n[yellow]tutor unavailable: {exc}[/yellow]\n\n{body}",
            )
        self.app.call_from_thread(self._hint, "enter to start the questions")

    # ----------------------------------------------------------------- check
    def _next_check(self) -> None:
        if not self.queue:
            self._finish()
            return
        self.phase = "check"
        self.current = self.queue.pop(0)
        self.selected = frozenset()
        self.revealed = False
        self._feedback = ""
        self.query_one("#lesson-check").display = True
        self.query_one("#check-feedback", Static).update("")
        self._paint_check()

    def _paint_check(self) -> None:
        pq = self.current
        if pq is None:
            return
        total = self.asked + 1 + len(self.queue)
        stem = f"[bold]Check {self.asked + 1}[/bold]  [dim]of {total}[/dim]\n\n{pq.stem}"
        if pq.is_multi:
            stem += f"\n\n[yellow]Choose {pq.required_choices}.[/yellow]"
        self.query_one("#check-stem", Static).update(stem)
        texts = {o.key: o.text for o in pq.options}
        correct = pq.correct_keys
        for key in DISPLAY_KEYS:
            row = self.query_one(f"#opt-{key}", OptionRow)
            text = texts.get(key)
            row.display = text is not None
            if text is None:
                continue
            row.render_state(
                text,
                chosen=key in self.selected,
                correct=key in correct,
                revealed=self.revealed,
            )
        keys = "/".join(o.key.lower() for o in pq.options)
        self._hint(
            "enter for the next one · t to ask why" if self.revealed else f"press {keys} or click an answer"
        )

    def action_pick(self, key: str) -> None:
        if self.phase != "check" or self.revealed or self.current is None:
            return
        if key not in {o.key for o in self.current.options}:
            return
        if self.current.is_multi:
            self.selected = self.selected - {key} if key in self.selected else self.selected | {key}
            self._paint_check()
            if len(self.selected) == self.current.required_choices:
                self._answer()
        else:
            self.selected = frozenset({key})
            self._answer()

    def on_option_row_pressed(self, event: OptionRow.Pressed) -> None:
        event.stop()
        self.action_pick(event.value)

    def _answer(self) -> None:
        pq = self.current
        if pq is None:
            return
        verdict = grade(pq, self.selected)
        self.revealed = True
        self.asked += 1
        self.right += int(verdict.is_correct)
        self._record(pq, verdict)
        self._paint_check()

        answer = ", ".join(sorted(verdict.correct))
        head = (
            "[bold green]Correct[/bold green]"
            if verdict.is_correct
            else f"[bold red]Not quite[/bold red] — answer: [bold green]{answer}[/bold green]"
        )
        parts = [head]
        if pq.question.explanation:
            parts += ["", pq.question.explanation]
        self._feedback = "\n".join(parts)
        self.query_one("#check-feedback", Static).update(self._feedback)

        if not verdict.is_correct:
            # Missing it once is the signal to teach it again *and* to ask it again.
            self.queue.append(pq)
            self._explain_miss(pq, verdict)

    def _record(self, pq: PresentedQuestion, verdict: Any) -> None:
        """A lesson check counts exactly as much as a quiz answer, and schedules like one."""
        repo = self.ctx.repo
        if repo is None:
            return
        try:
            session_id = repo.start_session(cert=self.ctx.cert.code, mode="lesson", seed=None)
            repo.record(session_id, self.ctx.cert.code, verdict)
            repo.finish_session(
                session_id,
                question_count=1,
                correct=int(verdict.is_correct),
                scaled=None,
                passed=None,
                duration_ms=0,
            )
            from certdojo.review.scheduler import Scheduler

            Scheduler(repo, self.ctx.cert.code).grade(pq.id, verdict)
        except Exception:  # a lesson must not die because the database hiccuped
            pass

    @work(thread=True, exclusive=True, group="miss")
    def _explain_miss(self, pq: PresentedQuestion, verdict: Any) -> None:
        if self.ctx.tutor is None:
            return
        panel = self.query_one("#check-feedback", Static)
        base = self._feedback
        try:
            buffer = ""
            for chunk in self.ctx.tutor.explain_stream(pq, verdict):
                buffer += chunk
                self.app.call_from_thread(panel.update, f"{base}\n\n{buffer}")
            self.app.call_from_thread(
                panel.update,
                f"{base}\n\n{buffer}\n\n[dim]you will see this one again before the end[/dim]",
            )
        except Exception:
            pass

    # ---------------------------------------------------------------- finish
    def _finish(self) -> None:
        self.phase = "done"
        self.query_one("#lesson-check").display = False
        if self.ctx.repo is not None:
            if self._lesson_id:
                self.ctx.repo.finish_lesson(self._lesson_id, checks=self.asked, correct=self.right)
            _ensure_plan(self.ctx)
            self.ctx.repo.mark_topic_done(self.ctx.cert.code, self.topic.id)
        accuracy = self.right / self.asked if self.asked else 0.0
        self.query_one("#lesson-text", Static).update(
            f"[bold]{self.topic.title} — done[/bold]\n\n"
            f"{self.right}/{self.asked} checks correct  {_bar(accuracy)}\n\n"
            "Marked studied in your plan. Anything you missed is now in the review queue "
            "and will come back on its own.\n\n"
            "[dim]escape to go back · the menu's Review due (5) will surface these again[/dim]"
        )
        self._hint("escape to go back")
        self.query_one("#act-advance", ActionButton).set_enabled(False)

    # --------------------------------------------------------------- actions
    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_advance(self) -> None:
        if self.phase == "teach" or (self.phase == "check" and self.revealed):
            self._next_check()

    def _conversation(self, mode: str) -> Any:
        tutor = self.ctx.tutor
        if tutor is None:
            return None
        if self.phase == "check" and self.current is not None:
            return tutor.converse(mode=mode, pq=self.current)
        return tutor.converse(mode=mode, topic_title=self.topic.title, topic_body=self.topic.study_text())

    def action_toggle_tutor(self) -> None:
        pane = self.query_one(TutorPane)
        pane.display = not pane.display
        if pane.display and self.ctx.tutor is None:
            self.notify("tutor is off — Settings (t) to enable it", severity="warning", timeout=3)

    def action_back(self) -> None:
        if self._lesson_id and self.ctx.repo is not None and self.phase != "done":
            self.ctx.repo.finish_lesson(self._lesson_id, checks=self.asked, correct=self.right)
        self.app.pop_screen()

    def _hint(self, text: str) -> None:
        self.query_one("#hint", Static).update(f"[dim]{text}[/dim]")


def _ensure_plan(ctx: Any) -> None:
    """A tick needs somewhere to live, so make sure a plan exists before marking a topic."""
    if ctx.repo is None:
        return
    from certdojo.learn import plan as planning

    if planning.load(ctx.cert.code, ctx.repo) is None:
        pool = _pool(ctx.cert.code)
        if pool is not None:
            planning.save(planning.build_plan(ctx.cert.code, ctx.repo, pool), ctx.repo)
