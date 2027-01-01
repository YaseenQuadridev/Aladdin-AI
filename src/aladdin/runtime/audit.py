"""Audit records that report their own failures (design section 15, PRD-SAF-006).

Records hold facts about an action, never message text. A writer that cannot
save raises ``AuditError`` so the caller can stop the action. The file is an
ordinary file: it shows what happened but does not prove nobody edited it.
"""

from __future__ import annotations

import json
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

MAX_TRIES = 3
MAX_TEXT = 200
MAX_NAME = 60
RETENTION_DAYS = 30
# Compared without spaces, hyphens and underscores.
_SECRET_WORDS = (
    "password", "passwd", "pwd", "passphrase", "secret", "token", "apikey", "authorization",
    "credential", "cookie", "privatekey", "bearer",
)
_SECRET_NAMES = {"code", "pin"}  # only as the whole name: "country_code" is harmless
_SECRET_TEXT = (*_SECRET_WORDS, "code=", "pin=")


def _plain(text: str) -> str:
    return re.sub(r"[\s_-]", "", text.lower())


def _is_secret_name(name: str) -> bool:
    plain = _plain(name)
    return plain in _SECRET_NAMES or any(word in plain for word in _SECRET_WORDS)


class AuditError(RuntimeError):
    """The record could not be saved. The action it describes must not run."""


class Fixed(str):
    """Text written by Aladdin itself, so a word such as "authorization" in it is harmless.

    Never use it for anything a person, a model, a file or a website wrote.
    """


def redact(value: Any, name: str = "") -> Any:
    """Hide secrets and replace long text with its length (owner decision O12).

    Text that mentions a secret, such as "?token=abc", is hidden as a whole. A secret
    without any such word next to it cannot be recognised.
    """
    if _is_secret_name(name):
        return "[redacted]"
    if isinstance(value, dict):
        clean = {str(k)[:MAX_NAME]: redact(v, str(k)) for k, v in value.items()}
        # {"key": "bank_password", "value": ...}: the value is the secret.
        labels = [str(value.get(field, "")) for field in ("key", "name")]
        if "value" in clean and any(_is_secret_name(label) for label in labels):
            clean["value"] = "[redacted]"
        return clean
    if isinstance(value, (list, tuple)):
        return [redact(v, name) for v in value]
    if isinstance(value, str):
        if isinstance(value, Fixed) and len(value) <= MAX_TEXT:
            return str(value)
        if len(value) > MAX_TEXT or any(word in _plain(value) for word in _SECRET_TEXT):
            return f"[{len(value)} characters]"
        return value
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return f"[{type(value).__name__}]"


def _is_record(entry: Any) -> bool:
    """Whether a saved line has the fields every record has. A bad time raises ValueError."""
    return (
        isinstance(entry, dict)
        and all(isinstance(entry.get(name), str) for name in ("record", "time", "event"))
        and datetime.fromisoformat(entry["time"]).tzinfo is not None
    )


class AuditWriter:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        if not self._path.is_absolute():
            raise ValueError("The audit log path must be absolute")
        self._lock = threading.Lock()  # saving and cleaning must not overlap
        self._checked: tuple[int, int] | None = None

    def record(self, event: str, **facts: Any) -> str:
        """Save one record and return its random record number."""
        number = secrets.token_hex(8)
        fixed = {
            "record": number,
            "time": datetime.now(timezone.utc).isoformat(),
            "event": event,
        }
        # Repeated at the end, so that no fact can replace one of these.
        entry = {**fixed, **redact(facts), **fixed}
        line = (json.dumps(entry, ensure_ascii=True) + "\n").encode("ascii")
        try:
            with self._lock:
                self._save(line)
        except AuditError:
            print("Warning: the audit record could not be saved.", file=sys.stderr)
            raise
        return number

    def _save(self, line: bytes) -> None:
        for attempt in range(1, MAX_TRIES + 1):
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._check_intact()
                self._append(line)
                return
            except OSError as error:
                if attempt == MAX_TRIES:
                    raise AuditError("The audit record could not be saved") from error
                time.sleep(0.1 * attempt)

    def _append(self, line: bytes) -> None:
        """Add the whole line or nothing. Half a line would block the log for good."""
        with self._path.open("ab", buffering=0) as handle:
            size = handle.seek(0, 2)
            try:
                if handle.write(line) != len(line):
                    raise OSError("The disk is full")
            except OSError:
                handle.truncate(size)
                raise
        self._checked = self._state()

    def _state(self) -> tuple[int, int]:
        info = self._path.stat()
        return info.st_size, info.st_mtime_ns

    def _check_intact(self) -> None:
        """Never append to a damaged log: the new record would be unreadable.

        A file that has not changed since this writer last checked it is not read again.
        """
        if not self._path.is_file() or not self._path.stat().st_size:
            return
        state = self._state()
        if state == self._checked:
            return
        self.read()
        with self._path.open("rb") as handle:
            handle.seek(-1, 2)
            if handle.read(1) != b"\n":
                raise AuditError("The audit log ends in an unfinished record")
        self._checked = state

    def read(self) -> list[dict[str, Any]]:
        """All records. A damaged log raises instead of being silently replaced."""
        try:
            if not self._path.exists():
                return []
            lines = self._path.read_text(encoding="utf-8").splitlines()
            entries = [json.loads(line) for line in lines if line.strip()]
            if not all(_is_record(entry) for entry in entries):
                raise ValueError("not an audit log")
            return entries
        except (OSError, ValueError, RecursionError) as error:
            raise AuditError("The audit log is damaged or unreadable") from error

    def unfinished(self) -> list[str]:
        """Records of actions announced with ``about_to`` that have no outcome."""
        entries = self.read()
        done = {str(entry.get("about")) for entry in entries if entry["event"] == "outcome"}
        return [e["record"] for e in entries if e["event"] == "about_to" and e["record"] not in done]

    def prune(self, now: datetime | None = None) -> int:
        """Delete records older than the retention period. Returns how many."""
        with self._lock:
            return self._prune(now)

    def _prune(self, now: datetime | None) -> int:
        limit = (now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
        entries = self.read()
        kept = [e for e in entries if datetime.fromisoformat(e["time"]) >= limit]
        if len(kept) == len(entries):
            return 0
        temporary = self._path.with_suffix(".tmp")
        try:
            temporary.write_text("".join(json.dumps(e) + "\n" for e in kept), encoding="utf-8")
            temporary.replace(self._path)
        except OSError as error:
            raise AuditError("Old audit records could not be removed") from error
        return len(entries) - len(kept)
