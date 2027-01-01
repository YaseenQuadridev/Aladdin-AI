"""Pictures of the screen, and the text in them.

Windows itself takes the picture and reads the text, on this computer only. A picture stays in
memory, unless the owner asked for a picture file. Windows of password managers are painted over.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from aladdin.control import ControlError
from aladdin.control.rules import holds_passwords

_WORKER = Path(__file__).with_name("screen_worker.ps1")
_SECONDS = 60  # with a nearly empty battery everything takes long
_NO_WINDOW = 0x08000000


def read_screen() -> list[str]:
    """The text on the whole screen, line by line from the top."""
    return _read(0, _windows_with_passwords())


def read_window(window: int) -> list[str]:
    """The text in one window, also when others cover it."""
    return _read(window, [])


def save_picture(folder: Path | None = None) -> Path:
    """Save the whole screen as a new PNG file, and return where it is.

    The folder is Aladdin's own. The Windows folder for pictures is often copied to the cloud.
    """
    folder = folder or Path.home() / ".aladdin" / "screenshots"
    name = f"screenshot-{datetime.now().astimezone():%Y-%m-%d-%H%M%S-%f}.png"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ControlError("The folder for screenshots could not be made.") from error
    path = folder / name
    _run(0, _windows_with_passwords(), path)
    if not path.is_file():
        raise ControlError("The screenshot could not be saved.")
    return path


def _read(window: int, hide: list[int]) -> list[str]:
    try:
        found = json.loads(_run(window, hide).decode("utf-8"))
        return [" ".join(str(line).split()) for line in found]
    except (ValueError, TypeError) as error:
        raise ControlError("The text on the screen could not be read.") from error


def _run(window: int, hide: list[int], path: Path | None = None) -> bytes:
    if sys.platform != "win32":
        raise ControlError("Screenshots work on Windows only.")
    command = [
        str(Path(os.environ["SystemRoot"], "System32/WindowsPowerShell/v1.0/powershell.exe")),
        "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(_WORKER),
        "-Window", str(int(window)), "-Hide", ",".join(str(int(one)) for one in hide),
    ]
    if path:
        command += ["-Save", str(path)]
    try:
        done = subprocess.run(
            command, capture_output=True, timeout=_SECONDS, creationflags=_NO_WINDOW, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ControlError("The screenshot did not work.") from error
    if done.returncode:
        raise ControlError("The screenshot did not work.")
    return done.stdout


def _windows_with_passwords() -> list[int]:
    """Every open window of a password manager."""
    if sys.platform != "win32":
        return []
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window, _):
        number = wintypes.DWORD()
        user.GetWindowThreadProcessId(window, ctypes.byref(number))
        if user.IsWindowVisible(window) and holds_passwords(_program(kernel, number.value)):
            found.append(window)
        return True

    user.EnumWindows(visit, 0)
    return found


def _program(kernel, number: int) -> str:
    """The name of a running program, such as "notepad"."""
    handle = kernel.OpenProcess(0x1000, False, number)  # only its name can be asked with this
    if not handle:
        return ""
    try:
        name = ctypes.create_unicode_buffer(1024)
        length = wintypes.DWORD(len(name))
        kernel.QueryFullProcessImageNameW(
            wintypes.HANDLE(handle), 0, name, ctypes.byref(length)
        )
        return Path(name.value).stem
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))
