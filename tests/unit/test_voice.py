"""Voice: packages load only when used, off means off, and nothing outlives a cancel."""

from __future__ import annotations

import subprocess
import sys
import threading
from types import ModuleType, SimpleNamespace

import pytest

import aladdin.voice as voice

OK, ERROR = voice.VoiceStatus.OK, voice.VoiceStatus.ERROR


class FakeEngine:
    def __init__(self, log):
        self.log, self.queue = log, []

    def setProperty(self, *args):
        pass

    def getProperty(self, name):
        return [SimpleNamespace(id="David")]

    def say(self, text):
        self.queue.append(text)

    def runAndWait(self):
        self.log.extend(self.queue)
        self.queue.clear()

    def stop(self):
        self.queue.clear()


@pytest.fixture
def spoken(monkeypatch):
    """Everything the fake speech engine said out loud."""
    log: list[str] = []
    module = ModuleType("pyttsx3")
    module.init = lambda: FakeEngine(log)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyttsx3", module)
    return log


def _core(**changes):
    parts = {
        "process_message": lambda text: SimpleNamespace(text="answer", model="m", provider="p"),
        "get_current_session": lambda: None,
        "cancel": lambda: None,
    }
    return SimpleNamespace(**(parts | changes))


def test_importing_voice_loads_no_voice_package():
    code = (
        "import sys; sys.modules['pyttsx3'] = None; sys.modules['speech_recognition'] = None;"
        "import aladdin.voice"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)


def test_a_missing_speech_package_is_a_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyttsx3", None)
    result = voice.PyTtsx3TtsAdapter(voice.VoiceConfig()).speak("hello")
    assert result.status is ERROR
    assert "not installed" in result.error


def test_an_unknown_speech_engine_is_refused(spoken):
    result = voice.PyTtsx3TtsAdapter(voice.VoiceConfig(tts_engine="edge_tts")).speak("hello")
    assert result.status is ERROR
    assert spoken == []


def test_usage_reports_no_invented_numbers(spoken):
    usage = voice.VoiceSystem(voice.VoiceConfig(), core=_core()).get_resource_usage()
    assert usage["stt_engine"] == "none"
    assert not {"tts_memory_mb", "tts_cpu_percent"} & set(usage)


class FakeListener(voice.SpeechListener):
    """Hears ``text``. With ``hold``, it waits like someone still talking."""

    name = "fake"

    def __init__(self, text="question", hold=False):
        self.text, self.timeouts = text, []
        self.started, self.release = threading.Event(), threading.Event()
        if not hold:
            self.release.set()

    def listen(self, timeout, phrase_time_limit, cancelled):
        self.timeouts.append(timeout)
        self.started.set()
        assert self.release.wait(5)
        return voice.VoiceResult(status=OK, text=self.text)


def _system(listener=None, core=None, enabled=True):
    system = voice.VoiceSystem(
        voice.VoiceConfig(enabled=enabled), core=core or _core(), listener=listener
    )
    if enabled:
        assert system.enable().status is OK
    return system


def _in_background(action):
    results = []
    thread = threading.Thread(target=lambda: results.append(action()), daemon=True)
    thread.start()
    return thread, results


def test_off_in_the_settings_means_off(spoken):
    listener = FakeListener()
    system = _system(listener, enabled=False)
    for action in (system.enable, lambda: system.speak("hello"), system.push_to_talk):
        assert action().status is ERROR
    system.stop()
    assert not system.is_enabled()
    assert spoken == []
    assert listener.timeouts == []
    refused = [(entry.action, entry.success) for entry in system.get_last_audit()]
    assert refused == [("enable", False), ("speak", False), ("listen", False), ("stop", True)]


def test_speaking_works_without_listening(spoken):
    system = _system()
    assert system.enable().status is OK
    assert system.speak("hello").status is OK
    assert spoken == ["hello"]
    assert system.push_to_talk().metadata["failure_type"] == "not_available"
    assert system.get_last_audit()[-1].success is False


def test_enabling_does_not_listen(spoken):
    listener = FakeListener()
    _system(listener)
    assert listener.timeouts == []


def test_a_question_is_answered_aloud(spoken):
    listener = FakeListener()
    result = _system(listener).push_to_talk(timeout=0)
    assert (result.status, result.text) == (OK, "question")
    assert listener.timeouts == [0]
    assert spoken == ["answer"]


def test_a_speech_failure_is_reported_and_keeps_the_answer(spoken):
    system = _system(FakeListener())
    system._tts_adapter.speak = lambda text: voice.VoiceResult(status=ERROR, error="broken")
    result = system.push_to_talk()
    assert (result.status, result.error) == (ERROR, "broken")
    assert result.metadata["response_text"] == "answer"


@pytest.mark.parametrize("enable_again", [False, True])
def test_disable_while_listening_discards_what_was_heard(spoken, enable_again):
    asked = []
    listener = FakeListener(hold=True)
    system = _system(listener, _core(process_message=asked.append))
    thread, results = _in_background(system.push_to_talk)
    assert listener.started.wait(5)

    system.disable()
    if enable_again:
        system.enable()
        assert system.push_to_talk().metadata["failure_type"] == "busy"
    listener.release.set()
    thread.join(5)

    assert results[0].metadata["failure_type"] == "cancelled"
    assert results[0].text is None
    assert asked == []
    assert spoken == []
    assert system.is_enabled() is enable_again


def test_disable_while_core_is_answering_cancels_it(spoken):
    started, cancelled = threading.Event(), threading.Event()

    def process(text):
        started.set()
        assert cancelled.wait(5)
        return SimpleNamespace(text="late answer", model="m", provider="p")

    system = _system(FakeListener(), _core(process_message=process, cancel=cancelled.set))
    thread, results = _in_background(system.push_to_talk)
    assert started.wait(5)
    system.disable()
    thread.join(5)
    assert results[0].metadata["failure_type"] == "cancelled"
    assert spoken == []
    assert not system.is_enabled()


def test_disable_leaves_a_typed_request_alone(spoken):
    cancelled = []
    _system(core=_core(cancel=lambda: cancelled.append(True))).disable()
    assert cancelled == []


def test_a_failing_listener_leaves_voice_usable(spoken):
    listener = FakeListener()
    system = _system(listener)
    listener.listen = lambda *args: 1 / 0
    assert system.push_to_talk().metadata["failure_type"] == "unexpected"
    del listener.listen
    assert system.push_to_talk().status is OK


def test_a_second_speech_is_refused_while_one_is_running(spoken):
    system = _system()
    started, release = threading.Event(), threading.Event()

    def slow(text):
        started.set()
        assert release.wait(5)
        return voice.VoiceResult(status=OK)

    system._tts_adapter.speak = slow
    thread, results = _in_background(lambda: system.speak("one"))
    assert started.wait(5)
    assert system.get_resource_usage()["status"] == "speaking"
    assert system.speak("two").metadata["failure_type"] == "busy"
    release.set()
    thread.join(5)
    assert results[0].status is OK
    assert system.get_resource_usage()["status"] == "enabled"
