"""Small clickable primitives shared by every screen.

Textual's own ``Button`` is three rows tall and takes focus, which is wrong for a keyboard-
first app that is now also mouse-driven: the pointer should be an alternative to the hotkey,
never a replacement for it. These are one-line widgets that post a message on click and leave
focus where it was, so every existing binding keeps working untouched.

Each subclass declares its own ``Pressed`` message rather than sharing one. Textual derives a
handler name from the class that *defines* the message, so a shared message would land every
click — an answer choice, a mode chip, a toolbar verb — in one handler that then has to guess
which it was.
"""

from __future__ import annotations

from typing import Any

from textual import events
from textual.message import Message
from textual.widgets import Static


class _Clickable(Static):
    """A line of text that reports a value when clicked."""

    #: Set by each subclass to its own Message type.
    PRESSED: type[Message]

    def __init__(self, label: str, value: str, **kwargs: Any) -> None:
        super().__init__(label, **kwargs)
        self.value = value
        self.click_enabled = True

    def on_click(self, event: events.Click) -> None:
        event.stop()
        if self.click_enabled:
            self.post_message(self.PRESSED(self, self.value))  # type: ignore[call-arg]

    def set_enabled(self, enabled: bool) -> None:
        self.click_enabled = enabled
        self.set_class(not enabled, "-off")


class Chip(_Clickable):
    """A mode selector: one of a mutually exclusive row."""

    DEFAULT_CLASSES = "chip"

    class Pressed(Message):
        def __init__(self, chip: Chip, value: str) -> None:
            super().__init__()
            self.chip = chip
            self.value = value

        @property
        def control(self) -> Chip:
            return self.chip

    PRESSED = Pressed

    def set_active(self, active: bool) -> None:
        self.set_class(active, "-active")


class ActionButton(_Clickable):
    """A verb the learner can click instead of pressing its key."""

    DEFAULT_CLASSES = "action"

    class Pressed(Message):
        def __init__(self, button: ActionButton, value: str) -> None:
            super().__init__()
            self.button = button
            self.value = value

        @property
        def control(self) -> ActionButton:
            return self.button

    PRESSED = Pressed

    def __init__(self, key: str, label: str, value: str, **kwargs: Any) -> None:
        super().__init__(_face(key, label), value, **kwargs)
        self.key = key
        self.label_text = label

    def relabel(self, key: str, label: str) -> None:
        self.key, self.label_text = key, label
        self.update(_face(key, label))


class OptionRow(_Clickable):
    """One answer choice. Clicking it is exactly equivalent to pressing its letter."""

    DEFAULT_CLASSES = "option"

    class Pressed(Message):
        def __init__(self, row: OptionRow, value: str) -> None:
            super().__init__()
            self.row = row
            self.value = value

        @property
        def control(self) -> OptionRow:
            return self.row

    PRESSED = Pressed

    def __init__(self, key: str, **kwargs: Any) -> None:
        super().__init__("", key, **kwargs)
        self.option_key = key

    def render_state(self, text: str, *, chosen: bool, correct: bool, revealed: bool) -> None:
        """Paint one row. ``correct`` is only meaningful once ``revealed``."""
        if not revealed:
            prefix = "●" if chosen else "○"
        elif correct:
            prefix = "✓"
        elif chosen:
            prefix = "✗"
        else:
            prefix = " "
        self.update(f"{prefix} {self.option_key}. {text}")
        self.set_class(chosen and not revealed, "-selected")
        self.set_class(revealed and correct, "-correct")
        self.set_class(revealed and chosen and not correct, "-wrong")
        self.set_class(revealed and not correct and not chosen, "-muted")
        self.click_enabled = not revealed


class SettingRow(_Clickable):
    """A toggle in Settings: hotkey, label, state, and what it currently points at."""

    DEFAULT_CLASSES = "setting"

    class Pressed(Message):
        def __init__(self, row: SettingRow, value: str) -> None:
            super().__init__()
            self.row = row
            self.value = value

        @property
        def control(self) -> SettingRow:
            return self.row

    PRESSED = Pressed

    def __init__(self, key: str, label: str, action: str, **kwargs: Any) -> None:
        super().__init__("", action, **kwargs)
        self.key = key
        self.label_text = label

    def render_state(self, on: bool | None, detail: str) -> None:
        """``on`` is None for rows that do something rather than toggle something."""
        if on is None:
            mark = "   "
        elif on:
            mark = "[green]on [/green]"
        else:
            mark = "[dim]off[/dim]"
        self.update(f"  [bold]{self.key}[/bold]  {self.label_text:26} {mark}   [dim]{detail}[/dim]")


def _face(key: str, label: str) -> str:
    return f" [bold]{key}[/bold] {label} " if key else f" {label} "
