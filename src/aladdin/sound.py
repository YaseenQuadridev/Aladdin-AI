"""The microphone and the speaker, through the sound functions that Windows already has.

The microphone is open only inside ``record``, which the owner starts and stops with a key.
Sound stays in memory. Nothing here writes a file or uses the network.
"""

from __future__ import annotations

import ctypes
import io
import sys
import time
import wave
from collections.abc import Callable
from ctypes import wintypes

RATE = 16_000  # what speech models expect
MAX_SECONDS = 600  # so that a forgotten microphone does not stay open
BLOCK = 0.1  # seconds in one buffer
_DONE = 1  # WHDR_DONE
_MAPPER = 0xFFFFFFFF  # the device chosen in the Windows sound settings


class SoundError(RuntimeError):
    """The microphone or speaker did not work. The message can be shown to the owner."""


class _Format(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", wintypes.WORD),
        ("channels", wintypes.WORD),
        ("rate", wintypes.DWORD),
        ("bytes_per_second", wintypes.DWORD),
        ("block", wintypes.WORD),
        ("bits", wintypes.WORD),
        ("extra", wintypes.WORD),
    ]


class _Header(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.c_void_p),
        ("length", wintypes.DWORD),
        ("recorded", wintypes.DWORD),
        ("user", ctypes.c_size_t),
        ("flags", wintypes.DWORD),
        ("loops", wintypes.DWORD),
        ("next", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


def _format(rate: int, channels: int = 1) -> _Format:
    block = 2 * channels
    return _Format(1, channels, rate, rate * block, block, 16, 0)


def _winmm():
    if sys.platform != "win32":
        raise SoundError("Voice works on Windows only.")
    return ctypes.WinDLL("winmm")


def record(
    stop: Callable[[], bool], add: Callable[[bytes], None], max_seconds: float = MAX_SECONDS
) -> str:
    """Record until ``stop`` says so. ``add`` gets the samples, one short block after another.

    Returns why the recording ended by itself, or nothing if ``stop`` ended it.
    """
    winmm = _winmm()
    handle = wintypes.HANDLE()
    kind = _format(RATE)
    if winmm.waveInOpen(ctypes.byref(handle), _MAPPER, ctypes.byref(kind), 0, 0, 0):
        raise SoundError(
            "The microphone could not be opened. Check that one is connected, and that Windows "
            "Settings, Privacy & security, Microphone allows desktop apps."
        )
    size = int(RATE * BLOCK) * 2
    memory = [ctypes.create_string_buffer(size) for _ in range(50)]  # nothing is lost for 5 s
    headers = [_Header(data=ctypes.addressof(m), length=size) for m in memory]
    width = ctypes.sizeof(_Header)
    reason, blocks = "", 0
    try:
        for header in headers:
            if winmm.waveInPrepareHeader(handle, ctypes.byref(header), width) or (
                winmm.waveInAddBuffer(handle, ctypes.byref(header), width)
            ):
                raise SoundError("The microphone did not work.")
        if winmm.waveInStart(handle):
            raise SoundError("The microphone did not work.")
        end = time.monotonic() + max_seconds
        silent_since = time.monotonic()
        turn = 0
        while not stop():
            if time.monotonic() >= end:
                reason = f"{max_seconds / 60:.0f} minutes are over."
                break
            if not headers[turn].flags & _DONE:
                if time.monotonic() - silent_since > 3:
                    reason = "The microphone gives no sound."
                    break
                time.sleep(BLOCK / 4)
                continue
            silent_since = time.monotonic()
            add(ctypes.string_at(memory[turn], headers[turn].recorded))
            blocks += 1
            headers[turn].recorded = 0
            if winmm.waveInAddBuffer(handle, ctypes.byref(headers[turn]), width):
                reason = "The microphone stopped."
                break
            turn = (turn + 1) % len(headers)
        if reason and not blocks:
            raise SoundError(reason)
        winmm.waveInReset(handle)  # hands back the last, partly filled buffers
        for step in range(len(headers)):
            header = headers[(turn + step) % len(headers)]
            if header.recorded:
                add(ctypes.string_at(header.data, header.recorded))
        return reason
    finally:
        winmm.waveInReset(handle)
        for header in headers:
            winmm.waveInUnprepareHeader(handle, ctypes.byref(header), width)
        winmm.waveInClose(handle)


def play(sound: bytes, stop: Callable[[], bool] = lambda: False) -> bool:
    """Play a WAV and wait for its end. False if ``stop`` ended it early."""
    samples, rate, channels = _read_wav(sound)
    if not samples:
        return True
    winmm = _winmm()
    handle = wintypes.HANDLE()
    kind = _format(rate, channels)
    if winmm.waveOutOpen(ctypes.byref(handle), _MAPPER, ctypes.byref(kind), 0, 0, 0):
        raise SoundError("The speaker could not be opened.")
    memory = ctypes.create_string_buffer(samples, len(samples))
    header = _Header(data=ctypes.addressof(memory), length=len(samples))
    width = ctypes.sizeof(_Header)
    limit = time.monotonic() + len(samples) / (rate * channels * 2) + 5
    try:
        if winmm.waveOutPrepareHeader(handle, ctypes.byref(header), width) or (
            winmm.waveOutWrite(handle, ctypes.byref(header), width)
        ):
            raise SoundError("The speaker did not work.")
        while not header.flags & _DONE:
            if stop():
                return False
            if time.monotonic() > limit:
                raise SoundError("The speaker did not work.")
            time.sleep(0.03)
        return True
    finally:
        winmm.waveOutReset(handle)
        winmm.waveOutUnprepareHeader(handle, ctypes.byref(header), width)
        winmm.waveOutClose(handle)


def to_wav(samples: bytes, rate: int) -> bytes:
    memory = io.BytesIO()
    with wave.open(memory, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples)
    return memory.getvalue()


def _read_wav(sound: bytes) -> tuple[bytes, int, int]:
    try:
        with wave.open(io.BytesIO(sound)) as file:
            if file.getsampwidth() != 2:
                raise SoundError("The voice program gave a sound that cannot be played.")
            return file.readframes(file.getnframes()), file.getframerate(), file.getnchannels()
    except (wave.Error, EOFError) as error:
        raise SoundError("The voice program gave a sound that cannot be played.") from error
