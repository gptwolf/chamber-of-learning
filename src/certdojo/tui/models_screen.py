"""Model browser: see what fits, switch models, start downloads.

Covers both halves of the optional stack — tutor models served by Ollama, and TTS voices from
the certdojo catalogue — because from the learner's point of view they are the same question:
"what can this machine run, and what do I have to download to get it?"
"""

from __future__ import annotations

from typing import Any

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import OptionList, ProgressBar, Static
from textual.widgets.option_list import Option

from certdojo.modelhub import MODELS, model_status
from certdojo.tune import detect, load_state
from certdojo.tune.profiles import ProfileSelector


class Row:
    """One selectable model, tutor or voice."""

    def __init__(
        self,
        *,
        kind: str,
        name: str,
        size_gb: float,
        note: str,
        installed: bool,
        fits: bool,
        active: bool,
    ) -> None:
        self.kind = kind
        self.name = name
        self.size_gb = size_gb
        self.note = note
        self.installed = installed
        self.fits = fits
        self.active = active

    def render(self) -> str:
        if self.active:
            mark, style = "●", "bold green"
        elif self.installed:
            mark, style = "✓", "green"
        elif not self.fits:
            mark, style = "✗", "red"
        else:
            mark, style = "·", ""
        size = f"{self.size_gb:.1f} GB" if self.size_gb else "—"
        state = "in use" if self.active else "installed" if self.installed else ""
        if not self.fits:
            state = "too big"
        text = f"{mark} {self.name:<24} {size:>8}  {state:<10} {self.note[:52]}"
        return f"[{style}]{text}[/{style}]" if style else text


class ModelsScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("enter", "activate", "download / use"),
        Binding("d", "download", "download"),
        Binding("u", "use", "use this model"),
        Binding("r", "reload", "refresh"),
    ]

    def __init__(self, ctx: Any) -> None:
        super().__init__()
        self.ctx = ctx
        self.rows: list[Row] = []
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Static("Models", id="status")
        with VerticalScroll(id="body"):
            yield Static("", id="budget")
            yield OptionList(id="menu")
            yield Static("", id="notice")
            yield ProgressBar(id="progress", total=100, show_eta=False)
        yield Static(
            "[dim]enter download or use · d download · u use · r refresh · escape back[/dim]",
            id="hint",
        )

    def on_mount(self) -> None:
        self.query_one("#progress", ProgressBar).display = False
        self.reload()
        self.query_one("#menu", OptionList).focus()

    # ------------------------------------------------------------------ data
    def _profile(self):  # type: ignore[no-untyped-def]
        settings = self.ctx.settings
        state = load_state()
        hardware = (
            state.hw
            if state and state.hardware
            else detect(llm_base_url=settings.tutor_base_url, probe_llm=False)
        )
        selector = ProfileSelector()
        return selector.profile(
            hardware,
            tier=state.tier if state and state.manual else "auto",
            mode=state.mode if state else "full",
        )

    def reload(self) -> None:
        from certdojo.tutor import server

        settings = self.ctx.settings
        profile = self._profile()
        state = server.status(settings.tutor_base_url)
        installed = {m.lower() for m in state.models}
        active = (settings.tutor_model or "").lower()

        self.rows = []
        for model in profile.tutor_all:
            here = any(model.name.lower() in name for name in installed)
            self.rows.append(
                Row(
                    kind="tutor",
                    name=model.name,
                    size_gb=model.size_gb,
                    note=model.note,
                    installed=here,
                    fits=model in profile.tutor_candidates,
                    active=here and (model.name.lower() in active or active in model.name.lower()),
                )
            )
        # Anything pulled that the tier does not list is still usable — show it.
        for name in sorted(state.models):
            if not any(row.name.lower() in name.lower() for row in self.rows):
                self.rows.append(
                    Row(
                        kind="tutor",
                        name=name,
                        size_gb=0.0,
                        note="already on this machine",
                        installed=True,
                        fits=True,
                        active=name.lower() == active,
                    )
                )
        for spec in sorted(MODELS.values(), key=lambda m: m.id):
            status = model_status(spec)
            self.rows.append(
                Row(
                    kind="voice",
                    name=spec.id,
                    size_gb=spec.size_mb / 1024,
                    note=f"{spec.license} · {spec.notes}",
                    installed=bool(status["installed"]),
                    fits=True,
                    active=spec.id == settings.__dict__.get("tts_model", ""),
                )
            )

        options: list[Option] = []
        last_kind = ""
        for index, row in enumerate(self.rows):
            if row.kind != last_kind:
                heading = "Tutor models (Ollama)" if row.kind == "tutor" else "Voices (certdojo)"
                options.append(Option(f"[bold]{heading}[/bold]", disabled=True))
                last_kind = row.kind
            options.append(Option(row.render(), id=str(index)))

        menu = self.query_one("#menu", OptionList)
        menu.clear_options()
        menu.add_options(options)

        server_line = state.describe()
        self.query_one("#budget", Static).update(
            f"tier [bold]{profile.tier}[/bold] · "
            f"[bold]{profile.usable_gb:.1f} GB[/bold] usable for model weights · "
            f"LLM server {server_line}"
        )

    # --------------------------------------------------------------- actions
    def selected_row(self) -> Row | None:
        menu = self.query_one("#menu", OptionList)
        if menu.highlighted is None:
            return None
        option = menu.get_option_at_index(menu.highlighted)
        if option.id is None:
            return None
        return self.rows[int(option.id)]

    def notice(self, text: str) -> None:
        self.query_one("#notice", Static).update(text)

    def action_activate(self) -> None:
        row = self.selected_row()
        if row is None:
            return
        if row.installed:
            self.action_use()
        else:
            self.action_download()

    def action_use(self) -> None:
        row = self.selected_row()
        if row is None:
            return
        if not row.installed:
            self.notice("[yellow]not downloaded yet — press d to fetch it first[/yellow]")
            return
        settings = self.ctx.settings
        if row.kind == "tutor":
            settings.tutor_model = row.name
            settings.tutor_enabled = True
            self.ctx.invalidate()
            if self.ctx.tutor is None:
                settings.tutor_enabled = False
                self.notice(f"[yellow]{row.name} did not respond[/yellow]")
            else:
                self._save({"CERTDOJO_TUTOR_MODEL": row.name, "CERTDOJO_TUTOR_ENABLED": "true"})
                self.notice(f"[green]tutor now using {row.name}[/green]")
        else:
            import os

            os.environ["CERTDOJO_TTS_MODEL"] = row.name
            settings.tts_engine = MODELS[row.name].engine
            self.ctx.invalidate()
            self._save({"CERTDOJO_TTS_MODEL": row.name, "CERTDOJO_TTS_ENGINE": settings.tts_engine})
            self.notice(f"[green]voice now using {row.name}[/green]")
        self.reload()

    def action_download(self) -> None:
        row = self.selected_row()
        if row is None or self._busy:
            return
        if row.installed:
            self.notice("[dim]already downloaded[/dim]")
            return
        if not row.fits:
            self.notice(
                "[yellow]this model is larger than the memory certdojo detected. "
                "Downloading anyway — it may fall back to CPU or fail to load.[/yellow]"
            )
        self._busy = True
        bar = self.query_one("#progress", ProgressBar)
        bar.display = True
        bar.update(total=100, progress=0)
        self.notice(f"downloading {row.name} …")
        if row.kind == "tutor":
            self._pull_tutor(row.name)
        else:
            self._pull_voice(row.name)

    @work(thread=True, exclusive=True)
    def _pull_tutor(self, name: str) -> None:
        from certdojo.tutor import server

        try:
            for update in server.pull_stream(name, self.ctx.settings.tutor_base_url):
                self.app.call_from_thread(self._progress, update.status, update.fraction)
        except server.ServerError as exc:
            self.app.call_from_thread(self._finish, f"[red]{exc}[/red]")
            return
        self.app.call_from_thread(self._finish, f"[green]{name} downloaded[/green]")

    @work(thread=True, exclusive=True)
    def _pull_voice(self, model_id: str) -> None:
        from certdojo.modelhub import ensure_model
        from certdojo.modelhub.download import DownloadError

        def report(filename: str, done: int, total: int) -> None:
            self.app.call_from_thread(self._progress, filename, (done / total) if total else 0.0)

        try:
            ensure_model(model_id, progress=report)
        except DownloadError as exc:
            self.app.call_from_thread(self._finish, f"[red]{exc}[/red]")
            return
        self.app.call_from_thread(self._finish, f"[green]{model_id} downloaded[/green]")

    def _progress(self, status: str, fraction: float) -> None:
        self.query_one("#progress", ProgressBar).update(total=100, progress=fraction * 100)
        self.notice(f"[dim]{status}[/dim]")

    def _finish(self, message: str) -> None:
        self._busy = False
        self.query_one("#progress", ProgressBar).display = False
        self.notice(message)
        self.reload()

    def _save(self, values: dict[str, str]) -> None:
        from pathlib import Path

        from certdojo.tune.envwriter import read_env, write_env

        target = Path.cwd() / ".env"
        merged = read_env(target)
        merged.update(values)
        write_env(target, merged)

    def action_reload(self) -> None:
        self.reload()
        self.notice("[dim]refreshed[/dim]")

    def action_back(self) -> None:
        self.app.pop_screen()
