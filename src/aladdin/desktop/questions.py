"""One question at a time for the owner. Only the window can answer, and no is the safe answer.

A question belongs to one thing and has a number of its own, so that a late click cannot answer
the next one. Every cancel, the stop key included, closes an open question without a yes.
"""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PySide6.QtCore import Property, QObject, Signal, Slot

if TYPE_CHECKING:
    from aladdin.desktop.bridge import Bridge

QUIET_SECONDS = 0.4  # a key or click sooner than this was not meant for the question
_numbers = itertools.count(1)


@dataclass(frozen=True)
class Question:
    title: str
    yes: str
    no: str = "No"
    words: str = ""  # the exact words that would be sent or written
    about: str = ""
    note: str = ""
    wants_text: bool = False
    number: int = field(default_factory=lambda: next(_numbers))


class Questions(QObject):
    changed = Signal()
    asked = Signal()

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(bridge)
        self._bridge = bridge
        self._open: Question | None = None
        self._then: Callable[[str | None], None] = lambda answer: None
        self._shown = 0.0
        self.cancels = 0

    def ask(self, question: Question, then: Callable[[str | None], None]) -> None:
        """Show it. ``then`` gets the typed text, "yes", or ``None`` for no."""
        self._close(None)
        self._open, self._then, self._shown = question, then, time.monotonic()
        self.changed.emit()
        self.asked.emit()

    def ask_and_wait(self, question: Question, cancels: int) -> str | None:
        """For work beside the window. Raises if the work was cancelled since ``cancels``."""
        from aladdin.runtime import RequestCancelled

        answered = threading.Event()
        answers: list[str | None] = []

        def then(answer: str | None) -> None:
            answers.append(answer)
            answered.set()

        self._bridge.tell(lambda: self.ask(question, then) if cancels == self.cancels else None)
        while not answered.wait(0.05):
            if cancels != self.cancels or self._bridge.is_closing:
                break
        if cancels != self.cancels or self._bridge.is_closing:
            raise RequestCancelled("Stopped")
        return answers[0]

    def cancelled(self) -> None:
        """Called at every cancel, from any thread."""
        self.cancels += 1
        self._bridge.tell(lambda: self._close(None))

    @Slot(int, bool, str)
    def reply(self, number: int, yes: bool, text: str) -> None:
        if self._open is None or self._open.number != number:
            return
        if time.monotonic() - self._shown < QUIET_SECONDS:
            return
        self._close((text.strip() or None if self._open.wants_text else "yes") if yes else None)

    def _close(self, answer: str | None) -> None:
        if self._open is None:
            return
        then, self._open = self._then, None
        self.changed.emit()
        then(answer)

    # --- What the card shows ---

    @Property(int, notify=changed)
    def number(self) -> int:
        """0 when nothing is asked."""
        return self._open.number if self._open else 0

    @Property(str, notify=changed)
    def title(self) -> str:
        return self._open.title if self._open else ""

    @Property(str, notify=changed)
    def words(self) -> str:
        return self._open.words if self._open else ""

    @Property(str, notify=changed)
    def about(self) -> str:
        return self._open.about if self._open else ""

    @Property(str, notify=changed)
    def note(self) -> str:
        return self._open.note if self._open else ""

    @Property(str, notify=changed)
    def yes(self) -> str:
        return self._open.yes if self._open else ""

    @Property(str, notify=changed)
    def no(self) -> str:
        return self._open.no if self._open else ""

    @Property(bool, notify=changed)
    def wantsText(self) -> bool:
        return bool(self._open and self._open.wants_text)
