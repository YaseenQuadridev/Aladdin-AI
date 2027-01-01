"""Voice in the chat window: Enter starts and stops the microphone, and answers are read aloud."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable

from aladdin.speech import SHORTEST, Heard, Speech, SpeechError, hear, say

QUIET_SECONDS = 0.3  # without a key, before a question or the next line is accepted
_QUIETEST = 150  # of 32767; less means that the microphone is muted


class TalkError(RuntimeError):
    """Voice did not work. The message can be shown to the owner."""


def _enter_pressed() -> bool:
    """Whether Enter was pressed. Other keys pressed meanwhile are thrown away."""
    import msvcrt

    while msvcrt.kbhit():
        if msvcrt.getwch() in "\r\n":
            return True
    return False


def _key_waits() -> bool:
    import msvcrt

    return bool(msvcrt.kbhit())


def _forget_keys() -> None:
    import msvcrt

    while msvcrt.kbhit():
        msvcrt.getwch()


def forget_earlier_keys() -> None:
    """Throw away keys pressed before now, so that none of them answers the next question.

    A pasted text arrives in parts, so this also waits for a short moment without keys.
    """
    if not sys.stdin.isatty():
        return  # lines from a file or another program are not keys
    _forget_keys()
    quiet_since = time.monotonic()
    while time.monotonic() - quiet_since < QUIET_SECONDS:
        if _key_waits():
            _forget_keys()
            quiet_since = time.monotonic()
        time.sleep(0.01)


class Talk:
    """Off until the owner turns it on. If something breaks, it turns itself off."""

    def __init__(self) -> None:
        self._speech: Speech | None = None

    @property
    def is_on(self) -> bool:
        return self._speech is not None

    def turn_on(self) -> None:
        try:
            self._speech = Speech()
        except SpeechError as error:
            raise TalkError(str(error)) from error

    def turn_off(self) -> None:
        speech, self._speech = self._speech, None
        if speech:
            speech.close()

    def listen(self, ready: Callable[[], None]) -> Heard:
        """Record until Enter and return what was heard."""
        _forget_keys()
        ready()
        heard = self._try(lambda speech: hear(speech, _enter_pressed))
        if heard.seconds >= SHORTEST and heard.loudest < _QUIETEST:
            raise TalkError("The microphone gave only silence. Check that it is not muted.")
        return heard

    def say(self, answer: str) -> bool:
        """Read an answer aloud. False if Enter ended it."""
        _forget_keys()
        return self._try(lambda speech: say(speech, answer, _enter_pressed))

    def _try(self, action):
        try:
            return action(self._speech)
        except SpeechError as error:
            self.turn_off()
            raise TalkError(f"{error} Voice is off now. Type /voice to turn it on.") from error
        except KeyboardInterrupt:
            if self._speech and not self._speech.is_running:
                self.turn_off()
                raise TalkError("Stopped. Voice is off now. Type /voice to turn it on.") from None
            raise
