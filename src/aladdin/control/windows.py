"""Windows apps for ``/do``: open them, read their windows, press and write in them.

The work is done by ``windows_worker.cs``, a small program that uses only parts of Windows. It is
a process of its own so that the owner's stop key can end it in the middle of an action.
Nothing here goes online, is saved or is written to a log.
"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from aladdin.control import ControlError, Item, View
from aladdin.control.rules import blocked_program, is_secret_name

_WORKER = Path(__file__).with_name("windows_worker.cs")
_PARTS = (
    "UIAutomationClient,UIAutomationTypes,WindowsBase,System.Core,Microsoft.CSharp,"
    "System.Web.Extensions"
)
_START_SECONDS = 60
_WORK_SECONDS = 30
_OPEN_SECONDS = 30
_SETTLE_SECONDS = 4.0  # a clock or a video never stands still
_LOAD_SECONDS = 15.0  # for an app that has just been opened
_PAUSE = 0.15  # between two looks at a window that may still be changing
_TICK = 0.05  # how often the owner's stop key is checked

# Windows itself. The Run box and the address bar of a folder window can start any program.
_SHELL = {
    "explorer", "rundialog", "searchapp", "searchhost", "shellexperiencehost",
    "startmenuexperiencehost", "textinputhost",
}  # fmt: skip
_FRAME = "applicationframehost"  # draws the window of a store app, but is not the app
_STORE_APP = re.compile(r"[\w.-]+_[a-z0-9]{13}![\w.-]+", re.IGNORECASE)

_KINDS = {
    "Button": "button", "SplitButton": "button", "Hyperlink": "link", "Edit": "field",
    "Document": "field", "CheckBox": "checkbox", "RadioButton": "option", "ComboBox": "list",
    "ListItem": "item", "DataItem": "item", "TreeItem": "item", "TabItem": "tab",
    "MenuItem": "menu", "Header": "heading", "HeaderItem": "heading",
}  # fmt: skip
_HOLDERS = {"ComboBox", "Document", "Edit", "Spinner"}
_ASKS = {
    "logonui": "The laptop is locked.",
    "consent": "Windows asks whether a program may change this laptop.",
    "credentialuibroker": "Windows asks for a password or PIN.",
}
# Copy and paste are left out on purpose: the clipboard belongs to the owner.
_KEYS = {
    "enter": [0x0D], "esc": [0x1B], "tab": [0x09], "shift+tab": [0x10, 0x09], "space": [0x20],
    "backspace": [0x08], "delete": [0x2E], "up": [0x26], "down": [0x28], "left": [0x25],
    "right": [0x27], "home": [0x24], "end": [0x23], "page up": [0x21], "page down": [0x22],
    "ctrl+a": [0x11, 0x41], "ctrl+f": [0x11, 0x46], "ctrl+n": [0x11, 0x4E],
    "ctrl+s": [0x11, 0x53], "ctrl+y": [0x11, 0x59], "ctrl+z": [0x11, 0x5A],
}  # fmt: skip
KEYS = tuple(_KEYS)


@dataclass(frozen=True)
class OpenWindow:
    """A window that may be used. ``id`` is how Windows counts it."""

    title: str
    programs: tuple[str, ...]
    id: int


@dataclass(frozen=True)
class _App:
    id: str
    name: str
    target: str  # the program file, or nothing for a store app


class Windows:
    """A ``Surface`` that works in one window at a time. Use it from one thread.

    ``check`` raises if the owner pressed the stop key. It is called before every action and while
    waiting, and then the worker is ended at once.
    """

    def __init__(
        self, check: Callable[[], None] = lambda: None, command: list[str] | None = None
    ) -> None:
        self._check = check
        self._command = command or _worker_command()
        self._process: subprocess.Popen[bytes] | None = None
        self._answers: queue.Queue[bytes | None] = queue.Queue()
        self._apps: dict[str, _App] | None = None
        self._window = 0
        self._programs: tuple[str, ...] = ()
        self._place = ""
        self._is_frame = False
        self._looks = 0
        self._view: View | None = None

    # --- apps and windows -----------------------------------------------------------------

    def apps(self) -> list[str]:
        """The names in the Start menu that may be opened."""
        return sorted(self._start_menu(), key=str.casefold)

    def open(self, name: str) -> View:
        """Open an app by its exact name, or go to its window if it is already open."""
        app = self._start_menu().get(name)
        if app is None:
            raise ControlError(f"No app called {name!r} may be opened.")
        before = self._raw_windows()[0]
        for window in before:  # the one used last comes first
            if _belongs(window, app):
                return self._go_to(window["window"], app.name)
        known = {window["window"] for window in before}
        self._ask("open", app=app.id)
        deadline = time.monotonic() + _OPEN_SECONDS
        while time.monotonic() < deadline:
            self._wait(_PAUSE)
            windows, asks = self._raw_windows()
            if asks:
                self._leave()
                return View(app.name, "", owner_needed=_ASKS[asks])
            new = [window for window in windows if window["window"] not in known]
            for window in new:
                if _belongs(window, app) or _resembles(window, app):
                    return self._go_to(window["window"], app.name, is_new=True)
        raise ControlError(f"{app.name} did not show a window.")

    def windows(self) -> list[OpenWindow]:
        """The open windows that may be used. The one used last comes first."""
        return [
            OpenWindow(window["title"], _programs(window), window["window"])
            for window in self._raw_windows()[0]
            if not _problem(window)
        ]

    def use(self, window: OpenWindow) -> View:
        """Work in this window from now on."""
        return self._go_to(window.id, "")

    def close_window(self) -> View:
        """Close the window, as its X does. The app may ask whether to save first."""
        self._ask("close", window=self._allowed())
        return self._settled()

    @property
    def window(self) -> int:
        """How Windows counts the window in use, or 0."""
        return self._window

    @property
    def programs(self) -> tuple[str, ...]:
        """The programs and app ids of the window in use, in lower case."""
        return self._programs

    # --- the surface ----------------------------------------------------------------------

    def look(self) -> View:
        return self._read(self._allowed())

    def press(self, item: Item) -> View:
        if not item.can_press:
            raise ControlError("This item cannot be pressed.")
        return self._act("press", item)

    def write(self, item: Item, text: str, enter: bool = False) -> View:
        if not item.can_write:
            raise ControlError("Nothing can be written there.")
        text = text.replace("\r\n", "\n")
        if any(ord(letter) < 32 and letter not in "\n\t" for letter in text):
            raise ControlError("The text has signs that cannot be written.")
        return self._act("write", item, text=text, enter=enter)

    def choose(self, item: Item, choice: str) -> View:
        if choice not in item.choices:
            raise ControlError("The list does not offer this choice.")
        return self._act("choose", item, choice=choice)

    def scroll(self, down: bool = True) -> View:
        moved = self._ask("scroll", window=self._allowed(), down=down)
        return self._settled() if moved else self._settled("It cannot scroll further.")

    def keys(self, name: str) -> View:
        """Press one of ``KEYS``."""
        if name not in _KEYS:
            raise ControlError("This key is not one of the allowed keys.")
        self._ask("keys", window=self._allowed(), keys=_KEYS[name])
        return self._settled()

    def click(self, x: int, y: int) -> View:
        """Click a place in the window, counted from its top left corner.

        Only for apps that show no items. Otherwise nobody would know what is being clicked.
        """
        window = self._allowed()
        view = self._read(window)
        if any(item.can_press or item.can_write or item.secret for item in view.items):
            raise ControlError("This window has items, so they have to be used instead.")
        self._ask("click", window=window, x=x, y=y)
        return self._settled()

    def close(self) -> None:
        """End the worker. Every app stays open."""
        self._leave()
        self._apps = None
        process, self._process = self._process, None
        if process is None:
            return
        process.kill()
        process.wait()
        for pipe in (process.stdin, process.stdout):
            try:
                if pipe is not None:
                    pipe.close()
            except OSError:
                pass  # unsent data for a program that is gone

    # --- inside ---------------------------------------------------------------------------

    def _start_menu(self) -> dict[str, _App]:
        if self._apps is None or not self._is_running():
            found = [
                _App(app["id"], " ".join(app["name"].split()), app["target"])
                for app in self._ask("apps")
            ]
            self._apps = {app.name: app for app in reversed(found) if _may_open(app)}
        return self._apps

    def _raw_windows(self) -> tuple[list[dict], str]:
        answer = self._ask("windows")
        return answer["windows"], answer["asks"]

    def _go_to(self, window: int, place: str, is_new: bool = False) -> View:
        self._window, self._place, self._view = window, place, None
        self._ask("front", window=self._allowed())
        return self._settled(is_new=is_new)

    def _leave(self) -> None:
        self._window, self._programs, self._view = 0, (), None

    def _allowed(self) -> int:
        """The current window, after making sure that it is there and may be used."""
        if not self._window:
            raise ControlError("No window is chosen.")
        about = self._ask("about", window=self._window)
        if about.get("closed"):
            self._leave()
            raise ControlError("The window is closed.")
        self._refuse_if_blocked(about)
        return self._window

    def _refuse_if_blocked(self, about: dict) -> None:
        problem = _problem(about)
        if problem:
            self._leave()
            raise ControlError(f"This window is off limits: {problem}.")
        names = [*_programs(about), *about.get("apps", ())]
        self._programs = tuple(name.lower() for name in names if name.lower() != _FRAME)

    def _act(self, do: str, item: Item, **details: object) -> View:
        if item.secret:
            raise ControlError("Fields for passwords, codes and card numbers are never touched.")
        if item.ref is None:
            raise ControlError("This item does not belong to a window.")
        look, number = item.ref
        self._ask(do, window=self._allowed(), look=look, item=number, **details)
        return self._settled()

    def _settled(self, note: str = "", is_new: bool = False) -> View:
        """Look until the window stays the same.

        A new window often stands still for a moment before its real content comes.
        """
        deadline = time.monotonic() + (_LOAD_SECONDS if is_new else _SETTLE_SECONDS)
        enough = 6 if is_new else 1
        same, last = 0, None
        while True:
            self._wait(_PAUSE)
            if self._ask("about", window=self._window).get("closed"):
                place = self._place
                self._leave()
                return View(place, "", notes=("The window is closed.",))
            try:
                view = self._read(self._allowed(), note)
            except ControlError:
                # While a window closes or loads, it may not answer for a moment.
                if not self._window or not self._is_running() or time.monotonic() > deadline:
                    raise
                continue
            same = same + 1 if view == last and view.items and not self._is_frame else 0
            if view.owner_needed or same >= enough or time.monotonic() > deadline:
                return view
            last = view

    def _read(self, window: int, note: str = "") -> View:
        self._looks += 1  # never used twice, so an old item cannot be taken for a new one
        raw = self._ask("look", window=window, look=self._looks)
        self._refuse_if_blocked(raw)
        programs = [name for name in _programs(raw) if name != _FRAME]
        self._is_frame = not programs  # the app inside has not come yet
        self._place = self._place or (programs[0].capitalize() if programs else "")
        notes = [note] if note else []
        if raw["cut"]:
            notes.append("The window holds more than is listed here.")
        self._view = View(
            place=self._place,
            title=raw["title"],
            items=tuple(
                _item(item, (self._looks, number)) for number, item in enumerate(raw["items"])
            ),
            notes=tuple(notes),
            owner_needed=_ASKS.get(raw["asks"], ""),
        )
        return self._view

    def _wait(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check()
            time.sleep(_TICK)

    # --- the worker -----------------------------------------------------------------------

    def _is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _ask(self, do: str, **details: object) -> Any:
        try:
            self._check()
            if not self._is_running():
                self._start()
            pipe = self._process.stdin if self._process else None
            if pipe is None:
                raise ControlError("The helper for Windows stopped.")
            line = json.dumps({"do": do, **details}).encode("ascii") + b"\n"
            try:
                pipe.write(line)
                pipe.flush()
            except (OSError, ValueError) as error:
                raise ControlError("The helper for Windows stopped.") from error
            answer = self._answer(_WORK_SECONDS)
        except BaseException:
            # Its late answer would be taken for the answer to the next request.
            self._end()
            raise
        if isinstance(answer, dict) and "error" in answer:
            raise ControlError(answer["error"])
        return answer

    def _start(self) -> None:
        self._end()
        self._answers = queue.Queue()
        try:
            self._process = subprocess.Popen(
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        except OSError as error:
            raise ControlError("The helper for Windows could not be started.") from error
        threading.Thread(
            target=_listen, args=(self._process.stdout, self._answers), daemon=True
        ).start()
        self._answer(_START_SECONDS)

    def _answer(self, seconds: float) -> Any:
        deadline = time.monotonic() + seconds
        while True:
            try:
                line = self._answers.get(timeout=_TICK)
                break
            except queue.Empty:
                self._check()
                if time.monotonic() > deadline:
                    raise ControlError("Windows did not answer in time.") from None
        if line is None:
            raise ControlError("The helper for Windows stopped.")
        try:
            return json.loads(line)
        except ValueError as error:
            raise ControlError("The helper for Windows gave an answer without sense.") from error

    def _end(self) -> None:
        kept = self._window, self._programs, self._place
        self.close()
        self._window, self._programs, self._place = kept  # the window itself is still there


def _listen(pipe: IO[bytes], answers: queue.Queue[bytes | None]) -> None:
    try:
        for line in pipe:
            answers.put(line)
    except (OSError, ValueError):
        pass  # closed while reading
    answers.put(None)


def _worker_command() -> list[str]:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    file = str(_WORKER).replace("'", "''")
    return [
        rf"{root}\System32\WindowsPowerShell\v1.0\powershell.exe",
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        f"$ErrorActionPreference = 'Stop'; Add-Type -Path '{file}'"
        f" -ReferencedAssemblies {_PARTS}; [WindowsWorker]::Run()",
    ]


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _file(path: str) -> str:
    return re.split(r"[\\/]", path)[-1].lower()


def _programs(about: dict) -> tuple[str, ...]:
    return tuple(about.get("programs", ()))


def _problem(about: dict) -> str:
    """Why this window may not be used, or nothing."""
    programs = _programs(about)
    apps = [word for app in about.get("apps", ()) for word in _words(app)]
    if _SHELL.intersection(programs) or _SHELL.intersection(apps):
        return "it is a part of Windows itself"
    if not apps and not [name for name in programs if name != _FRAME]:
        return "it does not say which program it belongs to"
    return blocked_program([*programs, *apps])


def _may_open(app: _App) -> bool:
    """Only programs and store apps. No documents, web addresses, scripts or uninstallers."""
    file = _file(app.target)
    if not (file.endswith(".exe") if app.target else _STORE_APP.fullmatch(app.id)):
        return False
    words = [*_words(app.id), *_words(app.name), *_words(file)]
    if _SHELL.intersection(words) or any(word.startswith("unins") for word in words):
        return False
    return not blocked_program([*words, file, app.name])


def _belongs(window: dict, app: _App) -> bool:
    if _problem(window):
        return False
    target = app.target.casefold()
    return app.id.casefold() in (name.casefold() for name in window["apps"]) or bool(
        target and target in (path.casefold() for path in window["paths"])
    )


def _resembles(window: dict, app: _App) -> bool:
    """Some apps are started by a small program that is not the one with the window."""
    return not _problem(window) and app.name.casefold() in window["title"].casefold()


def _item(raw: dict, ref: tuple[int, int]) -> Item:
    writable, pressable = raw["write"], raw["press"]
    kind = _KINDS.get(raw["kind"], "button" if pressable else "text")
    if kind == "field" and not writable and not raw["secret"]:
        kind = "text"
    # A button may be called "Forgot password". What shows or takes a text may not.
    holds = writable or raw["kind"] in _HOLDERS or (bool(raw["value"]) and not pressable)
    secret = raw["secret"] or (holds and is_secret_name(raw["name"]))
    return Item(
        kind=kind,
        name=raw["name"],
        value="" if secret else raw["value"],
        state=raw["state"],
        can_press=pressable and not secret,
        can_write=writable and not secret,
        secret=secret,
        choices=() if secret else tuple(raw["choices"]),
        ref=ref,
    )
