"""The only network client in Aladdin, with consent checked before every send.

Design sections 12.3 and 12.4, owner decision O16. A model running on this
computer needs no consent. Every other service is asked about once, can be
turned off at any time, and gets nothing until then. Consent covers ordinary
chat only and never personal passages (KD-002 stays denied).

Web search goes to a program on this computer that passes the words on to search
engines. Its consent is the owner's yes before every single search (``web_search.py``).
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from httpx import ConnectError, HTTPError, HTTPStatusError, TimeoutException

__all__ = [
    "ConnectError",
    "ConsentRequired",
    "ConsentStore",
    "HTTPError",
    "HTTPStatusError",
    "OutboundGate",
    "Service",
    "TimeoutException",
]

# Literal addresses only. The name "localhost" can be pointed elsewhere (design 14.3).
_LOOPBACK = {"127.0.0.1", "::1"}
_CLOUD_MODEL = re.compile(r"[:\-]cloud\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Service:
    """A provider name with its exact address. A new address is a new service."""

    name: str
    address: str

    @classmethod
    def of(cls, name: str, url: str) -> Service:
        parts = urlsplit(url)
        if parts.username is not None or parts.password is not None:
            # The address is shown, saved and recorded, so it may hold no secret.
            raise ValueError("A service address must not contain a user name or password")
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        port = f":{parts.port}" if parts.port else ""
        return cls(name, f"{parts.scheme}://{host}{port}".lower())


class ConsentRequired(RuntimeError):
    def __init__(self, service: Service) -> None:
        text = (
            f"Nothing was sent. '{service.name}' at {service.address} is an online "
            "service that has not been allowed."
        )
        if urlsplit(service.address).hostname == "localhost":
            text += " For a model on this computer, write 127.0.0.1 instead of localhost."
        super().__init__(text)
        self.service = service


class ConsentStore:
    """Allowed services, kept in a small file in a folder that passed its check."""

    def __init__(
        self,
        path: Path,
        folder_problem: Callable[[Path], str | None],
        file_problem: Callable[[Path], str | None] = lambda path: None,
    ) -> None:
        self._path = Path(path)
        self._folder_problem = folder_problem
        self._file_problem = file_problem
        self._lock = threading.Lock()
        self._turned_off: set[Service] = set()
        self._all_off = False

    def problem(self, create: bool = False) -> str | None:
        """Why consent cannot be given or used now, or ``None``.

        With ``create``, the folder is made first so that it can be checked.
        """
        if create:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                return "the folder could not be created"
        try:
            problem = self._folder_problem(self._path.parent)
            if problem is None and self._path.exists():
                problem = self._file_problem(self._path)
            return problem
        except OSError:
            return "the saved list could not be checked"

    def allowed(self) -> dict[Service, str]:
        """Allowed services and their dates. Empty if anything is wrong."""
        with self._lock:
            if self._all_off or self.problem() is not None:
                return {}
            try:
                entries = self._load()
            except OSError:
                return {}
            return {s: d for s, d in entries.items() if s not in self._turned_off}

    def saved(self) -> dict[Service, str]:
        """What the file says, even while the folder check stops it from being used.

        Raises ``OSError`` if the file is damaged or unreadable.
        """
        with self._lock:
            return self._load()

    def is_allowed(self, service: Service) -> bool:
        return service in self.allowed()

    def allow(self, service: Service) -> None:
        """Record the owner's own answer. Only Aladdin's window may call this."""
        with self._lock:
            problem = self.problem()
            if problem is not None:
                raise PermissionError(f"Online services cannot be allowed yet: {problem}")
            entries = {} if self._all_off else self._load()
            # A turn-off that could not be saved earlier still counts.
            entries = {s: d for s, d in entries.items() if s not in self._turned_off}
            entries[service] = datetime.now(timezone.utc).date().isoformat()
            self._save(entries)
            self._turned_off.discard(service)
            self._all_off = False

    def turn_off(self, service: Service | None = None) -> None:
        """Turn off one service, or all of them if none is given.

        Applies at once, even if it cannot be saved (``OSError`` still raises). The
        folder check does not matter here: turning off must always work.
        """
        with self._lock:
            if service is None:
                # The old content is not needed, so this also repairs a damaged file.
                self._all_off = True
                if self._path.exists():
                    self._save({})
                return
            self._turned_off.add(service)
            entries = self._load()
            if entries.pop(service, None) is not None:
                self._save(entries)

    def _load(self) -> dict[Service, str]:
        """Raises ``OSError`` for a damaged file, so that it is not mistaken for empty."""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("not a list")
            return {Service(str(e["name"]), str(e["address"])): str(e["date"]) for e in data}
        except FileNotFoundError:
            return {}
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            raise OSError("The list of allowed services is damaged") from error

    def _save(self, entries: dict[Service, str]) -> None:
        data = [{"name": s.name, "address": s.address, "date": d} for s, d in entries.items()]
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(self._path)


class OutboundGate:
    """Holds the network client. Proxies are ignored and redirects refused."""

    def __init__(self, consent: ConsentStore | None = None, transport: Any = None) -> None:
        self._consent = consent
        self._client = httpx.Client(
            trust_env=False, follow_redirects=False, transport=transport
        )

    @property
    def consent(self) -> ConsentStore | None:
        return self._consent

    def needs_consent(self, name: str, url: str, model: str = "") -> Service | None:
        """The service that would need consent for this send, or ``None``."""
        if urlsplit(url).hostname in _LOOPBACK and not _CLOUD_MODEL.search(model):
            return None
        return Service.of(name, url)

    def client_for(self, name: str, model: str = "", timeout: float = 30.0) -> _GatedClient:
        return _GatedClient(self, name, model, timeout)

    def send(
        self, name: str, model: str, method: str, url: str, **options: Any
    ) -> httpx.Response:
        self._check(name, model, url, options)
        return self._client.request(method, url, **options)

    def stream(self, name: str, model: str, method: str, url: str, **options: Any) -> Any:
        """Like ``send``, for reading a reply piece by piece in a ``with`` block."""
        self._check(name, model, url, options)
        return self._client.stream(method, url, **options)

    def _check(self, name: str, model: str, url: str, options: dict[str, Any]) -> None:
        if set(options) - {"json", "timeout"}:
            raise TypeError("Only a body and a time limit can be given")  # no redirects
        self._client.cookies.clear()  # a cookie could link separate conversations
        service = self.needs_consent(name, url, model)
        if service and not (self._consent and self._consent.is_allowed(service)):
            raise ConsentRequired(service)


class _GatedClient:
    """What a provider holds instead of a network client."""

    def __init__(self, gate: OutboundGate, name: str, model: str, timeout: float) -> None:
        self._gate = gate
        self._name = name
        self._model = model
        self._timeout = timeout

    def post(self, url: str, **options: Any) -> httpx.Response:
        options.setdefault("timeout", self._timeout)
        return self._gate.send(self._name, self._model, "POST", url, **options)

    def stream(self, method: str, url: str, **options: Any) -> Any:
        options.setdefault("timeout", self._timeout)
        return self._gate.stream(self._name, self._model, method, url, **options)

    def get(self, url: str, **options: Any) -> httpx.Response:
        options.setdefault("timeout", self._timeout)
        return self._gate.send(self._name, self._model, "GET", url, **options)
