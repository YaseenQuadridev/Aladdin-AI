"""Between the window and the core. One request at a time runs beside the window.

The window only calls methods here, and everything it shows comes back through one signal, so
the screens change on the window's own thread. No rule about permissions is decided here.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtQuick import QQuickTextDocument

from aladdin.desktop.control import Control
from aladdin.desktop.messages import Messages, plain_and_bold
from aladdin.desktop.models import Models
from aladdin.desktop.questions import Question, Questions
from aladdin.desktop.tasks import Tasks
from aladdin.desktop.voice import Voice
from aladdin.desktop.web import Web

# The core takes longer to load than the window, so its parts are imported where they are used.
if TYPE_CHECKING:
    from aladdin.core import AladdinCore
    from aladdin.runtime import Service

# Name, explanation, what may follow, and whether it works. Private search is locked (KD-001).
COMMANDS = (
    ("/web", "Search the web, after you see the exact words", "words to search", True),
    ("/do", "Use Chrome and Windows apps", "on, off or a task", True),
    ("/task", "Let three agents work on a task, with a review", "your task", True),
    ("/resume", "Continue the latest task", "", True),
    ("/voice", "Turn talking and listening on or off", "", True),
    ("/new", "Forget this conversation and start a new one", "", True),
    ("/status", "Show what is running", "", True),
    ("/session", "Show this conversation's details", "", True),
    ("/services", "Show allowed online services", "", True),
    ("/turnoff", "Turn off all online services", "", True),
    ("/search", "Search your documents", "", False),
    ("/help", "Show all commands", "", True),
    ("/exit", "Close Aladdin", "", True),
)
_LOCKED = "Searching your documents is locked."
_CHECK_READY = 15_000
_CHECK_OFFLINE = 5_000


class Bridge(QObject):
    changed = Signal()
    draftBack = Signal(str, str)  # page, text
    pageAsked = Signal(str)
    attentionAsked = Signal()
    helpAsked = Signal()
    closeAsked = Signal()
    _on_window = Signal(object)

    def __init__(self, make_core: Callable[[], AladdinCore], moves: bool = True) -> None:
        super().__init__()
        self._make_core = make_core
        self._moves = moves
        self.core: AladdinCore | None = None
        self.messages = Messages(self)
        self.questions = Questions(self)
        self.web = Web(self)
        self.voice = Voice(self)
        self.tasks = Tasks(self)
        self.control = Control(self)
        self.models = Models(self)
        self.is_closing = False
        self._state = "starting"
        self._phase = ""
        self._busy_page = ""
        self._problem = ""
        self._asked = ""
        self._unknown = 0
        # Requests share one thread, because Chrome must be closed by the thread that opened it.
        self._jobs: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._worker = threading.Thread(target=self._work, daemon=True)
        self._asides: list[threading.Thread] = []
        self._on_window.connect(self._run_on_window, Qt.ConnectionType.QueuedConnection)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.checkModel)

    # --- What the window reads ---

    @Property(QObject, constant=True)
    def talk(self) -> QObject:
        return self.messages

    @Property(QObject, constant=True)
    def question(self) -> QObject:
        return self.questions

    @Property(QObject, constant=True)
    def search(self) -> QObject:
        return self.web

    @Property(QObject, constant=True)
    def speech(self) -> QObject:
        return self.voice

    @Property(QObject, constant=True)
    def task(self) -> QObject:
        return self.tasks

    @Property(QObject, constant=True)
    def computer(self) -> QObject:
        return self.control

    @Property(QObject, constant=True)
    def library(self) -> QObject:
        return self.models

    @Property(str, notify=changed)
    def state(self) -> str:
        """``starting``, ``ready``, ``offline`` or ``failed``."""
        return self._state

    @Property(str, notify=changed)
    def phase(self) -> str:
        """Empty when nothing runs, else what runs, such as ``thinking`` or ``stopping``."""
        return self._phase

    @Property(str, notify=changed)
    def busyPage(self) -> str:
        """``talk``, ``task`` or ``computer`` while something runs there."""
        return self._busy_page if self._phase else ""

    @Property(str, notify=changed)
    def problem(self) -> str:
        return self._problem

    @Property(str, notify=changed)
    def model(self) -> str:
        return str(self.core.config.providers.primary.model) if self.core else ""

    @Property(bool, notify=changed)
    def online(self) -> bool:
        """Whether the chat model is a service outside this computer."""
        return bool(self.core and self.core.provider.online_service())

    @Property(str, notify=changed)
    def firstQuestion(self) -> str:
        return next((row["body"] for row in self.messages.rows if row["who"] == "you"), "")

    @Property(int, notify=changed)
    def asked(self) -> int:
        return sum(row["who"] == "you" for row in self.messages.rows)

    @Property(bool, constant=True)
    def moves(self) -> bool:
        """Whether Windows shows animations."""
        return self._moves

    @Property("QVariantList", notify=changed)
    def settings(self) -> list[dict[str, Any]]:
        """Shown only. The window changes none of them."""
        if self.core is None:
            return []
        config = self.core.config
        main = config.providers.primary
        address = str(main.base_url or "").split("://")[-1].rstrip("/")
        thinks = {True: "Always", False: "Never", None: "Only for numbers"}[main.thinking]
        rows = (("Chat model", main.model, True), ("Model address", address, True),
                ("Thinks before answering", thinks, False),
                ("Room for conversation", f"{main.context_window:,} tokens", False),
                ("Model for computer control", config.control.model, True),
                ("Activity log kept for", f"{config.app.log_retention_days} days", False))
        return [{"name": name, "value": str(value), "exact": exact}
                for name, value, exact in rows]

    @Property(int, notify=changed)
    def services(self) -> int:
        """How many online services are allowed."""
        store = self.core.gate.consent if self.core else None
        return len(store.allowed()) if store else 0

    @Property(int, notify=changed)
    def unknownActions(self) -> int:
        return self._unknown

    @Slot(str, result="QVariantList")
    def commandsFor(self, typed: str) -> list[dict[str, Any]]:
        """The commands that begin with what was typed. None once a space follows."""
        if not typed.startswith("/"):
            return []
        return [
            {"name": name, "about": about, "more": more, "works": works}
            for name, about, more, works in COMMANDS
            if name.startswith(typed.lower())
        ]

    @Slot(str, result="QVariantMap")
    def formatted(self, text: str) -> dict[str, Any]:
        plain, bold = plain_and_bold(text)
        return {"text": plain, "bold": bold}

    @Slot(QQuickTextDocument, "QVariantList")
    def dress(self, place: QQuickTextDocument, bold: list[Any]) -> None:
        """Space between the lines, and the bold parts. The text itself stays plain."""
        document = place.textDocument()
        if document is None:
            return
        cursor = QTextCursor(document)
        cursor.select(QTextCursor.SelectionType.Document)
        lines = QTextBlockFormat()
        lines.setLineHeight(128, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.mergeBlockFormat(lines)
        heavy = QTextCharFormat()
        heavy.setFontWeight(600)
        last = document.characterCount() - 1
        for start, end in zip(bold[::2], bold[1::2], strict=True):
            cursor.setPosition(min(int(start), last))
            cursor.setPosition(min(int(end), last), QTextCursor.MoveMode.KeepAnchor)
            cursor.mergeCharFormat(heavy)

    # --- What the window asks for ---

    @Slot()
    def start(self) -> None:
        self._worker.start()
        self.beside(self._start)

    @Slot(str, result=bool)
    def send(self, typed: str) -> bool:
        """Take one typed message. False leaves it in the box, and nothing was sent."""
        text = typed.strip()
        if not text or self._phase or self.core is None or self.questions.number:
            return False
        if text.startswith("/"):
            self._command(self.core, text)
            return True
        return self.say(typed)

    def say(self, typed: str) -> bool:
        """Send chat. Spoken words come here too, so nothing here is read as a command."""
        text, core = typed.strip(), self.core
        if not text or self._phase or core is None or self._state != "ready":
            return False
        self._asked = typed
        self.messages.add("you", self.clean(text))
        self.messages.add("aladdin", "")
        self.begin("talk", "thinking")
        self.beside(lambda: self._answer(core, text))
        return True

    @Slot()
    def stop(self) -> None:
        if self.core is None or self._phase in ("", "stopping", "listening"):
            return
        if self._phase == "speaking":
            self.voice.stop_reading()
            return
        self.set(phase="stopping")
        self.core.cancel()

    @Slot()
    def checkModel(self) -> None:
        if self.core is not None and not self._phase:
            self.aside(self._look_around)

    @Slot(bool)
    def setShown(self, shown: bool) -> None:
        """No checks while the window is minimized."""
        if not shown:
            self._timer.stop()
        elif self.core is not None:
            self._timer.start(_CHECK_OFFLINE if self._state == "offline" else _CHECK_READY)

    @Slot()
    def turnOffServices(self) -> None:
        if self.core is not None and not self._phase:
            self.go("talk")
            self._turn_off(self.core)
            self.changed.emit()

    def close(self, seconds: float = 8.0) -> bool:
        """End everything. False if a thread is still waiting for the model."""
        self.is_closing = True
        self._timer.stop()
        self.models.stop()
        self.voice.stop_reading()
        if self.core is not None:
            self.core.cancel()
        self._jobs.put(self._shut_down)
        self._jobs.put(None)
        if self._worker.is_alive():
            self._worker.join(seconds)
        if self._worker.is_alive():
            self._shut_down()
            return False
        end = time.monotonic() + 2
        for thread in self._asides:
            thread.join(max(0.0, end - time.monotonic()))
        return not any(thread.is_alive() for thread in self._asides)

    def _shut_down(self) -> None:
        for end in (self.voice.close, self.core.shutdown if self.core else lambda: None,
                    self.web.close):
            try:
                end()
            except Exception:  # noqa: S110 - the others must still end
                pass

    # --- For the other parts of the window ---

    def beside(self, job: Callable[[], None]) -> None:
        """One after another, in the thread for requests."""
        self._jobs.put(job)

    def aside(self, work: Callable[[], None]) -> None:
        """Beside everything else, for what is no request to the core."""
        self._asides = [thread for thread in self._asides if thread.is_alive()]
        thread = threading.Thread(target=work, daemon=True)
        self._asides.append(thread)
        thread.start()

    def tell(self, action: Callable[[], object]) -> None:
        """Let the window's own thread do it, soon."""
        if not self.is_closing:
            self._on_window.emit(action)

    def begin(self, page: str, phase: str) -> None:
        self._busy_page = page
        self.set(phase=phase)

    def set(self, **values: str) -> None:
        for name, value in values.items():
            setattr(self, f"_{name}", value)
        self.changed.emit()

    def inform(self, text: str) -> None:
        self.messages.add("info", self.clean(text))
        self.go("talk")

    def give_back(self, page: str, text: str, note: str) -> None:
        """Put a text that was not sent back in the box."""
        if note:
            self.inform(note)
        self.draftBack.emit(page, text)

    def go(self, page: str) -> None:
        self.pageAsked.emit(page)

    def attention(self) -> None:
        self.attentionAsked.emit()

    def finish(self, text: str, note: str) -> None:
        """The last row of the conversation is complete."""
        self.messages.change_last(body=self.clean(text), note=self.clean(note))
        self.begin("", "")

    def ask_to_allow(self, core: AladdinCore, service: Service) -> None:
        """Consent for one online chat service (decision O16)."""
        from aladdin.runtime import AuditError

        store = core.gate.consent
        problem = store.problem(create=True) if store else "consent cannot be stored"
        if problem:
            self.inform(f"Online services cannot be allowed yet: {problem}.")
            return

        def then(answer: str | None) -> None:
            if answer is None:
                return
            try:
                core.allow_service(service)
            except (AuditError, OSError) as error:
                self.inform(f"Not allowed, because it could not be saved: {error}")
                return
            self.inform("Allowed. Send your message again. Turn it off with /turnoff.")

        self.questions.ask(Question(
            "Allow this online service?", "Allow", "Don't allow",
            words=self.clean(f"{service.name} at {service.address}"),
            about="Everything you type in this chat would be sent there.",
        ), then)

    @staticmethod
    def clean(text: str) -> str:
        """Remove everything that could control the window or reorder what is shown."""
        from aladdin.knowledge import results_view

        return results_view.clean(text)

    # --- Beside the window ---

    def _work(self) -> None:
        while (job := self._jobs.get()) is not None:
            try:
                job()
            except Exception as error:
                reason = f"Error: {error}"
                self.tell(partial(self._broke, reason))

    def _start(self) -> None:
        try:
            core = self._make_core()
        except Exception as error:  # shown, as the terminal does
            reason = self.clean(str(error))
            self.tell(lambda: self.set(state="failed", problem=reason))
            return
        if self.is_closing:
            core.shutdown()
            return
        from aladdin.desktop.beside_core import when_cancelled
        from aladdin.runtime import AuditError

        notes, unknown = [], 0
        try:
            core.audit.prune()
            unknown = len(core.audit.unfinished())
            if unknown:
                notes.append(f"Actions with no known result: {unknown}. "
                             "They may or may not have run.")
        except (AuditError, OSError) as error:
            notes.append(f"Warning: {error}")
        when_cancelled(core, self.questions.cancelled)
        ready = _answers(core)
        if ready:
            core.prepare_model()

        def show() -> None:
            self.core = core
            self._unknown = unknown
            for note in notes:
                self.messages.add("info", self.clean(note))
            self._found(ready)
            self.models.look()
            self.aside(lambda: self.web.look(core))

        self.tell(show)

    def _look_around(self) -> None:
        core = self.core
        if core is not None:
            ready = _answers(core)
            self.tell(lambda: self._found(ready))
            self.web.look(core)

    def _answer(self, core: AladdinCore, text: str) -> None:
        from aladdin.runtime import ConsentRequired, RequestCancelled

        try:
            response = core.process_message(
                text, on_text=lambda piece: self.tell(lambda: self._write(piece)))
        except RequestCancelled:
            self.tell(self._stopped)
        except ConsentRequired as error:
            reason, service = str(error), error.service

            def ask() -> None:
                self._not_sent(reason, True)
                self.ask_to_allow(core, service)

            self.tell(ask)
        except Exception as error:
            reason, ready = f"Error: {error}", _answers(core)
            self.tell(lambda: self._not_sent(reason, ready))
        else:
            notes = []
            if response.left_out:
                notes.append(f"Too long to read again: {response.left_out} earlier message(s) of "
                             "yours. Send them again if they matter.")
            if response.judgment and response.judgment.advice:
                notes.append(f"Advice: {response.judgment.advice}")

            def show() -> None:
                self.finish(response.text, "\n".join(notes))
                self.voice.read(response.text)

            self.tell(show)

    # --- On the window's own thread ---

    @Slot(object)
    def _run_on_window(self, action: Callable[[], object]) -> None:
        if not self.is_closing:
            action()

    def _broke(self, reason: str) -> None:
        self.begin("", "")
        self.inform(reason)

    def _found(self, ready: bool) -> None:
        if self._phase:
            return  # the answer itself will tell
        if self._state == "offline" and ready and self.core is not None:
            self.core.prepare_model()
            self.models.look()
        state = "ready" if ready else "offline"
        if state != self._state:
            self.set(state=state)
        self._timer.start(_CHECK_READY if ready else _CHECK_OFFLINE)

    def _write(self, piece: str) -> None:
        if self._phase not in ("thinking", "writing"):
            return  # stopped: what still arrives is not shown
        self.messages.change_last(body=self.messages.rows[-1]["body"] + self.clean(piece))
        if self._phase == "thinking":
            self.set(phase="writing")

    def _stopped(self) -> None:
        self.messages.drop_last()
        self.messages.change_last(note="Stopped. Aladdin kept nothing from this message.")
        self.begin("", "")

    def _not_sent(self, reason: str, ready: bool) -> None:
        """Take the message out of the conversation and put it back in the box."""
        self.messages.drop_last()
        self.messages.drop_last()
        if ready:
            self.messages.add("info", self.clean(reason))
        self.begin("", "")
        self._found(ready)
        self.draftBack.emit("talk", self._asked)

    def _command(self, core: AladdinCore, line: str) -> None:
        """Only text that the owner typed comes here."""
        name = line.split(maxsplit=1)[0]
        rest = line[len(name):].strip()
        if name == "/search":
            # Nothing typed after it is shown or kept, as in the terminal.
            self.inform(_LOCKED)
        elif name == "/web":
            self.web.ask(rest)
        elif name == "/task":
            self._task(core, rest)
        elif name == "/do":
            self._do(core, rest)
        elif line == "/resume":
            self.go("task")
            self.tasks.resume()
        elif line == "/voice":
            self.voice.switch()
        elif line == "/new":
            session = core.get_current_session()
            if session:
                core.end_session(session.session.id)
            core.create_session()
            self.messages.clear()
        elif line == "/status":
            self.inform(f"Provider: {core.provider.name}\n"
                        f"Model: {self.model}\nState: {self._state}")
        elif line == "/session":
            session = core.get_current_session()
            self.inform(f"Started: {session.created_at:%H:%M}\n"
                        f"Turns: {session.turn_count}\nMessages: {len(session.messages)}"
                        if session else "There is no conversation.")
        elif line == "/services":
            self.inform(_services(core))
        elif line == "/turnoff":
            self._turn_off(core)
        elif line == "/help":
            self.helpAsked.emit()
        elif line in ("/exit", "/quit"):
            self.closeAsked.emit()
        else:
            self.inform(f"Unknown command: {line}")
        self.changed.emit()

    def _task(self, core: AladdinCore, text: str) -> None:
        self.go("task")
        if not text:
            return
        if self._state != "ready":
            self.draftBack.emit("task", text)
            return
        self.tasks.start(core, self.clean(text))

    def _do(self, core: AladdinCore, text: str) -> None:
        self.go("computer")
        if text.lower() in ("on", "off"):
            if (text.lower() == "on") != core.may_control:
                self.control.switch()
        elif text and core.may_control and self._state == "ready":
            self.control.run(core, self.clean(text))
        elif text:
            self.draftBack.emit("computer", text)  # the page says why

    def _turn_off(self, core: AladdinCore) -> None:
        store = core.gate.consent
        try:
            if not (store and store.saved()):
                self.inform("No online service is allowed.")
                return
        except OSError:
            pass  # turned off below without reading it
        try:
            core.turn_off_service()
            text = "All online services are turned off."
        except OSError as error:
            text = ("All online services are off until Aladdin closes. This could not be saved, "
                    f"so check /services next time: {error}")
        self.messages.clear()
        self.inform(f"{text} Earlier conversations were forgotten.")


def _answers(core: AladdinCore) -> bool:
    from aladdin.providers import ProviderStatus

    return core.get_provider_status() != ProviderStatus.UNAVAILABLE


def _services(core: AladdinCore) -> str:
    store = core.gate.consent
    try:
        saved = store.saved() if store else {}
    except OSError as error:
        return (f"{error}. Until that is fixed, no online service is used. "
                "Type /turnoff to clear the list.")
    if not store or not saved:
        return "No online service is allowed."
    allowed = store.allowed()
    lines = [
        f"{service.name} at {service.address}, "
        + (f"allowed {date}" if service in allowed else "saved, but not used now")
        for service, date in saved.items()
    ]
    if len(allowed) < len(saved):
        lines.append(f"Reason: {store.problem() or 'turned off, but that could not be saved'}.")
    return "\n".join(lines)
