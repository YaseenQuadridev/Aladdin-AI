"""Ctrl+Alt+Q stops ``/do`` from anywhere, also while another window is in front.

Windows itself watches for the key and tells a small process that does nothing else. So a busy
main program cannot miss it. If the key cannot be reserved, or the small process ends by itself,
the task does not start or is stopped.

This file is also that small process, and so it imports nothing of Aladdin at the top.
"""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
from collections.abc import Callable
from types import TracebackType

NAME = "Ctrl+Alt+Q"
_START_SECONDS = 20
_CTRL_ALT_NO_REPEAT = 0x4003
_Q = 0x51
_HOTKEY = 0x0312


class StopKey:
    """``with StopKey(stop):`` calls ``stop`` from another thread when the key is pressed."""

    def __init__(self, stop: Callable[[], object], command: list[str] | None = None) -> None:
        self._stop = stop
        self._command = command or [sys.executable, "-I", __file__]
        self._process: subprocess.Popen[bytes] | None = None
        self._finished = False

    def __enter__(self) -> StopKey:
        from aladdin.control import ControlError

        ready: queue.Queue[bool] = queue.Queue()
        try:
            self._process = subprocess.Popen(
                self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                # A group of its own, so that Ctrl+C in Aladdin's window does not end it.
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
            threading.Thread(target=self._listen, args=(ready,), daemon=True).start()
            works = ready.get(timeout=_START_SECONDS)
        except (OSError, queue.Empty):
            works = False
        except BaseException:
            self._end()
            raise
        if not works:
            self._end()
            raise ControlError(
                f"The stop key {NAME} could not be reserved, so nothing was started. Another "
                "program may use it."
            )
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._end()

    def _listen(self, ready: queue.Queue[bool]) -> None:
        pipe = self._process.stdout if self._process else None
        if pipe is None:
            ready.put(False)
            return
        works = pipe.readline().strip() == b"ready"
        ready.put(works)
        if works:
            pipe.readline()  # waits for the key, or for the end of the small process
            if not self._finished:
                self._stop()

    def _end(self) -> None:
        self._finished = True
        if self._process is not None:
            self._process.kill()
            self._process.wait()
            if self._process.stdin is not None:
                self._process.stdin.close()


def _watch() -> int:
    import ctypes
    import os
    from ctypes import wintypes

    user = ctypes.WinDLL("user32")
    if not user.RegisterHotKey(None, 1, _CTRL_ALT_NO_REPEAT, _Q):
        return 1

    def end_with_aladdin() -> None:
        sys.stdin.buffer.read()  # ends when Aladdin is gone
        os._exit(0)

    threading.Thread(target=end_with_aladdin, daemon=True).start()
    print("ready", flush=True)
    message = wintypes.MSG()
    while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        if message.message == _HOTKEY:
            print("stop", flush=True)
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(_watch())
