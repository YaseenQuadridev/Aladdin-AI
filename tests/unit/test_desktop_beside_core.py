"""What the window does beside the core, with made-up servers. It needs no PySide6."""

import json
import sys

import httpx
import pytest

from aladdin.desktop import beside_core
from aladdin.providers import ProviderError
from aladdin.runtime import OutboundGate
from aladdin.speech import Heard
from aladdin.talk import TalkError

HOME = "http://127.0.0.1:11434"


def _gate(handler):
    return OutboundGate(transport=httpx.MockTransport(handler))


def _pull(*lines, check=lambda: None):
    asked, seen = [], []

    def handler(request):
        asked.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, content="\n".join(json.dumps(line) for line in lines))

    beside_core._pull(_gate(handler), HOME, "made:1b", lambda *part: seen.append(part), check)
    return asked, seen


def test_a_download_sends_only_the_name_and_adds_up_the_parts():
    asked, seen = _pull(
        {"status": "pulling manifest"},
        {"status": "pulling a", "digest": "a", "total": 10, "completed": 5},
        {"status": "pulling b", "digest": "b", "total": 30},
        {"status": "pulling a", "digest": "a", "total": 10, "completed": 10},
        {"status": "success"},
    )
    assert asked == [(f"{HOME}/api/pull", {"model": "made:1b"})]
    assert seen == [(5, 10), (5, 40), (10, 40)]


@pytest.mark.parametrize("lines", [
    [{"error": "no such model"}], [{"status": "pulling manifest"}], [],
])
def test_a_download_that_does_not_finish_is_an_error(lines):
    with pytest.raises(ProviderError):
        _pull(*lines)


def test_a_download_can_be_stopped():
    def check():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _pull({"status": "pulling manifest"}, {"status": "success"}, check=check)


@pytest.mark.parametrize(("code", "on"), [(200, True), (500, False)])
def test_whether_web_search_is_on_is_asked_without_words(code, on):
    asked = []

    def handler(request):
        asked.append((str(request.url), request.content))
        return httpx.Response(code)

    assert beside_core.search_is_on(_gate(handler)) is on
    assert asked == [("http://127.0.0.1:8890/healthz", b"")]


def test_a_silent_recording_is_an_error_and_a_button_ends_it(monkeypatch):
    talk = beside_core.WindowTalk(lambda: True)
    loudest = [5000]
    monkeypatch.setattr(beside_core.speech, "hear",
                        lambda program, stop: Heard("hi", 2.0, loudest[0], "") if stop() else None)
    assert talk.listen(lambda: None).words == "hi"
    loudest[0] = 3
    with pytest.raises(TalkError):
        talk.listen(lambda: None)


@pytest.mark.parametrize(("name", "safe"), [("pythonw.exe", True), ("Aladdin.exe", False)])
def test_computer_control_needs_a_window_that_its_rules_block(monkeypatch, name, safe):
    monkeypatch.setattr(sys, "executable", f"D:\\made-up\\{name}")
    assert beside_core.window_is_off_limits() is safe
