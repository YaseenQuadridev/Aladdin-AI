"""The only way for the owner to search personal documents.

A question can reveal as much as a document, so it gets the same protection. It is typed
on the separate screen, after the permission check, and goes only to the local search. It
is never returned to the caller, so it cannot become a chat message, and it is never
logged. Nothing here is offered to a model as a tool (design, Section 11.1).
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from enum import Enum
from typing import Protocol

from aladdin.knowledge.manager import SEARCH, KnowledgeManager
from aladdin.knowledge.results_view import (
    ResultsView,
    Screen,
    TerminalScreen,
    ViewUnavailable,
    layout,
    layout_question,
)
from aladdin.knowledge.text import MAX_QUESTION_LENGTH
from aladdin.memory.access import AccessControl, AccessDenied, Permit
from aladdin.memory.personal import OutcomeUnknownError

COMMAND = "/search"
_POLL_SECONDS = 0.05
_CLEAR_SECONDS = 5.0
_CLOSE_TRIES = 5
_JOINERS = "\u200c\u200d"  # typed inside Urdu and Persian words
_QUIET_SECONDS = 0.3  # pasted lines arrive much closer together than this


class SearchOutcome(Enum):
    """All the caller learns. It never says what was asked or what was found."""

    FINISHED = "The search is closed."
    REFUSED = "Searching your documents is locked. Nothing was read."
    CANCELLED = "The search was cancelled. Your question was thrown away."
    ENDED = "Aladdin was locked, so the search was closed."
    FAILED = "The search did not work (S1). Your question was thrown away."
    UNKNOWN = "The search ran, but its result could not be recorded, so it is not shown."
    NOT_CLEARED = (
        "The search is closed, but the window could not be cleared. Private text may still be"
        " visible. Please close this window."
    )
    NO_SCREEN = "This window cannot show private results safely, so nothing was searched."


class Keys(Protocol):
    def read(self, seconds: float) -> str | None:
        """One character, ``""`` for a key without one, or ``None`` if time ran out."""

    def discard(self) -> None:
        """Throw away everything typed ahead."""


def is_search_command(line: str) -> bool:
    words = line.split(maxsplit=1)
    return bool(words) and words[0].lower() == COMMAND


def has_extra_text(line: str) -> bool:
    """Whether something followed the command. Core must drop it and say so."""
    return is_search_command(line) and len(line.split(maxsplit=1)) > 1


class SearchScreen:
    """Runs one search from permission check to a cleared screen."""

    def __init__(
        self, manager: KnowledgeManager, access: AccessControl, screen: Screen, keys: Keys
    ) -> None:
        self._manager = manager
        self._access = access
        self._screen = screen
        self._keys = keys
        self.view = ResultsView(screen, access)

    def run(self, limit: int = 10) -> SearchOutcome:
        """Search once. The caller shows ``outcome.value`` and then calls ``return_to_chat``."""
        try:
            permit = self._access.request(SEARCH)
        except AccessDenied:
            return SearchOutcome.REFUSED
        outcome = SearchOutcome.FAILED
        # A logout closes the view itself, even while a slow search is still running.
        stop_watching = self._access.on_end(self.view.close)
        try:
            outcome = self._search(permit, limit)
        except ViewUnavailable:
            outcome = SearchOutcome.NO_SCREEN
        except AccessDenied:
            outcome = SearchOutcome.ENDED
        except KeyboardInterrupt:
            outcome = SearchOutcome.CANCELLED
        except OutcomeUnknownError:
            outcome = SearchOutcome.UNKNOWN
        except Exception:  # The original error can contain the question.
            outcome = SearchOutcome.FAILED
        finally:
            stop_watching()
            cleared = self._close_view()
        return outcome if cleared else SearchOutcome.NOT_CLEARED

    def _close_view(self) -> bool:
        """Close and clear, also when Ctrl+C is pressed again. Says whether it worked."""
        for _ in range(_CLOSE_TRIES):
            try:
                self.view.close()
                self.view.wait(_CLEAR_SECONDS)
                break
            except KeyboardInterrupt:
                continue
        return self.view.is_clear

    def return_to_chat(self, show: Callable[[str], None]) -> None:
        """Wait for Enter alone before the chat accepts text again.

        A question typed without noticing that the search was refused or closed also ends
        with Enter. It is thrown away as a whole, and the wait goes on, so that no part of
        it can become a chat message (design 11.1, test A20).
        """
        self._keys.discard()
        show("Press Enter to go back to the chat.")
        try:
            while not self._enter_alone():
                show("What you typed was thrown away. Press Enter alone to go back to the chat.")
        except KeyboardInterrupt:
            pass  # Ctrl+C goes back too
        self._keys.discard()

    def _enter_alone(self) -> bool:
        """Read up to the next Enter and the quiet moment after it. Nothing is kept."""
        typed = False
        while (key := self._keys.read(_POLL_SECONDS)) not in ("\r", "\n"):
            typed = typed or bool(key)
        while (key := self._keys.read(_QUIET_SECONDS)) is not None:
            typed = typed or key not in ("", "\r", "\n")
        return not typed

    def _search(self, permit: Permit, limit: int) -> SearchOutcome:
        number = self.view.open()
        self._keys.discard()
        question = self._ask(number, permit)
        if question is None:
            return SearchOutcome.FAILED
        if not question:
            return SearchOutcome.CANCELLED
        results = self._manager.search(question, limit, permit)
        question = ""
        self._keys.discard()  # Keys typed during the search must not turn pages.
        size, page = self._screen.size(), 0
        pages = layout(results, size)
        while self.view.show(number, pages[page], permit, SEARCH):
            key = self._next_key(permit).lower()
            if key in ("q", "\x1b", "\x03"):
                return SearchOutcome.FINISHED
            if key in ("n", " ", "\r"):
                page = min(page + 1, len(pages) - 1)
            elif key == "b":
                page = max(page - 1, 0)
            if size != self._screen.size():  # The window changed, so the pages do too.
                size = self._screen.size()
                pages = layout(results, size)
                page = min(page, len(pages) - 1)
        return SearchOutcome.FAILED

    def _ask(self, number: int, permit: Permit) -> str | None:
        """The question, an empty text if it was cancelled, or None if the screen broke."""
        question = ""
        while self.view.show(
            number, layout_question(question, self._screen.size()), permit, SEARCH
        ):
            key = self._next_key(permit)
            if key in ("\r", "\n"):
                return question.strip()
            if key in ("\x1b", "\x03"):
                return ""
            if key in ("\b", "\x7f"):
                question = question[:-1]
            elif len(question) < MAX_QUESTION_LENGTH and (
                key.isprintable() or key in _JOINERS or _is_half(key)
            ):
                question = _join_halves(question + key)
        return None

    def _next_key(self, permit: Permit) -> str:
        """Wait for a key, and stop waiting as soon as the session ends."""
        while True:
            self._access.check(permit, SEARCH)
            key = self._keys.read(_POLL_SECONDS)
            if key:
                self._access.check(permit, SEARCH)
                return key


def _is_half(key: str) -> bool:
    return len(key) == 1 and 0xD800 <= ord(key) <= 0xDFFF


def _join_halves(text: str) -> str:
    """Windows sends some characters, such as emoji, as two keys. Put them together."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


_last_lock = threading.Lock()
_last_view: ResultsView | None = None


def create_search_screen(manager: KnowledgeManager, access: AccessControl) -> SearchScreen:
    """The search screen for Aladdin's own window, on Windows."""
    if os.name != "nt":
        raise ViewUnavailable
    from aladdin.knowledge.windows_keys import WindowsKeys

    search = SearchScreen(manager, access, TerminalScreen(), WindowsKeys())
    _take_over(search.view)
    return search


def _take_over(view: ResultsView) -> None:
    """One view at a time: a late clearing of the last one would uncover the new one."""
    global _last_view
    with _last_lock:
        if _last_view is not None and not _last_view.is_clear:
            raise ViewUnavailable
        _last_view = view
