"""The one path check for the file tools, used before the question and again at the file.

Nothing here contacts a network path: such a path is refused before it is looked up.
"""

from __future__ import annotations

import ctypes
import os
import re
from pathlib import Path, PureWindowsPath
from typing import IO, Any

_RESERVED = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])", re.IGNORECASE)


class PathRefused(ValueError):
    """The path is malformed, special, or belongs to Aladdin itself."""


def _is_private(path: Path) -> bool:
    """Aladdin's own files: all of its folder except the usual workspace in it."""
    own = (Path.home() / ".aladdin").resolve(strict=False)
    places = (path, *path.parents)
    return own in places and own / "workspace" not in places


def _check_text(path: str) -> None:
    text = path.replace("/", "\\")
    if not text.strip() or "\0" in text or text.startswith("\\\\"):
        raise PathRefused("Empty, network and device paths are not used")
    windows = PureWindowsPath(text)
    if windows.drive.startswith("\\") or bool(windows.drive) != bool(windows.root):
        raise PathRefused("The path must be whole, or relative to the workspace")
    for part in text[len(windows.drive):].split("\\"):
        if part == "..":
            raise PathRefused("The path may not go up")
        # "a.txt:b" would hide text beside the file, and Windows drops a last dot or space.
        if ":" in part or (part != "." and part.endswith((".", " "))):
            raise PathRefused("The path has a name that Windows changes")
        if _RESERVED.fullmatch(part.split(".")[0].strip()):
            raise PathRefused("The path is a Windows device name")


def resolve_target(workspace: str, path: str) -> tuple[Path, bool]:
    """The real location of ``path``, and whether it is inside the workspace.

    ``~`` is only expanded in the workspace setting: in a file name it is just a sign.
    """
    if not isinstance(workspace, str) or not isinstance(path, str):
        raise PathRefused("A path must be text")
    root = Path(workspace).expanduser()
    if not workspace.strip() or not root.is_absolute():
        raise PathRefused("The workspace setting must be a whole path")
    _check_text(str(root))
    _check_text(path)
    try:
        root = root.resolve(strict=False)
        target = (root / path).resolve(strict=False)
        if str(target).startswith("\\\\") or _is_private(root) or _is_private(target):
            raise PathRefused("The path leads to the network or to Aladdin's own files")
    except (OSError, RuntimeError) as error:
        raise PathRefused("The path cannot be looked up") from error
    return target, root == target or root in target.parents


def opened_at(handle: IO[Any], target: Path) -> bool:
    """Whether the open file really is ``target``. A folder may have been swapped since."""
    if os.name != "nt":
        return os.path.realpath(handle.name) == str(target)
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetFinalPathNameByHandleW.argtypes = [
        ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
    ]
    name = ctypes.create_unicode_buffer(32768)
    size = kernel.GetFinalPathNameByHandleW(msvcrt.get_osfhandle(handle.fileno()), name, 32768, 0)
    return 0 < size < 32768 and Path(name.value.removeprefix("\\\\?\\")) == target
