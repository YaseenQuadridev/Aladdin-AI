"""Only one Aladdin at a time, in the window or in the terminal.

Two would write one activity log and use one Chrome profile. Windows frees the mark when the
program ends, even after a crash, so nothing is left behind.
"""

from __future__ import annotations

import ctypes
import os

ALREADY_OPEN = "Aladdin is already open. Close that one first."
_NAME = "Local\\Aladdin-is-open"
_ALREADY_EXISTS = 183


class OnlyOne:
    """Holds the mark until ``release`` or the end of the program."""

    def __init__(self, name: str = _NAME) -> None:
        self._name = name
        self._handle: int | None = None

    def take(self) -> bool:
        """Whether this is the only Aladdin. Without Windows there is no mark to take."""
        if os.name != "nt":
            return True
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel.CreateMutexW(None, 0, self._name)
        taken = ctypes.get_last_error() == _ALREADY_EXISTS
        self._handle = handle
        if taken or not handle:
            self.release()
            return False
        return True

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle:
            kernel = ctypes.WinDLL("kernel32")
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel.CloseHandle(handle)
