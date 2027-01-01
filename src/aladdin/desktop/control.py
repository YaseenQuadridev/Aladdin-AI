"""``/do`` in the window. It starts only from text that the owner typed.

The rules are in ``aladdin.control``. Here are only the switch, the questions and the steps.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from aladdin.desktop.questions import Question

if TYPE_CHECKING:
    from aladdin.core import AladdinCore
    from aladdin.desktop.bridge import Bridge

_ABOUT = (
    "With this, Aladdin can use Chrome and your Windows apps for a task you type.\n"
    "What it reads on the screen stays on this computer. Chrome, Google and the websites see "
    "what it does there, as with any visitor.\n"
    "It asks before risky steps. Sending, buying, deleting, installing and signing in stay with "
    "you. It knows such steps by their names, and can miss one. Read each question.\n"
    "Websites can try to trick it, so stay near the laptop. Ctrl+Alt+Q stops it at any time."
)


class _Window:
    """The owner at Aladdin's own window, for one task."""

    def __init__(self, control: Control, cancels: int) -> None:
        self._control = control
        self._cancels = cancels

    def tell(self, text: str) -> None:
        self._control.show_step(text)

    def allow(self, question: str) -> bool:
        before, _, last = question.strip().rpartition("\n")
        return self._ask(Question(
            last, "Yes", about=before,
            note="A yes counts for one minute and for this step only")) is not None

    def confirm(self, title: str, yes: str, about: str) -> bool:
        return self._ask(Question(title, yes, about=about)) is not None

    def check(self) -> None:
        """Raises once the owner pressed stop."""
        from aladdin.runtime import RequestCancelled

        if self._control.questions.cancels != self._cancels:
            raise RequestCancelled("Stopped")

    def wait(self, text: str) -> bool:
        return self._ask(Question("This step is yours", "Go on", "Stop the task", about=text)
                         ) is not None

    def ask(self, question: str) -> str:
        return self._ask(Question(question, "Answer", "Stop the task", wants_text=True,
                                  note="Never type a password or a code here")) or ""

    def _ask(self, question: Question) -> str | None:
        _call_owner()
        return self._control.questions.ask_and_wait(question, self._cancels)


def _call_owner() -> None:
    """A short sound, because another window may be in front."""
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except (ImportError, RuntimeError):
        pass


class Control(QObject):
    changed = Signal()

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(bridge)
        self._bridge = bridge
        self.questions = bridge.questions
        self._on = False
        self._title = ""
        self._state = ""
        self._answer = ""
        self._note = ""
        self._steps: list[str] = []
        self._sources: list[str] = []

    @Property(bool, notify=changed)
    def on(self) -> bool:
        return self._on

    @Property(str, notify=changed)
    def title(self) -> str:
        return self._title

    @Property(str, notify=changed)
    def state(self) -> str:
        """Empty, ``working``, ``done`` or ``ended`` without finishing."""
        return self._state

    @Property(str, notify=changed)
    def answer(self) -> str:
        return self._answer

    @Property(str, notify=changed)
    def note(self) -> str:
        return self._note

    @Property("QStringList", notify=changed)
    def steps(self) -> list[str]:
        return list(self._steps)

    @Property("QStringList", notify=changed)
    def sources(self) -> list[str]:
        return list(self._sources)

    @Slot()
    def switch(self) -> None:
        core = self._bridge.core
        if core is None or self._bridge.phase or self.questions.number:
            return
        if self._on:
            self._on = False
            self.changed.emit()
            # Chrome can only be closed by the thread that opened it.
            self._bridge.beside(lambda: core.allow_control(False))
            return
        from aladdin.desktop.beside_core import window_is_off_limits

        self._bridge.go("computer")
        if not window_is_off_limits():
            self._note = "It stays off, because it could press buttons in this window itself."
            self.changed.emit()
            return
        self.questions.ask(
            Question("Turn on computer control until Aladdin closes?", "Turn on", "Leave it off",
                     about=_ABOUT),
            lambda answer: self._turn_on(core) if answer else None)

    def _turn_on(self, core: AladdinCore) -> None:
        from aladdin.runtime import AuditError

        try:
            core.allow_control(True)
        except AuditError as error:
            self._note = f"It stays off: {error}"
        self._on = core.may_control
        self.changed.emit()

    def run(self, core: AladdinCore, task: str) -> None:
        """Do one typed task."""
        self._title, self._state = task, "working"
        self._steps, self._sources = [], []
        self._answer = self._note = ""
        self._bridge.begin("computer", "working")
        self.changed.emit()
        window = _Window(self, self.questions.cancels)
        self._bridge.beside(lambda: self._run(core, task, window))

    def _run(self, core: AladdinCore, task: str, window: _Window) -> None:
        from aladdin.control import ControlError
        from aladdin.runtime import RequestCancelled

        report: Any = None
        note = ""
        try:
            report, exact = self._open_app(core, task, window)
            if report is None:
                report = core.control(f"Open {exact}" if exact else task, window)
        except RequestCancelled:
            note = "Stopped. What was already done stays done."
        except ControlError as error:
            note = str(error)
        except Exception as error:
            note = f"Error: {error}"
        chrome = core.has_open_chrome

        def show() -> None:
            self._state = "done" if report is not None and report.finished else "ended"
            notes = [note] if note else []
            if report is not None:
                self._steps = [self._bridge.clean(step) for step in report.steps]
                self._sources = [self._bridge.clean(one) for one in report.sources]
                self._answer = self._bridge.clean(report.answer)
                if report.read:
                    notes.append("This is what the AI model read on the screen. "
                                 "Only the steps above were checked.")
                if report.sources:
                    notes.append("Web pages can be wrong. Open them to check.")
            if chrome:
                notes.append("The Chrome window stays open until the next task, or until you "
                             "turn this off or close Aladdin.")
            self._note = self._bridge.clean("\n".join(notes))
            self._bridge.begin("", "")
            self.changed.emit()
            self._bridge.attention()

        self._bridge.tell(show)

    def _open_app(self, core: AladdinCore, task: str, window: _Window) -> tuple[Any, str]:
        """For "open <name>": what came out, or the exact name that ``/do`` should open."""
        from aladdin.control.stop_key import StopKey
        from aladdin.desktop.open_app import app_name, open_app, open_site, site_name

        site, own = site_name(task)
        name = app_name(task)
        if not site and not name:
            return None, ""
        with StopKey(core.cancel):
            found = (open_site(site, own, window.confirm) if site
                     else open_app(name, window.confirm, window.check, core.audit))
        return (None, found) if isinstance(found, str) else (found, "")

    def show_step(self, text: str) -> None:
        def show() -> None:
            self._steps.append(self._bridge.clean(text))
            self.changed.emit()

        self._bridge.tell(show)
