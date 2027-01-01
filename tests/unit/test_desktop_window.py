"""The window with a made-up model. Skipped where PySide6 is not installed."""

import os
import re
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.desktop import app as desktop_app
from aladdin.desktop.bridge import COMMANDS, Bridge
from aladdin.models import ModelResponse
from aladdin.providers import MockProvider, ProviderStatus
from aladdin.runtime import AuditWriter

FOLDER = Path(desktop_app.FOLDER)


class Model(MockProvider):
    """Answers in pieces, and can wait in the middle until the test lets it go on."""

    def __init__(self):
        super().__init__({})
        self.pieces = ["Hello ", "there."]
        self.go_on = threading.Event()
        self.go_on.set()
        self.fails = None
        self.asked = []

    def generate(self, prompt, params):
        self.asked.append([m.content for m in prompt.messages if m.role == "user"])
        if self.fails:
            raise self.fails
        for number, piece in enumerate(self.pieces):
            if number:
                while not self.go_on.wait(0.01):
                    prompt.metadata["check"]()
            prompt.metadata["check"]()
            prompt.metadata.get("on_text", lambda piece: None)(piece)
        return ModelResponse(text="".join(self.pieces), model="m", provider="m")


@pytest.fixture(scope="session")
def qt():
    return QGuiApplication.instance() or QGuiApplication([])


def until(true, seconds=10):
    """Run the window until something is true. Unlike ``qWait`` this lets threads work."""
    loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + seconds
    timer.timeout.connect(lambda: loop.quit() if true() or time.monotonic() > end else None)
    timer.start(5)
    loop.exec()
    timer.stop()
    assert true()


@pytest.fixture
def model():
    return Model()


@pytest.fixture
def bridge(qt, model, tmp_path, monkeypatch):
    monkeypatch.setattr("aladdin.desktop.beside_core.search_is_on", lambda gate: False)

    def make():
        core = AladdinCore(
            config=Config(), provider=model, audit=AuditWriter(tmp_path / "audit.jsonl"))
        core.initialize(False)
        return core

    one = Bridge(make)
    one.start()
    until(lambda: one.state != "starting")
    yield one
    model.go_on.set()
    assert one.close()


def rows(bridge):
    return [(row["who"], row["body"]) for row in bridge.messages.rows]


def test_an_answer_arrives_in_pieces(bridge, model):
    model.go_on.clear()
    assert bridge.send("Hi")
    until(lambda: bridge.phase == "writing")
    assert rows(bridge) == [("you", "Hi"), ("aladdin", "Hello ")]
    assert not bridge.send("second")  # one request at a time
    model.go_on.set()
    until(lambda: bridge.phase == "")
    assert rows(bridge)[-1] == ("aladdin", "Hello there.")
    assert len(model.asked) == 1


def test_stop_keeps_nothing(bridge, model):
    model.go_on.clear()
    bridge.send("secret plan")
    until(lambda: bridge.phase == "writing")
    bridge.stop()
    until(lambda: bridge.phase == "")
    assert rows(bridge) == [("you", "secret plan")]
    assert "kept nothing" in bridge.messages.rows[0]["note"]
    model.go_on.set()
    bridge.send("next")
    until(lambda: bridge.phase == "")
    assert model.asked[-1] == ["next"]  # the stopped message is not sent again


def test_a_model_that_stops_gives_the_message_back(bridge, model):
    back = []
    bridge.draftBack.connect(lambda page, text: back.append(text))
    model.fails = RuntimeError("no connection")
    model._health_status = ProviderStatus.UNAVAILABLE
    bridge.send("  Keep me\nplease ")
    until(lambda: bridge.phase == "")
    assert back == ["  Keep me\nplease "]
    assert bridge.state == "offline"
    assert rows(bridge) == []
    assert not bridge.send("again")
    model._health_status, model.fails = ProviderStatus.HEALTHY, None
    bridge.checkModel()
    until(lambda: bridge.state == "ready")
    assert bridge.send("again")
    until(lambda: bridge.phase == "")


def test_an_error_is_shown_and_the_message_comes_back(bridge, model):
    back = []
    bridge.draftBack.connect(lambda page, text: back.append(text))
    model.fails = RuntimeError("something broke")
    bridge.send("Hi")
    until(lambda: bridge.phase == "")
    assert rows(bridge) == [("info", "Error: something broke")]
    assert back == ["Hi"]


@pytest.mark.parametrize("line", [name for name, *_ in COMMANDS if name != "/voice"]
                         + ["/do on", "/do x", "/web x", "/what"])
def test_a_command_never_reaches_the_model(bridge, model, line):
    assert bridge.send(line)
    assert bridge.phase == ""
    assert model.asked == []


def test_nothing_typed_after_search_is_shown(bridge):
    bridge.send("/search my private words")
    assert "private words" not in str(rows(bridge))


def test_new_forgets_the_conversation(bridge, model):
    bridge.send("one")
    until(lambda: bridge.phase == "")
    bridge.send("/new")
    assert rows(bridge) == []
    bridge.send("two")
    until(lambda: bridge.phase == "")
    assert model.asked[-1] == ["two"]


def test_the_list_has_every_command_of_the_terminal():
    from aladdin import __main__ as terminal

    shown = re.findall(r'print\("  (/[a-z]+)', Path(terminal.__file__).read_text("utf-8"))
    assert sorted(shown) == sorted(name for name, *_ in COMMANDS)


def test_the_list_gets_shorter_while_typing(bridge):
    def names(typed):
        return [one["name"] for one in bridge.commandsFor(typed)]

    assert len(names("/")) == len(COMMANDS)
    assert names("/se") == ["/session", "/services", "/search"]
    assert names("/do x") == names("hello") == names("") == []


def test_a_core_that_cannot_start_says_why(qt):
    def broken():
        raise ValueError("Unknown provider 'x'")

    one = Bridge(broken)
    one.start()
    until(lambda: one.state == "failed")
    assert "Unknown provider" in one.problem
    assert not one.send("hi")
    assert one.close()


def test_closing_while_an_answer_is_written_ends_it(qt, model, tmp_path):
    core = AladdinCore(config=Config(), provider=model, audit=AuditWriter(tmp_path / "a.jsonl"))
    core.initialize(False)
    one = Bridge(lambda: core)
    one.start()
    until(lambda: one.state == "ready")
    model.go_on.clear()
    one.send("Hi")
    until(lambda: one.phase == "writing")
    assert one.close(seconds=5)
    assert core.get_current_session() is None


@pytest.fixture
def window(bridge):
    engine, warnings = QQmlApplicationEngine(), []
    engine.warnings.connect(lambda found: warnings.extend(one.toString() for one in found))
    opened = desktop_app.open_window(engine, bridge)
    assert opened is not None, warnings
    QTest.qWait(20)
    yield opened
    assert warnings == []
    opened.close()
    del opened, engine


def type_(window, text):
    for character in text:
        QTest.keyClick(window, character)


def test_enter_sends_and_opens_the_conversation(window, bridge):
    type_(window, "Hi")
    QTest.keyClick(window, Qt.Key.Key_Return)
    until(lambda: bridge.phase == "")
    assert rows(bridge) == [("you", "Hi"), ("aladdin", "Hello there.")]
    assert window.property("page") == "talk"


def test_choosing_a_command_only_fills_the_box(window, bridge):
    type_(window, "/sta")
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert rows(bridge) == []
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert rows(bridge)[0][0] == "info"


def test_shift_enter_makes_a_new_line(window, bridge):
    type_(window, "a")
    QTest.keyClick(window, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    type_(window, "b")
    assert rows(bridge) == []
    QTest.keyClick(window, Qt.Key.Key_Return)
    until(lambda: bridge.phase == "")
    assert rows(bridge)[0] == ("you", "a\nb")


def test_every_page_opens(window):
    for page in ("home", "talk", "task", "computer", "memory", "models", "system"):
        window.setProperty("page", page)
        QTest.qWait(10)


def test_text_is_never_read_as_html():
    """Else an answer or a web page could load a picture, which goes to the internet."""
    for path in (FOLDER / "qml").glob("*.qml"):
        text = path.read_text("utf-8")
        assert not re.search(r"RichText|StyledText|MarkdownText|AutoText|WebView|XMLHttpRequest"
                             r"|openUrlExternally|https?:", text), path
        for kind in re.findall(r"\b(Text|TextEdit|TextArea) \{([^}]*)", text):
            assert "PlainText" in kind[1], (path, kind[0])


def test_the_window_writes_no_file_and_has_no_network():
    for path in FOLDER.glob("*.py"):
        text = path.read_text("utf-8")
        assert not re.search(r"\bopen\(|write_text|write_bytes|QSettings|QtNetwork|httpx|socket"
                             r"|urllib|import requests", text), path
