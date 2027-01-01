"""Opening an app by name in the window. Made-up apps, and no real program is started."""

import ast
from pathlib import Path

import pytest

from aladdin.control import ControlError
from aladdin.control.agent import _ONLY_OPEN, _SITES, _named_sites
from aladdin.desktop import open_app as part
from aladdin.desktop.open_app import (
    MORE_SITES,
    Result,
    app_name,
    open_app,
    open_site,
    similar,
    site_name,
)
from aladdin.runtime import AuditWriter

APPS = {
    "Hermes": r"C:\made\hermes.exe", "Calculator": r"C:\made\calc.exe",
    "Visual Studio Code": r"C:\made\Code.exe", "Microsoft Store": r"C:\made\store.exe",
    "Registry Editor": r"C:\made\regedit.exe", "Spotify": r"C:\made\spotify.exe",
    "Notes help": "https://made.example/help", "Uninstall Hermes": r"C:\made\uninstall.exe",
}


class FakeWindows:
    def __init__(self, check=lambda: None):
        self.opened, self.closed, self.shows = [], False, True

    def _ask(self, do, **details):
        if do == "apps":
            return [{"id": f"id.{name}", "name": name, "target": target}
                    for name, target in APPS.items()]
        assert do == "open", "only opening is allowed here"
        self.opened.append(details["app"])

    def _raw_windows(self):
        return [{"apps": self.opened if self.shows else [], "paths": [], "title": ""}], ""

    def close(self):
        self.closed = True


@pytest.fixture
def run(tmp_path):
    def go(name, *answers):
        windows, asked, left = FakeWindows(), [], list(answers)

        def ask(title, yes, about):
            asked.append((title, about))
            return left.pop(0)

        log = tmp_path / "audit.jsonl"
        found = open_app(name, ask, lambda: None, AuditWriter(log), lambda check: windows)
        assert windows.closed
        return found, asked, windows.opened, log.read_text() if log.exists() else ""

    return go


@pytest.mark.parametrize(("task", "name"), [
    ("Open Hermes", "Hermes"), ("please open the Hermes app.", "Hermes"),
    ("can you launch visual studio code on my PC", "visual studio code"),
    ("start software called Spotify", "Spotify"), ("run calculater for me", "calculater"),
    ("open Notepad and write hi", ""), ("open YouTube", ""), ("open bbc.com", ""),
    ("open the settings page", ""), ("what is Hermes", ""), ("open", ""),
])
def test_only_a_plain_request_to_open_an_app_is_taken(task, name):
    assert app_name(task) == name


def test_the_sites_are_those_of_do():
    assert part.SITES == set(_SITES)


@pytest.mark.parametrize(("name", "first"), [
    ("calculater", "Calculator"), ("spotfy", "Spotify"), ("vs code", "Visual Studio Code"),
    ("store", "Microsoft Store"), ("hermess", "Hermes"), ("zzqx", None),
])
def test_similar_names(name, first):
    assert next(iter(similar(name, list(APPS))), None) == first


def test_a_blocked_app_is_opened_after_a_yes_and_recorded(run):
    found, asked, opened, log = run("hermes", True)
    assert isinstance(found, Result) and found.finished and opened == ["id.Hermes"]
    assert asked[0][0] == "Open Hermes?" and "never works inside it" in asked[0][1]
    assert "control_open" in log and '"done"' in log


def test_without_a_yes_nothing_is_opened(run):
    for name in ("hermes", "hermess"):
        found, asked, opened, log = run(name, False, False, False)
        assert not found.finished and asked and not opened and not log


def test_an_app_that_do_may_use_goes_there_with_its_exact_name(run):
    assert run("calculator")[:3] == ("Calculator", [], [])
    found, asked, opened, _ = run("calculater", True)
    assert found == "Calculator" and asked[0][0] == "Did you mean Calculator?" and not opened


def test_protected_programs_uninstallers_and_addresses_are_never_opened(run):
    found, asked, opened, _ = run("registry editor")
    assert not found.finished and "only you" in found.answer and not asked and not opened
    for name in ("uninstall hermes", "notes help"):
        found, asked, opened, _ = run(name, *[False] * 3)
        assert not opened and not any("help" in title or "Uninstall" in title
                                      for title, _ in asked)


def test_an_unknown_name_gets_a_plain_answer(run):
    found, asked, opened, _ = run("zzqx")
    assert 'no app called "zzqx"' in found.answer and not (found.finished or asked or opened)


def test_an_app_without_a_window_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(part, "_WINDOW_SECONDS", 0.05)
    windows = FakeWindows()
    windows.shows = False
    with pytest.raises(ControlError):
        open_app("hermes", lambda *_: True, lambda: None, AuditWriter(tmp_path / "a.jsonl"),
                 lambda check: windows)


@pytest.mark.parametrize(("task", "name", "own"), [
    ("Open ChatGPT in Chrome", "ChatGPT", False), ("open chatgpt on my browser", "chatgpt", True),
    ("open chrome and go to ChatGPT", "ChatGPT", False), ("go to ChatGPT", "ChatGPT", False),
    ("please open the ChatGPT website.", "ChatGPT", False),
    ("open youtube in my own Chrome", "youtube", True),
    ("open Chrome", "", False), ("open Calculator", "", False),
    ("go to youtube and play a song", "", False),
    ("open ChatGPT in Chrome and write hi", "", False),
])
def test_a_plain_request_to_open_a_website(task, name, own):
    assert site_name(task) == (name, own)


def test_a_website_goes_to_do_with_its_address():
    def never(*_):
        raise AssertionError("nothing to ask")

    assert open_site("ChatGPT", False, never) == "chatgpt.com"
    assert open_site("chatgpt", True, never) == "chatgpt.com in my Chrome"
    assert open_site("YouTube", False, never) == "YouTube"
    assert open_site("bbc.com", False, never) == "bbc.com"


def test_a_similar_website_is_asked_about():
    asked = []

    def ask(title, yes, about):
        asked.append(title)
        return True

    assert open_site("chatgtp", False, ask) == "chatgpt.com"
    assert asked == ["Did you mean chatgpt.com?"]
    assert not open_site("chatgtp", False, lambda *_: False).finished
    assert "no website" in open_site("zzqx", False, ask).answer and len(asked) == 1


def test_do_accepts_every_address_as_one_place_to_open():
    for address in MORE_SITES.values():
        places = _named_sites(f"Open {address}")
        assert [place.address for place in places] == [f"https://{address}"], address
        assert _ONLY_OPEN.match(f"Open {address}".replace(address, " ").strip())


def test_an_installed_app_comes_before_the_website(run):
    assert run("spotify")[0] == "Spotify"
    assert run("chatgpt")[:3] == ("chatgpt.com", [], [])


def test_this_part_can_only_list_and_open():
    tree = ast.parse(Path(part.__file__).read_text(encoding="utf-8"))
    asks = {n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call)
            and getattr(n.func, "attr", "") == "_ask"}
    assert asks == {"apps", "open"}
