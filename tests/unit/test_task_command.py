"""Joining M2 and M3: tasks run through Core and are forgotten with it."""

import pytest

from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.models import ModelResponse
from aladdin.orchestration import TaskError
from aladdin.providers import MockProvider
from aladdin.runtime import AuditWriter, RequestCancelled


def _core(tmp_path):
    provider = MockProvider({"name": "mock"})
    provider.set_default_response(ModelResponse(text="NONE"))
    core = AladdinCore(
        config=Config(), provider=provider, audit=AuditWriter(tmp_path / "a.jsonl")
    )
    core.initialize()
    return core, provider


def test_a_task_runs_and_its_text_is_not_recorded(tmp_path):
    core, _ = _core(tmp_path)
    result = core.run_task("synthetic private wording")
    assert result.state.value in ("completed", "failed", "human_review")
    assert "synthetic private wording" not in (tmp_path / "a.jsonl").read_text("utf-8")


@pytest.mark.parametrize("action", ["new_provider", "shutdown"])
def test_old_tasks_cannot_be_resumed_or_resent(tmp_path, action):
    core, _ = _core(tmp_path)
    core.run_task("synthetic")
    if action == "shutdown":
        core.shutdown()
        with pytest.raises(RuntimeError):
            core.resume_task()
    else:
        core.set_provider(MockProvider({"name": "mock"}))
        with pytest.raises(TaskError):
            core.resume_task()


def test_cancelling_a_task_stops_the_next_model_call(tmp_path):
    core, provider = _core(tmp_path)
    calls = []

    def generate(prompt, params):
        calls.append(1)
        core.cancel()
        return ModelResponse(text="NONE")

    provider.generate = generate
    with pytest.raises(RequestCancelled):
        core.run_task("synthetic")
    assert len(calls) == 1
