"""The study plan as a checklist you can click.

The order is arithmetic over your own attempt history (see :mod:`certdojo.learn.plan`), so
this screen makes no decisions of its own — it renders the plan, lets you tick items off, and
sends you into a lesson. Rebuilding re-scores from the latest stats but keeps your ticks:
what you have studied is a fact about you, the ordering is only a suggestion.
"""

from __future__ import annotations

from typing import Any

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from certdojo.core.bank import BankError, load_pool
from certdojo.learn import plan as planning
from certdojo.learn.topics import topic_by_id
from certdojo.tui.widgets import ActionButton


class PlanScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("q", "back", "back", show=False),
        Binding("r", "rebuild", "rebuild"),
        Binding("space", "toggle_done", "tick / untick"),
        Binding("c", "coach", "ask the tutor to re-order"),
    ]

    ACTIONS = (
        ("enter", "Study this", "study"),
        ("space", "Tick", "toggle_done"),
        ("r", "Rebuild", "rebuild"),
        ("c", "Re-order with the tutor", "coach"),
        ("esc", "Back", "back"),
    )

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx
        self.plan: planning.Plan | None = None

    def compose(self) -> ComposeResult:
        yield Static("My plan", id="status")
        with VerticalScroll(id="body"):
            yield Static("", id="plan-summary")
            yield OptionList(id="plan-list")
            yield Static("", id="notice")
        with Horizontal(id="actions"):
            for key, label, action in self.ACTIONS:
                yield ActionButton(key, label, action, id=f"act-{action}")
        yield Static(
            "[dim]enter to study · space to tick · r rebuild · c re-order · escape back[/dim]",
            id="hint",
        )

    def on_mount(self) -> None:
        self.reload()
        self.query_one("#plan-list", OptionList).focus()

    def on_screen_resume(self) -> None:
        self.reload()

    # -------------------------------------------------------------- rendering
    def reload(self, *, rebuild: bool = False) -> None:
        try:
            pool = load_pool(self.ctx.cert.code)
        except BankError as exc:
            self.query_one("#plan-summary", Static).update(f"[yellow]{exc}[/yellow]")
            return
        self.plan = planning.current(self.ctx.cert.code, self.ctx.repo, pool, rebuild=rebuild)
        self.refresh_list()

    def refresh_list(self) -> None:
        plan = self.plan
        listing = self.query_one("#plan-list", OptionList)
        listing.clear_options()
        if plan is None or not plan.items:
            self.query_one("#plan-summary", Static).update("[dim]nothing planned yet[/dim]")
            return

        done, total = len(plan.done), len(plan.items)
        width = 30
        filled = round(plan.progress * width)
        next_up = plan.next_up
        lines = [
            f"[bold]{done}/{total}[/bold] topics studied  "
            f"[green]{'█' * filled}[/green]{'░' * (width - filled)}  {plan.progress:.0%}",
        ]
        if next_up is not None:
            lines.append(f"[bold]Next:[/bold] {next_up.title}  [dim]{next_up.reason}[/dim]")
        else:
            lines.append("[green]Every topic studied. Now drill: Review due on the menu.[/green]")
        self.query_one("#plan-summary", Static).update("\n".join(lines))

        options = []
        for item in plan.items:
            mark = "[green]✓[/green]" if item.done else f"[dim]{item.position:2}[/dim]"
            title = f"[dim]{item.title}[/dim]" if item.done else item.title
            arrow = "[bold cyan]▸[/bold cyan]" if item is next_up else " "
            options.append(
                Option(
                    f"{arrow} {mark}  {title:<46} [dim]d{item.domain} · {item.reason}[/dim]",
                    id=item.topic_id,
                )
            )
        listing.add_options(options)
        # Options added after mount leave `highlighted` at None, so enter and space would have
        # nothing to act on until you pressed an arrow key first.
        listing.highlighted = 0

    def _selected_topic_id(self) -> str | None:
        listing = self.query_one("#plan-list", OptionList)
        index = listing.highlighted
        if index is None or self.plan is None:
            return None
        return self.plan.items[index].topic_id

    # ---------------------------------------------------------------- actions
    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            self._study(event.option.id)

    def on_action_button_pressed(self, event: ActionButton.Pressed) -> None:
        event.stop()
        getattr(self, f"action_{event.value}")()

    def action_study(self) -> None:
        topic_id = self._selected_topic_id()
        if topic_id:
            self._study(topic_id)

    def _study(self, topic_id: str) -> None:
        from certdojo.tui.learn_screen import LessonScreen

        topic = topic_by_id(self.ctx.cert.code, topic_id)
        if topic is None:
            self.notify(f"{topic_id} is not in the topic map", severity="warning")
            return
        self.app.push_screen(LessonScreen(self.ctx, topic))

    def action_toggle_done(self) -> None:
        topic_id = self._selected_topic_id()
        if topic_id is None or self.ctx.repo is None or self.plan is None:
            return
        item = self.plan.item(topic_id)
        if item is None:
            return
        self.ctx.repo.mark_topic_done(self.ctx.cert.code, topic_id, done=not item.done)
        listing = self.query_one("#plan-list", OptionList)
        index = listing.highlighted
        self.reload()
        if index is not None:
            listing.highlighted = index

    def action_rebuild(self) -> None:
        self.reload(rebuild=True)
        self.query_one("#notice", Static).update(
            "[dim]re-scored from your latest attempts — ticks kept[/dim]"
        )

    def action_coach(self) -> None:
        if self.ctx.tutor is None:
            self.query_one("#notice", Static).update(
                "[yellow]no tutor available — press s on the menu to start one[/yellow]"
            )
            return
        self.query_one("#notice", Static).update("[dim]asking the tutor what to prioritise…[/dim]")
        self._coach()

    @work(thread=True, exclusive=True)
    def _coach(self) -> None:
        """Let the tutor re-order the plan from the sessions it has seen.

        Advisory only: :func:`refine_plan` can promote topics that already exist and nothing
        else, so a confused model costs you a worse ordering and never a wrong plan.
        """
        notice = self.query_one("#notice", Static)
        repo, cert = self.ctx.repo, self.ctx.cert.code
        if repo is None or self.plan is None:
            return
        try:
            from certdojo.cli import stats_view

            progress = stats_view.gather(cert, repo)
            weak = ", ".join(
                self.ctx.cert.domain(d).name for d in getattr(progress, "weak_domains", []) or []
            )
            summary = (
                f"The learner has made {progress.attempts} attempts, readiness {progress.readiness:.0%}."
            )
            if weak:
                summary += f" Weakest domains: {weak}."
            conversation = self.ctx.tutor.converse(
                mode="teach", topic_title=f"{self.ctx.cert.name} study priorities"
            )
            advice = "".join(
                conversation.ask(
                    f"{summary} Name the three topics this learner should study next, "
                    "one per line, using the exact topic names from the study notes. "
                    "No explanation."
                )
            )
        except Exception as exc:
            self.app.call_from_thread(notice.update, f"[yellow]tutor unavailable: {exc}[/yellow]")
            return

        plan, promoted = planning.refine_plan(self.plan, advice, cert=cert)
        planning.save(plan, repo)
        message = (
            f"[dim]moved to the front: {', '.join(promoted)}[/dim]"
            if promoted
            else "[dim]the tutor named nothing already in your plan — order unchanged[/dim]"
        )
        self.app.call_from_thread(self.reload)
        self.app.call_from_thread(notice.update, message)

    def action_back(self) -> None:
        self.app.pop_screen()
