"""Talking with Aladdin. Only the owner's ``/voice`` command turns it on.

Listening is NVIDIA Parakeet and speaking is Supertonic. Both run on this computer in a
program of their own (``speech_worker.py``), so sound never leaves it and is never saved.
The older ``voice`` folder, whose listening would use Google, stays switched off.
"""

from __future__ import annotations

import re
import struct
import subprocess
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from aladdin import sound
from aladdin.knowledge.results_view import clean
from aladdin.places import place

FOLDER = place("ALADDIN_VOICE", "D:/Aladdin-voice")
VOICE = 8  # number nine of the samples, chosen by the owner. Counting starts at 0 here.
_WORKER = Path(__file__).with_name("speech_worker.py")
_HEAD = struct.Struct(">cI")
_MAX_REPLY = 100_000_000
_START_SECONDS = 120  # with a nearly empty battery it takes about 30
_WORK_SECONDS = 60
_LONGEST_PIECE = 250  # letters said in one go, so that the first words come soon
SHORTEST = 0.4  # seconds; less is a key pressed twice, and the model would invent a word
_FULL = 240  # blocks of sound (24 seconds) after which a long talk is cut
_EARLIEST, _LATEST = 120, 230  # where the cut may be, so that no piece is very short
_QUIET = 3  # blocks that a pause between words lasts

_CODE = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_ADDRESS = re.compile(r"(?:\b[a-z][a-z0-9+.-]*://|\bwww\.)\S+", re.IGNORECASE)
_LINE_START = re.compile(r"^\s*(?:#{1,6}\s+|[-*+•]\s+|>\s*)", re.MULTILINE)
_MARKS = re.compile(r"[`~|]+|\*+(?=\S)|(?<=\S)\*+|(?<!\w)_+|_+(?!\w)")
_SENTENCE_END = re.compile(r"(?<=[.!?:;])\s+|\n+")


class SpeechError(RuntimeError):
    """Voice did not work. The message can be shown to the owner."""


class Speech:
    """The running speech program. Use it from one thread at a time."""

    def __init__(self, command: list[str] | None = None) -> None:
        if command is None:
            python = FOLDER / "venv" / "Scripts" / "python.exe"
            models = FOLDER / "models"
            if not (python.is_file() and (models / "listen").is_dir()):
                raise SpeechError(f"Voice is not installed. It belongs in {FOLDER}.")
            command = [str(python), "-I", str(_WORKER), str(models), str(VOICE)]
        try:
            self._process = subprocess.Popen(  # noqa: S603
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )  # a group of its own, so that Ctrl+C stops the sound and not this program
        except OSError as error:
            raise SpeechError("The speech program could not be started.") from error
        try:
            self._reply(_START_SECONDS)
        except BaseException:
            self.close()
            raise

    def to_text(self, recording: bytes) -> str:
        """The words in a WAV recording."""
        text = self._ask(b"L", recording).decode("utf-8", errors="replace")
        return " ".join(clean(text).split())

    def to_sound(self, text: str) -> bytes:
        """A WAV with this text spoken."""
        return self._ask(b"S", text.encode("utf-8", errors="replace"))

    @property
    def is_running(self) -> bool:
        return self._process.poll() is None

    def close(self) -> None:
        """End the speech program and free its memory."""
        self._process.kill()
        self._process.wait()
        for pipe in (self._process.stdin, self._process.stdout):
            try:
                pipe.close()
            except OSError:
                pass  # unsent data for a program that is gone

    def _ask(self, kind: bytes, data: bytes) -> bytes:
        try:
            self._process.stdin.write(_HEAD.pack(kind, len(data)) + data)
            self._process.stdin.flush()
        except (OSError, ValueError) as error:
            raise SpeechError("The speech program stopped.") from error
        return self._reply(_WORK_SECONDS)

    def _reply(self, seconds: float) -> bytes:
        # Ending the program is the only way to stop waiting for its answer.
        timer = threading.Timer(seconds, self._process.kill)
        timer.daemon = True
        timer.start()
        try:
            head = self._process.stdout.read(_HEAD.size)
            if len(head) != _HEAD.size:
                raise SpeechError("The speech program stopped.")
            state, length = _HEAD.unpack(head)
            if state not in (b"o", b"e") or length > _MAX_REPLY:
                raise SpeechError("The speech program gave an answer that cannot be used.")
            data = self._process.stdout.read(length)
            if len(data) != length:
                raise SpeechError("The speech program stopped.")
        except (OSError, ValueError) as error:
            raise SpeechError("The speech program stopped.") from error
        except BaseException:
            # After Ctrl+C its answer would be taken for the answer to the next request.
            self._process.kill()
            raise
        finally:
            timer.cancel()
        if state == b"e":
            raise SpeechError("The speech program could not do this.")
        return data


@dataclass(frozen=True)
class Heard:
    words: str
    seconds: float
    loudest: int  # from 0 to 32767; near 0 means that the microphone heard nothing
    reason: str  # why the recording ended by itself, or nothing


class _Cutter:
    """Cuts a long talk where it is quietest, so that no word is cut in two."""

    def __init__(self) -> None:
        self._blocks: list[bytes] = []
        self._levels: list[int] = []
        self.samples = 0
        self.loudest = 0

    def add(self, block: bytes) -> bytes:
        """Take the next block. Returns a piece to write down, or nothing yet."""
        sizes = [abs(sample) for sample in memoryview(block).cast("h")]
        self.samples += len(sizes)
        self.loudest = max(self.loudest, max(sizes, default=0))
        self._blocks.append(block)
        self._levels.append(sum(sizes))
        if len(self._blocks) < _FULL:
            return b""
        starts = range(_EARLIEST, _LATEST - _QUIET)
        quietest = min(starts, key=lambda start: sum(self._levels[start : start + _QUIET]))
        return self._take(quietest + _QUIET // 2 + 1)

    def rest(self) -> bytes:
        return self._take(len(self._blocks))

    def _take(self, count: int) -> bytes:
        piece = b"".join(self._blocks[:count])
        del self._blocks[:count], self._levels[:count]
        return piece


def hear(speech: Speech, stop: Callable[[], bool]) -> Heard:
    """Record until ``stop`` and return the words.

    A long talk is written down in pieces while it goes on. In one go it would need much
    memory, and all the waiting would come at the end.
    """
    cutter = _Cutter()
    written: list[Future[str]] = []
    helper = ThreadPoolExecutor(1)

    def write_down(piece: bytes) -> None:
        if piece:
            written.append(helper.submit(speech.to_text, sound.to_wav(piece, sound.RATE)))

    def add(block: bytes) -> None:
        write_down(cutter.add(block))
        for piece in written:
            if piece.done():
                piece.result()  # says at once if the speech program stopped

    try:
        reason = sound.record(stop, add)
        if cutter.samples >= SHORTEST * sound.RATE:
            write_down(cutter.rest())
        words = " ".join(filter(None, (piece.result() for piece in written)))
    finally:
        helper.shutdown(cancel_futures=True)
    return Heard(words, cutter.samples / sound.RATE, cutter.loudest, reason)


def words_to_say(answer: str) -> list[str]:
    """The answer in short pieces, without the signs that only make sense on the screen."""
    text = _CODE.sub("\nThe code is on the screen.\n", clean(answer))
    text = _ADDRESS.sub("a link", _LINK.sub(r"\1", text))
    text = _MARKS.sub("", _LINE_START.sub("", text))
    pieces: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        words = " ".join(sentence.split())
        while len(words) > _LONGEST_PIECE:
            cut = words.rfind(" ", 1, _LONGEST_PIECE)
            cut = cut if cut > 0 else _LONGEST_PIECE
            pieces.append(words[:cut])
            words = words[cut:].strip()
        if any(letter.isalnum() for letter in words):
            pieces.append(words)
    return pieces


def say(speech: Speech, answer: str, stop: Callable[[], bool] = lambda: False) -> bool:
    """Read an answer aloud. False if ``stop`` ended it early.

    The next piece is made while one is played, so that there are no gaps.
    """
    with ThreadPoolExecutor(1) as helper:
        return all(sound.play(piece, stop) for piece in _made_ahead(speech, answer, helper))


def _made_ahead(speech: Speech, answer: str, helper: ThreadPoolExecutor) -> Iterator[bytes]:
    pieces = words_to_say(answer)
    if not pieces:
        return
    coming = helper.submit(speech.to_sound, pieces[0])
    for piece in pieces[1:]:
        ready = coming.result()
        coming = helper.submit(speech.to_sound, piece)
        yield ready
    yield coming.result()
