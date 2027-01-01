"""Checks that a protected folder cannot be changed or read by other accounts.

Design section 10.4. This only reads permissions; it never changes them.
Anything that cannot be checked counts as unsafe.
"""

from __future__ import annotations

import ctypes
import os
import stat
from collections.abc import Callable
from pathlib import Path

# SYSTEM, Administrators, CREATOR OWNER, OWNER RIGHTS
_TRUSTED_SIDS = {"S-1-5-18", "S-1-5-32-544", "S-1-3-0", "S-1-3-4"}
_INHERIT_ONLY = 0x08
_INHERITED_BY_CHILDREN = 0x01 | 0x02  # by files, by folders
_ALLOW_ACE = 0
_DENY_ACE = 1
# add file, add folder, delete child, delete, change permissions, take ownership,
# generic write, generic all
_CHANGE_BITS = 0x2 | 0x4 | 0x40 | 0x10000 | 0x40000 | 0x80000 | 0x40000000 | 0x10000000
# read or list, generic read
_READ_BITS = 0x1 | 0x80000000

# (owner SID, [(ace type, flags, access mask, SID)]); None for a missing list
AclReader = Callable[[Path], "tuple[str, list[tuple[int, int, int, str]] | None]"]


def protected_folder() -> Path:
    """The one absolute protected folder. Settings cannot move it.

    It is separate from the folder holding the older database (decision O8).
    """
    return Path.home() / ".aladdin" / "protected"


def folder_problem(
    folder: Path,
    *,
    top: Path | None = None,
    reader: AclReader | None = None,
    user_sid: str | None = None,
) -> str | None:
    """Return why ``folder`` may not hold protected files, or ``None`` if it may."""
    try:
        folder = Path(folder)
        top = Path(top) if top else Path.home()
        if not folder.is_absolute() or str(folder).startswith("\\\\"):
            return "it is not a local folder"
        if folder != top and top not in folder.parents:
            return "it is outside the Windows profile folder"
        if reader is None:
            if os.name != "nt":
                return "folder permissions cannot be checked on this system"
            if ctypes.windll.kernel32.GetDriveTypeW(folder.anchor) != 3:
                return "it is not on a fixed local drive"
            reader = _read_acl
        trusted = _TRUSTED_SIDS | {user_sid or _current_user_sid()}

        current = folder
        while True:
            info = current.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return f"{current} is not a normal folder"
            owner, entries = reader(current)
            if owner not in trusted:
                return f"{current} belongs to another account"
            if entries is None:
                return f"{current} is open to everyone"
            forbidden = _CHANGE_BITS | (_READ_BITS if current == folder else 0)
            for kind, flags, mask, sid in entries:
                if kind == _DENY_ACE or sid in trusted:
                    continue
                # A rule that only passes down still matters on the protected
                # folder itself, because new files inside it receive it.
                passed_down = current == folder and flags & _INHERITED_BY_CHILDREN
                if flags & _INHERIT_ONLY and not passed_down:
                    continue
                if kind != _ALLOW_ACE:
                    return f"{current} has a permission that cannot be checked"
                if mask & forbidden:
                    return f"another account or group can use {current}"
            if current == top:
                return None
            current = current.parent
    except OSError:
        return "its permissions could not be read"


def file_problem(
    path: Path, *, reader: AclReader | None = None, user_sid: str | None = None
) -> str | None:
    """The same test for one existing file: its own permissions can differ."""
    try:
        path = Path(path)
        if not stat.S_ISREG(path.lstat().st_mode):
            return f"{path} is not a normal file"
        if reader is None:
            if os.name != "nt":
                return "file permissions cannot be checked on this system"
            reader = _read_acl
        trusted = _TRUSTED_SIDS | {user_sid or _current_user_sid()}
        owner, entries = reader(path)
        if owner not in trusted or entries is None:
            return f"another account can use {path}"
        for kind, flags, mask, sid in entries:
            if kind == _DENY_ACE or sid in trusted or flags & _INHERIT_ONLY:
                continue
            if kind != _ALLOW_ACE or mask & (_CHANGE_BITS | _READ_BITS):
                return f"another account or group can use {path}"
        return None
    except OSError:
        return "its permissions could not be read"


def _sid_text(sid: int) -> str:
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    text = ctypes.c_void_p()
    if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise OSError(ctypes.get_last_error(), "cannot read an account identifier")
    try:
        return ctypes.wstring_at(text.value)
    finally:
        kernel.LocalFree(text)


def _current_user_sid() -> str:
    if os.name != "nt":
        return ""
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
    ]
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x8, ctypes.byref(token)):
        raise OSError(ctypes.get_last_error(), "cannot read the current account")
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise OSError(ctypes.get_last_error(), "cannot read the current account")
        return _sid_text(ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0])
    finally:
        kernel.CloseHandle(token)


def _read_acl(path: Path) -> tuple[str, list[tuple[int, int, int, str]] | None]:
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.POINTER(ctypes.c_void_p)
    advapi.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
        pointer, pointer, pointer, pointer, pointer,
    ]
    advapi.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, pointer]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    status = advapi.GetNamedSecurityInfoW(
        str(path), 1, 0x1 | 0x4,  # file object; owner and permission list
        ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(descriptor),
    )
    if status:
        raise OSError(status, "cannot read permissions")
    try:
        owner_sid = _sid_text(owner.value)
        if not dacl.value:
            return owner_sid, None
        count = ctypes.cast(dacl.value + 4, ctypes.POINTER(wintypes.WORD))[0]
        entries = []
        for index in range(count):
            ace = ctypes.c_void_p()
            if not advapi.GetAce(dacl, index, ctypes.byref(ace)):
                raise OSError(ctypes.get_last_error(), "cannot read a permission")
            kind, flags = ctypes.string_at(ace.value, 2)
            mask = ctypes.cast(ace.value + 4, ctypes.POINTER(wintypes.DWORD))[0]
            sid = _sid_text(ace.value + 8) if kind in (_ALLOW_ACE, _DENY_ACE) else ""
            entries.append((kind, flags, mask, sid))
        return owner_sid, entries
    finally:
        kernel.LocalFree(descriptor)
