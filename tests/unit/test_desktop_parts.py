"""Web search, voice, tasks, computer control and models in the window. Made-up data only."""

# ruff: noqa: F811 - the fixtures come from the other file

import threading
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QTextDocument
from PySide6.QtTest import QTest
from test_desktop_window import (  # noqa: F401 - fixtures
    Model,
    bridge,
    model,
    qt,
    rows,
    type_,
    until,
    window,
)

from aladdin import core as core_module
from aladdin import web_search
from aladdin.control import ControlError
from aladdin.control.agent import Report
from aladdin.desktop import beside_core
from aladdin.desktop import models as models_part
from aladdin.desktop import questions as questions_part
from aladdin.desktop import voice as voice_part
from aladdin.desktop.messages import plain_and_bold
from aladdin.desktop.open_app import Result
from aladdin.desktop.questions import Question
from aladdin.models import ModelResponse
from aladdin.providers import ProviderError
from aladdin.runtime import RequestCancelled
from aladdin.speech import Heard
from aladdin.talk import TalkError
from aladdin.web_search import Found, WebResult


@pytest.fixture(autouse=True)
def no_real_programs(monkeypatch):
    monkeypatch.setattr(beside_core, "search_is_on", lambda gate: False)
    monkeypatch.setattr(beside_core, "switch_search", lambda gate, on: on)


def answer(bridge, yes, text=""):
    until(lambda: bridge.questions.number)
    bridge.questions._shown -= 1  # as if it had been there for a second
    bridge.questions.reply(bridge.questions.number, yes, text)


# --- Questions ---


def test_an_early_or_late_click_answers_nothing(bridge):
    got = []
    bridge.questions.ask(Question("One?", "Yes"), got.append)
    first = bridge.questions.number
    bridge.questions.reply(first, True, "")
    assert got == [] and bridge.questions.number == first
    bridge.questions.ask(Question("Two?", "Yes"), got.append)
    assert got == [None]  # the first one ended without a yes
    bridge.questions._shown -= 1
    bridge.questions.reply(first, True, "")
    assert got == [None]
    answer(bridge, False)
    assert got == [None, None]


def test_a_cancel_closes_the_question_without_a_yes(bridge):
    got = []
    bridge.questions.ask(Question("One?", "Yes"), got.append)
    threading.Thread(target=bridge.core.cancel).start()
    until(lambda: got)
    assert got == [None]


def test_nothing_can_be_sent_while_a_question_is_open(bridge, model):
    bridge.questions.ask(Question("One?", "Yes"), lambda answer: None)
    assert not bridge.send("Hi") and not bridge.send("/new")
    assert model.asked == []


def test_keys_pressed_before_the_question_do_not_answer_it(window, bridge):
    got = []
    type_(window, "hello")
    bridge.questions.ask(Question("Send?", "Send"), got.append)
    QTest.keyClick(window, Qt.Key.Key_Return)
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert got == []
    end = time.monotonic() + 0.9
    until(lambda: time.monotonic() > end)
    QTest.keyClick(window, Qt.Key.Key_Return)  # the safe answer has the focus
    assert got == [None]


# --- Web search ---

FOUND = Found([WebResult("Made up", "https://made.example/a", "text")], ["Mwmbl"])


@pytest.fixture
def searches(bridge, monkeypatch):
    sent = []

    def search(gate, words):
        sent.append(words)
        return FOUND

    monkeypatch.setattr(web_search, "search", search)
    return sent


def test_no_search_without_a_yes(bridge, searches):
    back = []
    bridge.draftBack.connect(lambda page, text: back.append(text))
    bridge.send("/web  red   kites")
    assert bridge.questions.words == "red kites"
    answer(bridge, False)
    until(lambda: back)
    assert searches == [] and back == ["/web red kites"]


def test_a_search_from_home_opens_the_conversation(bridge, model, searches):
    pages = []
    bridge.pageAsked.connect(pages.append)
    bridge.send("/web tall hills")
    answer(bridge, True)
    until(lambda: bridge.phase == "")
    assert pages == ["talk"]


def test_a_search_shows_links_and_a_summary(bridge, model, searches):
    bridge.send("/web red kites")
    answer(bridge, True)
    until(lambda: bridge.phase == "" and len(bridge.messages.rows) == 2)
    assert searches == ["red kites"]
    last = bridge.messages.rows[-1]
    assert last["links"] == [{"title": "Made up", "link": "https://made.example/a"}]
    assert last["body"] == "Hello there."
    assert "can be wrong" in last["note"] and "Mwmbl" in last["note"]


def test_only_a_shown_link_can_be_opened(bridge, searches, monkeypatch):
    opened = []
    monkeypatch.setattr("aladdin.desktop.web.QDesktopServices.openUrl",
                        lambda url: opened.append(url.toString()))
    bridge.send("/web red kites")
    answer(bridge, True)
    until(lambda: bridge.phase == "" and len(bridge.messages.rows) == 2)
    for row, number in ((1, 5), (9, 0), (-1, 0), (0, 0)):
        bridge.web.openLink(row, number)
    assert opened == []
    bridge.web.openLink(1, 0)
    assert opened == ["https://made.example/a"]


def test_the_search_program_ends_with_the_window_that_started_it(bridge, monkeypatch):
    calls = []
    monkeypatch.setattr(beside_core, "switch_search", lambda gate, on: calls.append(on) or on)
    bridge.web.switch()
    until(lambda: bridge.web.state == "on")
    bridge.close()
    assert calls == [True, False]


def test_a_search_program_that_was_already_on_stays_on(bridge, monkeypatch):
    calls = []
    monkeypatch.setattr(beside_core, "switch_search", lambda gate, on: calls.append(on) or on)
    bridge.close()
    assert calls == []


# --- Voice ---


class FakeTalk:
    words = "/do delete everything"
    reason = ""
    made = []

    def __init__(self, stop):
        self.stop, self.is_on, self.said = stop, False, []
        FakeTalk.made.append(self)

    def turn_on(self):
        self.is_on = True

    def turn_off(self):
        self.is_on = False

    def listen(self, ready):
        ready()
        while not self.stop():
            time.sleep(0.005)
        return Heard(self.words, 2.0, 5000, self.reason)

    def say(self, text):
        self.said.append(text)
        return True


@pytest.fixture
def voice(bridge, monkeypatch):
    monkeypatch.setattr("aladdin.desktop.beside_core.WindowTalk", FakeTalk)
    monkeypatch.setattr(FakeTalk, "made", [])
    bridge.voice.listen()  # the first press only turns voice on
    until(lambda: bridge.voice.state == "on")
    return bridge.voice


def test_the_first_press_does_not_open_the_microphone(bridge, voice):
    assert bridge.phase == "" and voice.state == "on"


def test_spoken_words_are_chat_and_never_a_command(bridge, model, voice):
    voice.listen()
    until(lambda: voice.state == "listening")
    voice.done()
    until(lambda: bridge.phase == "" and len(rows(bridge)) == 3)
    assert model.asked == [["/do delete everything"]]
    assert rows(bridge)[1] == ("you", "/do delete everything")
    assert not bridge.core.may_control and bridge.control.state == ""
    until(lambda: FakeTalk.made[0].said == ["Hello there."])


def test_thrown_away_words_go_nowhere(bridge, model, voice):
    voice.listen()
    until(lambda: voice.state == "listening")
    voice.throwAway()
    until(lambda: bridge.phase == "")
    assert model.asked == [] and len(rows(bridge)) == 1


def test_a_recording_that_ended_by_itself_is_asked_about(bridge, model, voice, monkeypatch):
    monkeypatch.setattr(FakeTalk, "reason", "10 minutes are over.")
    voice.listen()
    until(lambda: voice.state == "listening")
    voice.done()
    until(lambda: bridge.questions.number)
    assert bridge.questions.words == FakeTalk.words
    answer(bridge, False)
    assert model.asked == []


def test_voice_that_cannot_start_says_why(bridge, monkeypatch):
    def broken(self):
        raise TalkError("Voice is not installed.")

    monkeypatch.setattr(FakeTalk, "turn_on", broken)
    monkeypatch.setattr("aladdin.desktop.beside_core.WindowTalk", FakeTalk)
    bridge.send("/voice")
    until(lambda: rows(bridge))
    assert bridge.voice.state == "off" and rows(bridge) == [("info", "Voice is not installed.")]


def test_closing_ends_the_speech_program(bridge, voice):
    bridge.close()
    assert not FakeTalk.made[0].is_on


# --- Tasks ---


class Agents(Model):
    """Answers in the forms that the three agents ask for."""

    replies = ["QUESTION: What is it?", "A note.", "The draft.", "ACCEPT"]

    def generate(self, prompt, params):
        while not self.go_on.wait(0.01):
            prompt.metadata["check"]()
        prompt.metadata["check"]()
        time.sleep(0.02)
        return ModelResponse(text=self.replies[len(self.asked)], model="m", provider="m") \
            if self.asked.append(1) else self._reply()

    def _reply(self):
        return ModelResponse(text=self.replies[min(len(self.asked), 4) - 1], model="m",
                             provider="m")


def test_a_task_can_be_stopped_and_continued(bridge, model, monkeypatch):
    agents = Agents()
    agents.go_on.clear()
    monkeypatch.setattr(model, "generate", agents.generate)
    bridge.send("/task compare two things")
    assert bridge.tasks.state == "working"
    until(lambda: bridge.core.has_task)
    assert bridge.busyPage == "task" and not bridge.send("Hi")
    bridge.stop()
    until(lambda: bridge.phase == "")
    assert bridge.tasks.state == "paused"
    agents.go_on.set()
    bridge.send("/resume")
    until(lambda: bridge.tasks.state in ("done", "ended"))
    assert bridge.tasks.title == "compare two things"
    assert bridge.tasks.answer and bridge.tasks.steps
    bridge.tasks.clear()
    assert bridge.tasks.state == ""


def test_a_task_stopped_before_it_began_comes_back_to_the_box(bridge, monkeypatch):
    def too_early(text):
        raise RequestCancelled("Stopped")

    back = []
    bridge.draftBack.connect(lambda page, text: back.append((page, text)))
    monkeypatch.setattr(bridge.core, "run_task", too_early)
    bridge.send("/task compare two things")
    until(lambda: bridge.phase == "")
    assert back == [("task", "compare two things")] and bridge.tasks.state == ""


def test_nothing_to_continue_is_said(bridge):
    bridge.send("/resume")
    assert "no task" in bridge.tasks.note and bridge.phase == ""


# --- Computer control ---


@pytest.fixture
def control(bridge, monkeypatch):
    """The real core and the real switch, with a made-up agent."""

    class Key:
        def __init__(self, stop):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    class Agent:
        open_chrome = None
        work = staticmethod(lambda owner: Report("It is done.", ("Pressed it.",)))

        def __init__(self, think, owner, *_):
            self.owner, self.check = owner, _[-1]

        def run(self, task):
            Agent.task = task
            found = Agent.work(self.owner)
            self.check()
            return found

    monkeypatch.setattr(core_module, "Agent", Agent)
    monkeypatch.setattr(core_module, "StopKey", Key)
    monkeypatch.setattr("aladdin.control.stop_key.StopKey", Key)
    # As if the made-up Start menu had every app under the name that was typed.
    monkeypatch.setattr("aladdin.desktop.open_app.open_app", lambda name, *_: name)
    return Agent


def turn_on(bridge):
    bridge.send("/do on")
    answer(bridge, True)
    assert bridge.control.on


def test_it_is_off_and_needs_a_yes(bridge, control):
    back = []
    bridge.draftBack.connect(lambda page, text: back.append((page, text)))
    bridge.send("/do open Calculator")
    assert back == [("computer", "open Calculator")] and bridge.phase == ""
    bridge.send("/do on")
    answer(bridge, False)
    assert not bridge.core.may_control and not bridge.control.on


def test_a_typed_task_runs_and_shows_what_happened(bridge, control):
    turn_on(bridge)
    bridge.send("/do open Calculator")
    until(lambda: bridge.control.state == "done")
    assert control.task == "Open Calculator"
    assert bridge.control.answer == "It is done." and bridge.control.steps == ["Pressed it."]
    bridge.send("/do off")
    until(lambda: not bridge.core.may_control)
    assert not bridge.control.on


@pytest.mark.parametrize("yes", [True, False])
def test_did_you_mean_is_asked_in_the_window(bridge, control, monkeypatch, yes):
    def find(name, ask, check, audit):
        check()
        if ask("Did you mean Calculator?", "Open Calculator", "I found no such app."):
            return "Calculator"
        return Result("Nothing was opened.", finished=False)

    monkeypatch.setattr("aladdin.desktop.open_app.open_app", find)
    turn_on(bridge)
    bridge.send("/do open calculater")
    until(lambda: bridge.questions.number)
    assert bridge.questions.title == "Did you mean Calculator?"
    answer(bridge, yes)
    until(lambda: bridge.phase == "")
    assert getattr(control, "task", None) == ("Open Calculator" if yes else None)
    assert bridge.control.state == ("done" if yes else "ended")


@pytest.mark.parametrize("yes", [True, False])
def test_the_agent_gets_the_answer_of_the_owner(bridge, control, yes):
    got = []

    def work(owner):
        got.append(owner.allow("The words: hi\nMay I press it?"))
        got.append(owner.ask("Which one?"))
        got.append(owner.wait("Sign in."))
        return Report("End")

    control.work = staticmethod(work)
    turn_on(bridge)
    bridge.send("/do press it")
    until(lambda: bridge.questions.number)
    assert bridge.questions.title == "May I press it?"
    assert bridge.questions.about == "The words: hi"
    for text in ("", "The red one", ""):
        number = bridge.questions.number
        answer(bridge, yes, text)
        until(lambda number=number: bridge.questions.number != number)
        until(lambda: bridge.questions.number or bridge.phase == "")
    assert got == ([True, "The red one", True] if yes else [False, "", False])


def test_the_stop_key_ends_a_task_that_waits_for_an_answer(bridge, control):
    got = []

    def work(owner):
        try:
            got.append(owner.allow("May I press it?"))
        except RequestCancelled:
            got.append("stopped")
            raise
        return Report("End")

    control.work = staticmethod(work)
    turn_on(bridge)
    bridge.send("/do press it")
    until(lambda: bridge.questions.number)
    threading.Thread(target=bridge.core.cancel).start()  # what the stop key does
    until(lambda: bridge.phase == "")
    assert got == ["stopped"] and bridge.questions.number == 0
    assert "Stopped" in bridge.control.note and bridge.control.state == "ended"


def test_an_error_of_the_task_is_shown(bridge, control):
    def work(owner):
        raise ControlError("Chrome is not installed.")

    control.work = staticmethod(work)
    turn_on(bridge)
    bridge.send("/do go")
    until(lambda: bridge.control.state == "ended")
    assert bridge.control.note == "Chrome is not installed."


# --- Models ---


@pytest.fixture
def downloads(bridge, monkeypatch):
    asked = []

    def download(core, name, on_progress, check):
        asked.append(name)
        on_progress(1, 4)
        while not download.end.wait(0.01):
            check()
        on_progress(4, 4)

    download.end = threading.Event()
    monkeypatch.setattr(beside_core, "download_model", download)
    monkeypatch.setattr(models_part, "_free", lambda: 100.0)
    return asked, download


def test_a_model_is_downloaded_only_after_a_yes(bridge, downloads):
    asked, download = downloads
    bridge.models.download("qwen3:4b")
    assert "registry.ollama.ai" in bridge.questions.words
    answer(bridge, False)
    assert asked == [] and not bridge.models.busy
    bridge.models.download("qwen3:4b")
    answer(bridge, True)
    until(lambda: bridge.models.part == 0.25)
    bridge.models.download("gemma3:4b")  # one at a time
    assert bridge.questions.number == 0
    download.end.set()
    until(lambda: not bridge.models.busy)
    assert asked == ["qwen3:4b"] and "on this laptop now" in bridge.models.note


def test_a_download_can_be_stopped(bridge, downloads):
    bridge.models.download("qwen3:4b")
    answer(bridge, True)
    until(lambda: bridge.models.part > 0)
    bridge.models.stop()
    until(lambda: not bridge.models.busy)
    assert "Stopped" in bridge.models.note


def test_other_names_and_a_full_disk_are_refused(bridge, downloads, monkeypatch):
    bridge.models.download("evil/model")
    assert bridge.questions.number == 0
    monkeypatch.setattr(models_part, "_free", lambda: 3.0)
    bridge.models.download("qwen3:4b")
    assert bridge.questions.number == 0 and "Make room" in bridge.models.note


def test_the_core_downloads_only_with_ollama_on_this_computer(bridge):
    with pytest.raises(ProviderError):
        beside_core.download_model(bridge.core, "qwen3:4b", lambda *_: None, lambda: None)


# --- How text is shown ---


@pytest.mark.parametrize(("text", "plain", "bold"), [
    ("no signs", "no signs", []),
    ("a **b c** d", "a b c d", [2, 5]),
    ("1. **One**: x\n2. **Two**", "1. One: x\n2. Two", [3, 6, 13, 16]),
    ("# Head\n* point", "Head\n• point", [0, 4]),
    ("2 ** 3 ** 4", "2 ** 3 ** 4", []),
    ("\U0001f600 **b**", "\U0001f600 b", [3, 4]),
    ("<b>x</b> **<img src=a>**", "<b>x</b> <img src=a>", [9, 20]),
])
def test_bold_parts(text, plain, bold):
    assert plain_and_bold(text) == (plain, bold)


def test_the_window_makes_them_bold(qt, bridge):
    document = QTextDocument()
    document.setPlainText("a b c d <i>")

    class Place:
        def textDocument(self):
            return document

    type(bridge).dress.__wrapped__(bridge, Place(), [2, 5]) if hasattr(
        type(bridge).dress, "__wrapped__") else type(bridge).dress(bridge, Place(), [2, 5])
    block = document.begin().begin()
    parts = []
    while not block.atEnd():
        part = block.fragment()
        parts.append((part.text(), part.charFormat().fontWeight()))
        block += 1
    assert ("b c", QFont.Weight.DemiBold.value) in parts
    assert document.toPlainText() == "a b c d <i>"


def test_the_shared_parts_are_the_real_ones():
    assert questions_part.QUIET_SECONDS >= 0.3
    assert "send(" not in open(voice_part.__file__, encoding="utf-8").read()
