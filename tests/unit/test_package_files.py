"""An installed Aladdin has every file that it needs, not only the Python files."""

from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
NOT_USED = {"frontend"}  # a web page that no Python code uses


def test_every_other_file_is_named_in_pyproject():
    tomllib = pytest.importorskip("tomllib")  # comes with Python 3.11
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    source = ROOT / "src"
    named = {
        file
        for package, patterns in settings["tool"]["setuptools"]["package-data"].items()
        for pattern in patterns
        for file in source.joinpath(*package.split(".")).glob(pattern)
    }
    left_out = [
        str(file.relative_to(source))
        for file in (source / "aladdin").rglob("*")
        if file.is_file() and file.suffix not in {".py", ".pyc"} and file not in named
        and not NOT_USED & set(file.parts)
    ]
    assert left_out == []
