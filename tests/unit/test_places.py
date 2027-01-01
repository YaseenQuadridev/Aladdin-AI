"""The folders of SearXNG, the voice and Chrome can be changed, but only to a full path."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from aladdin.places import place

ROOT = Path(__file__).parents[2]


def test_the_default_counts_without_a_variable():
    assert place("ALADDIN_VOICE", "D:/Aladdin-voice") == Path("D:/Aladdin-voice")


@pytest.mark.parametrize(
    "wanted", [r"C:\My voice", "C:/My voice", r'"C:\My voice"', r" C:\My voice "])
def test_a_full_path_counts(monkeypatch, wanted):
    monkeypatch.setenv("ALADDIN_VOICE", wanted)
    assert str(place("ALADDIN_VOICE", "D:/x")).replace("\\", "/") == "C:/My voice"


@pytest.mark.parametrize("wanted", ["", " ", "voice", r".\voice", r"..\voice", "C:voice", r"\voice",
                                    r"\\other-computer\voice", "//other-computer/voice"])
def test_anything_else_does_not_count(monkeypatch, wanted):
    monkeypatch.setenv("ALADDIN_VOICE", wanted)
    assert place("ALADDIN_VOICE", "D:/Aladdin-voice") == Path("D:/Aladdin-voice")


@pytest.mark.parametrize(("variable", "ask", "default", "changed"), [
    ("ALADDIN_VOICE", "from aladdin.speech import FOLDER as f", "D:/Aladdin-voice", "C:/a b"),
    ("ALADDIN_CHROME", "from aladdin.control.chrome import PROFILE as f",
     "D:/Aladdin-chrome/profile", "C:/a b/profile"),
    ("ALADDIN_SEARXNG", "from aladdin.desktop.beside_core import SEARXNG as f",
     "D:/SearXNG", "C:/a b"),
])
def test_every_part_uses_its_variable(variable, ask, default, changed):
    def answer(**more):
        return subprocess.run(
            [sys.executable, "-c", f"{ask}; print(f.as_posix())"], check=True, text=True,
            capture_output=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src"), **more},
        ).stdout.strip()

    assert answer() == default
    assert answer(**{variable: "C:/a b"}) == changed


@pytest.mark.skipif(sys.platform != "win32", reason="these two files are for Windows")
@pytest.mark.parametrize("word", ["start", "stop"])
def test_the_two_web_search_files_use_the_variable(tmp_path, word):
    folder = tmp_path / "Search (x86) & more!"
    (folder / "searxng").mkdir(parents=True)
    (folder / f"{word}.bat").write_text("@echo made-up program\n@exit /b 7\n", encoding="ascii")

    def run(where):
        return subprocess.run(
            ["cmd.exe", "/d", "/c", str(ROOT / f"{word}-web-search.cmd")], check=False,
            text=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
            env={**os.environ, "ALADDIN_SEARXNG": str(where)},
        )

    found = run(folder)
    assert (found.returncode, found.stdout.strip()) == (7, "made-up program")
    assert run(folder.as_posix()).returncode == 7
    missing = run(tmp_path / "nothing (here)")
    assert "SearXNG is not installed" in missing.stdout
    assert missing.returncode == (1 if word == "start" else 0)
