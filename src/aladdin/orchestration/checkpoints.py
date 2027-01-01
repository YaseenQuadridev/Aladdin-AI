"""Checkpoints for tasks (M2).

A checkpoint says where a task stopped. It never holds the request, the model's
replies or any other task text (D-001): the text stays in process memory with the
orchestrator, and the checkpoint only carries a keyed digest of it. The key is
random and never leaves the process, so a checkpoint cannot be used to guess the
text, and a damaged, swapped or older checkpoint is noticed before a task resumes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
from typing import Any

from pydantic import ValidationError

from aladdin.task_models import CheckpointContract


class CheckpointError(Exception):
    """A checkpoint could not be saved, or cannot be trusted."""


class CheckpointSealer:
    """Creates and verifies checkpoints with a key known only to this process."""

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)

    def digest(self, value: Any) -> str:
        data = json.dumps(value, sort_keys=True, ensure_ascii=True).encode("ascii")
        return hmac.new(self._key, data, hashlib.sha256).hexdigest()

    def seal(self, checkpoint: CheckpointContract) -> CheckpointContract:
        return checkpoint.model_copy(update={"integrity_hash": self._hash(checkpoint)})

    def verify(
        self, checkpoint: CheckpointContract | None, task_id: str, content: Any
    ) -> CheckpointContract:
        """Return the checkpoint if it is intact and belongs to this task and content."""
        if checkpoint is None:
            raise CheckpointError("The checkpoint is missing or unreadable")
        if not hmac.compare_digest(
            self._hash(checkpoint).encode(), checkpoint.integrity_hash.encode()
        ):
            raise CheckpointError("The checkpoint is damaged")
        if checkpoint.task_id != task_id or checkpoint.content_digest != self.digest(content):
            raise CheckpointError("The checkpoint does not match the task")
        return checkpoint

    def _hash(self, checkpoint: CheckpointContract) -> str:
        return self.digest(checkpoint.model_dump(mode="json", exclude={"integrity_hash"}))


class InMemoryCheckpointStore:
    """Keeps the newest checkpoint of each task until the program closes."""

    def __init__(self) -> None:
        self._items: dict[str, str] = {}
        self._lock = threading.Lock()

    def save_checkpoint(self, checkpoint: CheckpointContract) -> bool:
        with self._lock:
            self._items[checkpoint.task_id] = checkpoint.model_dump_json()
        return True

    def load_checkpoint(self, task_id: str) -> CheckpointContract | None:
        with self._lock:
            raw = self._items.get(task_id)
        if raw is None:
            return None
        try:
            return CheckpointContract.model_validate_json(raw)
        except ValidationError:
            # The validation message can quote the damaged content, so drop it.
            raise CheckpointError("The checkpoint is unreadable") from None

    def list_checkpoint_ids(self) -> list[str]:
        with self._lock:
            return list(self._items)

    def delete_checkpoint(self, task_id: str) -> bool:
        with self._lock:
            return self._items.pop(task_id, None) is not None

    def checkpoint_exists(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._items
