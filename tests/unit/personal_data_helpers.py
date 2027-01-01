"""Stand-ins for the locked parts. All text used with them is made up."""

from __future__ import annotations

from pathlib import Path

from aladdin.memory.access import Action, CoreAccess, Permit, Verification
from aladdin.memory.protected_store import ProtectedStore
from aladdin.runtime import AuditError, StateGuard


class SignedInGuard(StateGuard):
    """The real guard, with a pretend owner session. Exists only in tests."""

    signed_in = True

    @property
    def owner_session(self):
        return "pretend owner" if self.signed_in else None


class PretendAccess(CoreAccess):
    """The real permit rules, with a pretend yes. Exists only in tests."""

    def __init__(self, guard: StateGuard, ticket) -> None:
        super().__init__(guard, ticket)
        self.proved = set(Verification)
        self.requested: list[Action] = []

    def _verified(self, needed: Verification) -> bool:
        return needed in self.proved

    def request(self, action: Action) -> Permit:
        self.requested.append(action)
        return super().request(action)


class RecordingAudit:
    """Keeps records in memory, and can fail on a chosen record."""

    def __init__(self) -> None:
        self.records: list[dict] = []
        self.fail_on: str | None = None

    def record(self, event: str, **facts) -> str:
        if event == self.fail_on:
            raise AuditError("The audit record could not be saved")
        self.records.append({"event": event, **facts})
        return f"record-{len(self.records)}"


def new_store(tmp_path: Path, store_id: str = "store-1") -> ProtectedStore:
    folder = tmp_path / "protected"
    folder.mkdir(exist_ok=True)
    return ProtectedStore.create(folder, store_id, lambda _: None)


def reopen(tmp_path: Path, store_id: str = "store-1") -> ProtectedStore:
    fine = lambda _: None  # noqa: E731
    return ProtectedStore.open(tmp_path / "protected", store_id, fine, fine)
