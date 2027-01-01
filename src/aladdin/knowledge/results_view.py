"""The separate results view: the only place where personal text is shown.

The view is closed, or open for one permit. A page is handed over in one step under
Core's lock, after checking that permit again. One writer thread does all drawing, in
order, and clearing is always its last job for a view. No lock is held while the screen
draws, so a slow or paused window cannot delay a logout (design, Section 11.3).

Text goes to the terminal's separate screen, which keeps no scroll history. If the window
has no such screen, nothing is shown.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import unicodedata
from typing import Protocol, TextIO

from aladdin.knowledge.manager import SearchResult
from aladdin.memory.access import AccessControl, Action, Permit

_CLEAR_TRIES = 3
_CLEAR_PAUSE = 0.1
_ZERO_WIDTH_JOINERS = "\u200c\u200d"  # Needed to write Urdu, Hindi and others correctly.


class ViewUnavailable(Exception):
    """This window has no separate screen, so personal text is not shown."""

    def __init__(self) -> None:
        super().__init__("This window cannot show private results safely.")


class Screen(Protocol):
    def available(self) -> bool: ...

    def size(self) -> tuple[int, int]:
        """Width and height in characters."""

    def draw(self, lines: list[str]) -> None:
        """Switch to the separate screen if needed, and replace what is on it."""

    def clear(self) -> None:
        """Erase the separate screen and go back to the normal one."""


class TerminalScreen:
    """The separate screen of the window Aladdin runs in."""

    def __init__(self, output: TextIO | None = None) -> None:
        self._output = output or sys.stdout
        self._active = False

    def available(self) -> bool:
        try:
            return self._output.isatty() and _understands_sequences(self._output)
        except (OSError, ValueError):
            return False

    def size(self) -> tuple[int, int]:
        try:
            columns, rows = os.get_terminal_size(self._output.fileno())
        except (OSError, ValueError):
            return 80, 24
        return columns, rows

    def draw(self, lines: list[str]) -> None:
        start = "" if self._active else "\x1b[?1049h"
        self._active = True
        encoding = self._output.encoding or "utf-8"
        text = "\r\n".join(lines).encode(encoding, "replace").decode(encoding)
        self._output.write(f"{start}\x1b[2J\x1b[H{text}")
        self._output.flush()

    def clear(self) -> None:
        if self._active:
            self._output.write("\x1b[2J\x1b[H\x1b[?1049l")
            self._output.flush()
            self._active = False


def _understands_sequences(output: TextIO) -> bool:
    if os.name != "nt":
        return os.environ.get("TERM", "dumb") != "dumb"
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    handle = msvcrt.get_osfhandle(output.fileno())
    mode = wintypes.DWORD()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    # Applies to this window only, not to Windows settings.
    return bool(mode.value & 0x4 or kernel.SetConsoleMode(handle, mode.value | 0x4))


class ResultsView:
    """Shows pages for one permit at a time."""

    def __init__(self, screen: Screen, access: AccessControl) -> None:
        self._screen = screen
        self._access = access
        self._lock = threading.Lock()
        self._opening = 0  # Goes up with every opening. 0 in _current means closed.
        self._current = 0
        self._jobs: queue.SimpleQueue[tuple[int, list[str] | None]] = queue.SimpleQueue()
        self._idle = threading.Event()
        self._idle.set()
        self._writer: threading.Thread | None = None
        self._left_on_screen = False  # True from a page's drawing until a clearing worked

    def open(self) -> int:
        """Close and clear any earlier view, then open a new one. Returns its number."""
        if not self._screen.available():
            raise ViewUnavailable
        with self._lock:
            self._close_locked()
            self._opening += 1
            self._current = self._opening
            return self._current

    @property
    def is_open(self) -> bool:
        return self._current != 0

    @property
    def is_clear(self) -> bool:
        """Whether nothing is waiting to be drawn or cleared, and no text was left."""
        return self._idle.is_set() and not self._left_on_screen

    def show(self, number: int, lines: list[str], permit: Permit, action: Action) -> bool:
        """Hand one page to the writer. False if this view is no longer open.

        Raises ``AccessDenied`` if the session has ended.
        """

        def hand_over() -> bool:
            with self._lock:
                if self._current != number:
                    return False
                self._put_locked(number, lines)
                return True

        return self._access.commit(permit, action, hand_over)

    def close(self) -> None:
        """Close at once. Never waits for the screen; clearing is the writer's last job."""
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self._current:
            number, self._current = self._current, 0
            self._put_locked(number, None)

    def _put_locked(self, number: int, lines: list[str] | None) -> None:
        self._idle.clear()
        self._jobs.put((number, lines))
        if self._writer is None:
            self._writer = threading.Thread(target=self._write, daemon=True)
            self._writer.start()

    def wait(self, seconds: float) -> bool:
        """Wait until everything handed over is drawn or cleared. False if time ran out."""
        return self._idle.wait(seconds)

    def _write(self) -> None:
        while True:
            number, lines = self._jobs.get()
            try:
                if lines is None:
                    self._clear_screen()
                elif self._current == number:
                    self._left_on_screen = True
                    self._screen.draw(lines)
            except Exception:  # The error could contain the page, so it is not kept.
                self.close()
            lines = None
            with self._lock:
                if self._jobs.empty():
                    self._idle.set()
                    if not self._current:  # closed: the next page starts a new thread
                        self._writer = None
                        return

    def _clear_screen(self) -> None:
        for attempt in range(_CLEAR_TRIES):
            if attempt:
                time.sleep(_CLEAR_PAUSE)
            try:
                self._screen.clear()
                self._left_on_screen = False
                return
            except Exception:  # Tried again. If it never works, is_clear stays false.
                pass


def clean(text: str) -> str:
    """Remove everything that could control the window or reorder what is shown."""
    text = text.replace("\t", "    ").replace("\u2028", "\n").replace("\u2029", "\n")
    return "".join(
        c
        for c in text
        if c == "\n"
        or c in _ZERO_WIDTH_JOINERS
        or unicodedata.category(c) not in ("Cc", "Cf", "Cs")
    )


def _width(character: str) -> int:
    if unicodedata.category(character) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(character) in ("W", "F") else 1


def wrap(text: str, width: int) -> list[str]:
    """Break cleaned text into lines that fit, at spaces where possible."""
    lines = []
    for paragraph in clean(text).split("\n"):
        line, used = "", 0
        for character in paragraph:
            size = _width(character)
            if used + size > width:
                head, space, tail = line.rpartition(" ")
                if character == " " or not space or not head.strip():
                    head, tail = line, ""
                lines.append(head.rstrip())
                line = tail
                used = sum(map(_width, tail))
                if character == " ":
                    continue
            line += character
            used += size
        lines.append(line.rstrip())
    return lines


def layout(results: list[SearchResult], size: tuple[int, int]) -> list[list[str]]:
    """Lay out all pages in advance, each with its sources and a line of help."""
    width, height = max(20, size[0] - 1), max(6, size[1] - 1)
    room = height - 2
    lines: list[str] = []
    for number, result in enumerate(results, 1):
        source = result.document
        title = clean(source.title).replace("\n", " ")
        lines += wrap(f"[{number}] {title} (part {result.position} of {source.chunk_count})", width)
        if source.source_path:
            lines += wrap(f"From: {source.source_path}", width)
        # The mark shows what is document text, so that it cannot pose as another result.
        lines += [f"| {line}" for line in wrap(result.snippet.strip(), width - 2)] + [""]
    if lines:
        lines.pop()  # no empty last page
    if not results:
        lines = wrap("No matching text was found.", width)
    pages = [lines[start : start + room] for start in range(0, len(lines), room)]
    return [
        [*page, "", f"Page {number} of {len(pages)}. n: next, b: back, q: close"[:width]]
        for number, page in enumerate(pages, 1)
    ]


def layout_question(question: str, size: tuple[int, int]) -> list[str]:
    """The search prompt, with the question as typed so far."""
    width, height = max(20, size[0] - 1), max(6, size[1] - 1)
    heading = wrap("Search your documents. Enter: search, Esc: cancel.", width)
    return [*heading, "", *wrap(f"> {question}_", width)[-(height - len(heading) - 1) :]]
