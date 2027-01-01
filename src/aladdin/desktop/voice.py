"""Voice in the window. Off at every start, and the microphone opens only with its button.

Spoken words go to the chat as they are, and are never a command.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from aladdin.desktop.questions import Question

if TYPE_CHECKING:
    from aladdin.core import AladdinCore
    from aladdin.desktop.bridge import Bridge
    from aladdin.talk import Talk


class Voice(QObject):
    changed = Signal()

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(bridge)
        self._bridge = bridge
        self._talk: Talk | None = None
        self._state = "off"
        self._stop = False
        self._thrown_away = False
        self._since = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self.changed)

    @Property(str, notify=changed)
    def state(self) -> str:
        """``off``, ``starting``, ``on``, ``listening`` or ``writing``."""
        return self._state

    @Property(int, notify=changed)
    def seconds(self) -> int:
        return int(time.monotonic() - self._since) if self._state == "listening" else 0

    def _set(self, state: str) -> None:
        self._state = state
        if state != "listening":
            self._clock.stop()
        self.changed.emit()

    @Slot()
    def switch(self) -> None:
        core = self._bridge.core
        if core is None or self._state in ("starting", "listening", "writing"):
            return
        if self._state == "on":
            self.stop_reading()
            talk, self._talk = self._talk, None
            self._set("off")
            if talk is not None:
                self._bridge.beside(talk.turn_off)
            return
        self._set("starting")
        self._bridge.aside(lambda: self._turn_on(core))

    def _turn_on(self, core: AladdinCore) -> None:
        from aladdin.desktop import beside_core
        from aladdin.runtime import AuditError
        from aladdin.talk import TalkError

        talk = beside_core.WindowTalk(stop=lambda: self._stop)
        problem = ""
        try:
            core.audit.record("voice_on")
            talk.turn_on()
        except (AuditError, TalkError) as error:
            problem = str(error)
        if self._bridge.is_closing:
            talk.turn_off()
            return

        def show() -> None:
            self._talk = None if problem else talk
            self._set("off" if problem else "on")
            self._bridge.inform(problem or (
                "Voice is on. Press the microphone to talk. Answers are read aloud. "
                "It runs on this computer, and no sound is saved."))

        self._bridge.tell(show)

    @Slot()
    def listen(self) -> None:
        """The microphone button. The first press only turns voice on."""
        if self._state == "off":
            self.switch()
        elif (self._state == "on" and self._talk is not None and not self._bridge.phase
                and not self._bridge.questions.number and self._bridge.state == "ready"):
            talk, self._stop, self._thrown_away = self._talk, False, False
            self._bridge.begin("talk", "listening")
            self._bridge.beside(lambda: self._listen(talk))

    def _listen(self, talk: Talk) -> None:
        from aladdin.sound import SoundError
        from aladdin.talk import TalkError

        def ready() -> None:
            def show() -> None:
                self._since = time.monotonic()
                self._set("listening")
                self._clock.start()

            self._bridge.tell(show)

        words = problem = reason = ""
        try:
            heard = talk.listen(ready)
            words, reason = heard.words, heard.reason
            if not words:
                problem = f"{reason} I heard no words.".strip()
        except (TalkError, SoundError) as error:
            problem = str(error)
        self._bridge.tell(lambda: self._heard(talk, words, problem, reason))

    def _heard(self, talk: Talk, words: str, problem: str, reason: str) -> None:
        if not talk.is_on:
            self._talk = None
        self._set("on" if talk.is_on else "off")
        self._bridge.begin("", "")
        if self._thrown_away:
            return
        if problem:
            self._bridge.inform(problem)
        elif reason:  # the owner did not end it, so they decide
            def then(answer: str | None) -> None:
                if answer:
                    self._bridge.say(words)
                else:
                    self._bridge.give_back("talk", words, "")

            self._bridge.questions.ask(
                Question("Send this?", "Send", "Don't send", words=words,
                         about=f"{reason} I stopped listening."), then)
        else:
            self._bridge.say(words)

    @Slot()
    def done(self) -> None:
        if self._state == "listening":
            self._stop = True
            self._set("writing")

    @Slot()
    def throwAway(self) -> None:
        if self._state == "listening":
            self._thrown_away = True
            self.done()

    def read(self, text: str) -> None:
        """Read an answer aloud, if voice is on."""
        talk = self._talk
        if talk is None or self._state != "on":
            return
        self._stop = False
        self._bridge.begin("talk", "speaking")
        self._bridge.beside(lambda: self._read(talk, text))

    def _read(self, talk: Talk, text: str) -> None:
        from aladdin.sound import SoundError
        from aladdin.talk import TalkError

        problem = ""
        try:
            talk.say(text)
        except (TalkError, SoundError) as error:
            problem = str(error)

        def show() -> None:
            self._bridge.begin("", "")
            if not talk.is_on:
                if self._talk is talk:
                    self._talk = None
                    self._set("off")
            if problem:
                self._bridge.inform(problem)

        self._bridge.tell(show)

    def stop_reading(self) -> None:
        self._stop = True

    def close(self) -> None:
        self._stop = True
        if self._talk is not None:
            self._talk.turn_off()
            self._talk = None
