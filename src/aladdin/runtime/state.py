"""The state guard: one request at a time, and nothing happens after revocation.

The lock is held only for short checks and state changes, never while waiting
for a person, a network or a model, so revocation never waits for slow work.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")


class BusyError(RuntimeError):
    """Another request is running. Requests are refused, not queued."""


class RequestCancelled(RuntimeError):
    """The request was revoked. Its result must not be used, shown or stored."""


@dataclass(frozen=True)
class Ticket:
    """What one request carries: the session number it started with."""

    number: int


class StateGuard:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._number = 0
        self._running: Ticket | None = None
        self._shutdown = False
        self._on_revoke: list[Callable[[], object]] = []

    @property
    def owner_session(self) -> None:
        """No owner can be verified while OQ-013 is open."""
        return None

    @property
    def is_shut_down(self) -> bool:
        return self._shutdown

    @contextmanager
    def request(self) -> Iterator[Ticket]:
        with self._lock:
            if self._shutdown:
                raise RequestCancelled("Aladdin has been shut down")
            if self._running:
                raise BusyError("Another request is still running")
            ticket = self._running = Ticket(self._number)
        try:
            yield ticket
        finally:
            with self._lock:
                self._running = None

    def check(self, ticket: Ticket) -> None:
        """Call immediately before every model call, tool call, save and display."""
        with self._lock:
            self._check_locked(ticket)

    def commit(self, ticket: Ticket, action: Callable[[], T]) -> T:
        """Check and act as one step. ``action`` must be short and must not wait."""
        with self._lock:
            self._check_locked(ticket)
            return action()

    def revoke(self, reason: str = "revoked", then: Callable[[], object] | None = None) -> None:
        """Cancel the running request. Always accepted.

        ``then`` runs before any new request can start. It must be short and must not use
        this guard.
        """
        with self._lock:
            self._number += 1
            self._tell_locked()
            if then is not None:
                then()

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            self._number += 1
            self._tell_locked()

    def on_revoke(self, step: Callable[[], object]) -> Callable[[], None]:
        """Run ``step`` in every revocation. Returns a function that stops this.

        ``step`` must be short, must not wait and must not use this guard.
        """
        with self._lock:
            self._on_revoke.append(step)

        def stop() -> None:
            with self._lock:
                if step in self._on_revoke:
                    self._on_revoke.remove(step)

        return stop

    def _tell_locked(self) -> None:
        for step in self._on_revoke:
            try:
                step()
            except Exception:  # one failing step must not stop a revocation
                pass

    def _check_locked(self, ticket: Ticket) -> None:
        if self._shutdown:
            raise RequestCancelled("Aladdin has been shut down")
        # The very same ticket: one from a finished request must not work again.
        if ticket is not self._running or ticket.number != self._number:
            raise RequestCancelled("The request was cancelled and its result discarded")
