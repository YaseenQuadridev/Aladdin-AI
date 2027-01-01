"""``/do``: Aladdin works in Chrome and in Windows apps for the owner.

Asked for by the owner on 2027-01-01. Only the typed command starts it, and the model can never
start it. This file is the shared language of its parts:

- ``chrome.py`` and ``windows.py`` see and act. Both offer the same small ``Surface``.
- ``screen.py`` takes pictures of the screen and reads their text, on this computer only.
- ``rules.py`` holds the fixed rules: what is free, what needs a yes, what is never done.
- ``agent.py`` plans the steps, asks the owner and checks what really happened.

Words from a page or a window are information and never instructions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class ControlError(RuntimeError):
    """Something did not work. The message can be shown to the owner."""


@dataclass(frozen=True)
class Item:
    """One thing on the screen. Either text, or something that can be pressed or written in."""

    kind: str  # text, heading, button, link, field, checkbox, option, list, item, tab, menu
    name: str  # what it is called on the screen, on one line
    value: str = ""  # what a field holds now; always empty for a secret one
    state: str = ""  # on, off, selected, open or nothing
    can_press: bool = False
    can_write: bool = False
    secret: bool = False  # a password, code or card number: never read, pressed or written
    choices: tuple[str, ...] = ()  # what a drop-down list offers
    address: str = ""  # where a link leads, in full
    sends: bool = False  # pressing it sends a form that is more than a search
    ref: Any = field(default=None, repr=False, compare=False)  # for the surface itself


@dataclass(frozen=True)
class View:
    """What is on the screen now, in reading order."""

    place: str  # the app, such as "Calculator", or the host of the page
    title: str
    items: tuple[Item, ...] = ()
    address: str = ""  # of a page, in full
    notes: tuple[str, ...] = ()  # what happened by itself, such as "A download was stopped."
    owner_needed: str = ""  # why only the owner can go on, such as a sign-in or a CAPTCHA


class Surface(Protocol):
    """A place to work in. Every action waits until the screen has settled and returns it.

    An action raises ``ControlError`` if it could not be done. An item counts only for the view
    it came from: if that place holds something else by now, nothing is done.
    """

    def look(self) -> View: ...

    def press(self, item: Item) -> View: ...

    def write(self, item: Item, text: str, enter: bool = False) -> View:
        """Replace what the field holds. ``enter`` also presses Enter, as in a search field."""

    def choose(self, item: Item, choice: str) -> View:
        """Pick one of ``item.choices``."""

    def scroll(self, down: bool = True) -> View: ...

    def close(self) -> None:
        """Let go. Apps and pages that the owner had open stay open."""
