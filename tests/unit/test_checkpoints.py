"""Checkpoints: no task text, and damage is noticed (M2)."""

import json

import pytest
from pydantic import ValidationError

from aladdin.orchestration.checkpoints import (
    CheckpointError,
    CheckpointSealer,
    InMemoryCheckpointStore,
)
from aladdin.task_models import VALID_TRANSITIONS, CheckpointContract, TaskState

CONTENT = {"request": "made-up text"}


def make(sealer, **changes):
    fields = {"task_id": "task-1", "state": TaskState.PLANNING, "stage": "plan", "sequence": 3,
              "content_digest": sealer.digest(CONTENT)}
    return sealer.seal(CheckpointContract(**{**fields, **changes}))


def test_saved_checkpoint_verifies_after_loading():
    sealer, store = CheckpointSealer(), InMemoryCheckpointStore()
    store.save_checkpoint(make(sealer))
    loaded = sealer.verify(store.load_checkpoint("task-1"), "task-1", CONTENT)
    assert loaded.state is TaskState.PLANNING
    assert store.list_checkpoint_ids() == ["task-1"]
    assert store.delete_checkpoint("task-1") and not store.checkpoint_exists("task-1")


@pytest.mark.parametrize("field,value", [
    ("task_id", "task-2"), ("state", "completed"), ("stage", "review"), ("sequence", 4),
    ("model_calls", 9), ("corrections", 9), ("content_digest", "0" * 64),
    ("integrity_hash", "0" * 64), ("integrity_hash", ""), ("created_at", "2020-01-01T00:00:00"),
])
def test_any_changed_field_is_noticed(field, value):
    sealer, store = CheckpointSealer(), InMemoryCheckpointStore()
    store.save_checkpoint(make(sealer))
    raw = json.loads(store._items["task-1"])
    raw[field] = value
    store._items["task-1"] = json.dumps(raw)
    with pytest.raises(CheckpointError):
        sealer.verify(store.load_checkpoint("task-1"), "task-1", CONTENT)


@pytest.mark.parametrize("raw", ["", "{", "{}", "null", '{"task_id": "secret made-up"}'])
def test_unreadable_checkpoint_is_refused_without_quoting_it(raw):
    store = InMemoryCheckpointStore()
    store._items["task-1"] = raw
    with pytest.raises(CheckpointError) as error:
        store.load_checkpoint("task-1")
    assert "secret" not in str(error.value)


def test_missing_foreign_and_mismatched_checkpoints_are_refused():
    sealer = CheckpointSealer()
    good = make(sealer)
    for checkpoint, task_id, content in [
        (None, "task-1", CONTENT),
        (good, "task-2", CONTENT),
        (good, "task-1", {"request": "other text"}),
        (make(CheckpointSealer()), "task-1", CONTENT),
    ]:
        with pytest.raises(CheckpointError):
            sealer.verify(checkpoint, task_id, content)


@pytest.mark.parametrize("extra", ["user_request_summary", "completed_outputs", "evidence"])
def test_contract_has_no_place_for_task_text(extra):
    with pytest.raises(ValidationError):
        make(CheckpointSealer(), **{extra: "made-up text"})
    with pytest.raises(ValidationError):
        make(CheckpointSealer(), stage="Made-up text!")


def test_every_running_state_can_stop_safely_and_finished_states_are_final():
    for state, targets in VALID_TRANSITIONS.items():
        assert (TaskState.SAFE_STOP in targets) == bool(targets), state
