"""The one-step check command must fail for anything new, and always in the control code."""

import importlib.util
from collections import Counter
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "aladdin_check", Path(__file__).resolve().parents[2] / "check.py")
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


def _found(*rows):
    return check._counted("ruff", [(file, 1, "F401", "unused") for file in rows])


def test_old_findings_pass_and_one_more_fails():
    limits = {"ruff src/aladdin/old.py F401": 1}
    old = "src/aladdin/old.py"
    assert check.over_the_limit(_found(old), limits) == []
    assert len(check.over_the_limit(_found(old, old), limits)) == 2
    assert check.over_the_limit(_found("src/aladdin/new.py"), limits)


def test_the_control_code_has_no_limit():
    file = "src/aladdin/control/rules.py"
    assert check.over_the_limit(_found(file), {f"ruff {file} F401": 9})


def test_a_missing_tool_is_no_pass(monkeypatch):
    monkeypatch.setattr(check, "LINT", Path("nowhere"))
    assert isinstance(check.ruff(), str) and isinstance(check.mypy(), str)
    assert check.over_the_limit((Counter(), []), {}) == []
