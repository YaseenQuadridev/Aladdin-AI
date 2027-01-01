"""Single keys from the Windows console.

Reading key events directly keeps a question out of the window's list of earlier commands.
``msvcrt.getwch`` is not used: it reports an arrow key and the letter "à" in the same way.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

_STDIN = -10
_KEY_EVENT = 1
_ALT = 0x12
_READY = 0
_TIMED_OUT = 0x102


class _KeyEvent(ctypes.Structure):
    _fields_ = [
        ("down", wintypes.BOOL),
        ("repeat", wintypes.WORD),
        ("key_code", wintypes.WORD),
        ("scan_code", wintypes.WORD),
        ("character", wintypes.WCHAR),
        ("state", wintypes.DWORD),
    ]


class _Event(ctypes.Union):
    _fields_ = [("key", _KeyEvent), ("other", ctypes.c_byte * 16)]


class _InputRecord(ctypes.Structure):
    _fields_ = [("kind", wintypes.WORD), ("event", _Event)]


class WindowsKeys:
    """Keys typed in Aladdin's own window. Raises ``OSError`` if there is no console."""

    def __init__(self) -> None:
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.GetStdHandle.restype = wintypes.HANDLE
        self._kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._kernel.WaitForSingleObject.restype = wintypes.DWORD
        self._kernel.FlushConsoleInputBuffer.argtypes = [wintypes.HANDLE]
        self._kernel.GetNumberOfConsoleInputEvents.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self._kernel.ReadConsoleInputW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_InputRecord),
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self._handle = self._kernel.GetStdHandle(_STDIN)
        waiting = wintypes.DWORD()
        self._require(
            self._kernel.GetNumberOfConsoleInputEvents(self._handle, ctypes.byref(waiting))
        )

    @staticmethod
    def _require(worked: int) -> None:
        if not worked:
            raise OSError(ctypes.get_last_error(), "The console cannot be read")

    def read(self, seconds: float) -> str | None:
        """One character, ``""`` for a key without one, or ``None`` if time ran out."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            state = self._kernel.WaitForSingleObject(self._handle, int(left * 1000) + 1)
            if state == _TIMED_OUT:
                return None
            # Anything else is an error. Taken for "no key yet", it would loop forever.
            self._require(state == _READY)
            record, count = _InputRecord(), wintypes.DWORD()
            self._require(
                self._kernel.ReadConsoleInputW(
                    self._handle, ctypes.byref(record), 1, ctypes.byref(count)
                )
            )
            if record.kind != _KEY_EVENT:
                continue
            key = record.event.key
            character = "" if key.character == "\x00" else key.character
            # Alt with number keys gives its character when Alt is released.
            if key.down or (key.key_code == _ALT and character):
                return character
        return None

    def discard(self) -> None:
        """Throw away everything typed ahead."""
        self._require(self._kernel.FlushConsoleInputBuffer(self._handle))
