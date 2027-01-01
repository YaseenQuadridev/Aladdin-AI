"""/voice: the microphone opens only for the owner, and spoken words can only be chat."""

import ctypes
import io
import struct
import sys
import wave
from types import SimpleNamespace

import pytest

from aladdin import __main__, sound, speech, speech_worker, talk
from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.models import ModelResponse
from aladdin.providers import MockProvider
from aladdin.runtime import AuditWriter
from aladdin.speech import Speech, SpeechError, words_to_say
from aladdin.talk import Talk, TalkError

LOUD = b"\x00\x40" * sound.RATE  # one second
BLOCK = int(sound.RATE * sound.BLOCK)
WORKER = """
import sys, time
sys.path.insert(0, {folder!r})
from aladdin.speech_worker import HEAD, serve
out = sys.stdout.buffer
def write(data): out.write(data); out.flush()
def listen(data):
    if data == b"slow": time.sleep(30)
    if data == b"end": sys.exit()
    if data == b"bad": raise ValueError("synthetic private words")
    return b"heard \\x1b[2J" + str(len(data)).encode()
write(HEAD.pack(b"o", 0))
serve(sys.stdin.buffer.read, write, {{b"L": listen, b"S": lambda data: b"sound of " + data}})
"""


@pytest.fixture
def program():
    folder = str(sound.__file__).rsplit("aladdin", 1)[0]
    started = Speech([sys.executable, "-c", WORKER.format(folder=folder)])
    yield started
    started.close()


class _FakeSpeech:
    is_running = True

    def __init__(self, words="synthetic spoken words"):
        self.words, self.said, self.closed = words, [], False

    def to_text(self, recording):
        if isinstance(self.words, Exception):
            raise self.words
        return self.words

    def to_sound(self, text):
        self.said.append(text)
        return sound.to_wav(LOUD, sound.RATE)

    def close(self):
        self.closed = True


class _Window(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def chat(tmp_path, monkeypatch, capsys):
    def run(*lines, words="synthetic spoken words", window=True, recording=LOUD, reason=""):
        fake, opened = _FakeSpeech(words), []
        provider = MockProvider({"name": "mock"})
        provider.set_default_response(ModelResponse(text="Synthetic answer."))
        provider.set_default_response = lambda response: None
        core = AladdinCore(
            config=Config(), provider=provider, audit=AuditWriter(tmp_path / "audit.jsonl")
        )
        core.initialize()

        def record(stop, add):
            opened.append(True)
            if isinstance(recording, Exception):
                raise recording
            add(recording)
            return reason

        monkeypatch.setattr(talk, "Speech", lambda: fake)
        monkeypatch.setattr(talk, "_forget_keys", lambda: None)
        monkeypatch.setattr(talk, "_key_waits", lambda: False)
        monkeypatch.setattr(talk, "QUIET_SECONDS", 0)
        monkeypatch.setattr(talk, "_enter_pressed", lambda: False)
        monkeypatch.setattr(sound, "record", record)
        monkeypatch.setattr(sound, "play", lambda wav, stop: True)
        monkeypatch.setattr(__main__, "create_core", lambda **options: core)
        text = "".join(f"{line}\n" for line in lines)
        monkeypatch.setattr("sys.stdin", (_Window if window else io.StringIO)(text))
        monkeypatch.setattr(sys.stdout, "isatty", lambda: window, raising=False)
        assert __main__.run_cli() == 0
        return SimpleNamespace(
            out=capsys.readouterr().out, speech=fake, opened=opened, provider=provider,
            log=log.read_text() if (log := tmp_path / "audit.jsonl").exists() else "",
        )

    return run


def test_spoken_words_are_shown_sent_as_chat_and_answered_aloud(chat):
    done = chat("/voice", "", "/exit")
    assert "You said: synthetic spoken words" in done.out
    assert done.provider.get_last_prompt().messages[-1].content == "synthetic spoken words"
    assert done.speech.said == ["Synthetic answer."]
    assert done.speech.closed


@pytest.mark.parametrize("words", ["/exit", "/turnoff", "/web synthetic", "/voice", "/search"])
def test_spoken_words_are_never_a_command(chat, words):
    done = chat("/voice", "", "/exit", words=words)
    assert done.provider.get_call_count() == 1
    assert done.provider.get_last_prompt().messages[-1].content == words


def test_the_microphone_stays_closed_until_voice_is_on_and_enter_is_pressed(chat):
    assert chat("", "", "hello", "/exit").opened == []
    assert chat("/voice", "hello", "/voice", "", "/exit").opened == []


def test_voice_needs_a_window(chat):
    done = chat("/voice", "", "/exit", window=False)
    assert "only in Aladdin's own window" in done.out and done.opened == []


def test_the_log_says_that_voice_was_on_but_not_what_was_said(chat):
    done = chat("/voice", "", "/exit")
    assert "voice_on" in done.log
    assert "spoken" not in done.log and "Synthetic answer" not in done.log


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"recording": bytes(64000)}, "only silence"),
        ({"recording": b"\x00\x40" * 100}, "I heard no words"),
        ({"recording": sound.SoundError("Synthetic microphone error")}, "microphone error"),
        ({"words": ""}, "I heard no words"),
        ({"words": SpeechError("The speech program stopped.")}, "Voice is off now"),
    ],
)
def test_problems_are_explained_and_the_chat_goes_on(chat, options, message):
    done = chat("/voice", "", "typed", "/exit", **options)
    assert message in done.out
    assert done.provider.get_call_count() == 1
    assert done.provider.get_last_prompt().messages[-1].content == "typed"


@pytest.mark.parametrize(("answer", "sent"), [("y", 1), ("", 0), ("n", 0), ("/exit", 0)])
def test_a_talk_that_ended_by_itself_is_explained_and_sent_only_after_a_yes(chat, answer, sent):
    done = chat("/voice", "", answer, "/exit", reason="10 minutes are over.")
    assert "10 minutes are over. I stopped listening." in done.out
    assert "You said: synthetic spoken words" in done.out
    assert done.provider.get_call_count() == sent


class _Keys:
    """A window where keys wait until they are read or thrown away."""

    def __init__(self, monkeypatch, *answers):
        self.waiting, self.answers, self.asked = [], list(answers), []
        monkeypatch.setattr(sys, "stdin", _Window())
        monkeypatch.setattr(talk, "QUIET_SECONDS", 0.03)
        monkeypatch.setattr(talk, "_forget_keys", self.waiting.clear)
        monkeypatch.setattr(talk, "_key_waits", lambda: bool(self.waiting))
        monkeypatch.setattr(talk, "_enter_pressed", lambda: bool(self.waiting and self.waiting.pop()))
        monkeypatch.setattr("builtins.input", self.input)

    def input(self, question):
        self.asked.append(question)
        if self.waiting:
            return self.waiting.pop(0).strip()
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


@pytest.fixture
def pressing(tmp_path, monkeypatch):
    """Run the chat while Enter is pressed during one of its steps."""

    def run(*answers, during, reason="", words="synthetic spoken words"):
        keys, opened = _Keys(monkeypatch, *answers), []
        provider = MockProvider({"name": "mock"})
        provider.set_default_response(ModelResponse(text="Synthetic answer."))
        core = AladdinCore(
            config=Config(), provider=provider, audit=AuditWriter(tmp_path / "audit.jsonl")
        )
        core.initialize()

        def press(step):
            if step == during:
                keys.waiting += ["\r", "\r"]

        def turn_on():
            press("turning on")
            return _FakeSpeech(words)

        def record(stop, add):
            opened.append(True)
            add(LOUD)
            press("listening")
            return reason

        monkeypatch.setattr(talk, "Speech", turn_on)
        monkeypatch.setattr(sound, "record", record)
        monkeypatch.setattr(sound, "play", lambda wav, stop: press("reading") or True)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
        __main__._chat(core)
        return SimpleNamespace(opened=len(opened), sent=provider.get_call_count(), keys=keys)

    return run


def test_enter_while_voice_turns_on_does_not_open_the_microphone(pressing):
    assert pressing("/voice", "/exit", during="turning on").opened == 0


@pytest.mark.parametrize("words", ["", "synthetic spoken words"])
@pytest.mark.parametrize("during", ["listening", "reading"])
def test_an_extra_enter_does_not_open_the_microphone_again(pressing, during, words):
    assert pressing("/voice", "", "/exit", during=during, words=words).opened == 1


def test_an_enter_at_the_time_limit_does_not_lose_the_talk(pressing):
    done = pressing("/voice", "", "y", "/exit", during="listening", reason="Over.")
    assert done.sent == 1
    done = pressing("/voice", "", "", "", "y", "/exit", during="nothing", reason="Over.")
    assert done.sent == 1 and done.keys.asked.count("Please type y or n: ") == 2


def test_earlier_keys_are_not_an_answer(monkeypatch):
    keys = _Keys(monkeypatch, "n")
    keys.waiting.append("y")
    assert __main__._yes("Synthetic?") is False
    assert keys.waiting == []


def test_keys_that_still_arrive_are_thrown_away_too(monkeypatch):
    keys = _Keys(monkeypatch)
    late = iter([False, True, False, True])

    def waits():
        if next(late, False):
            keys.waiting.append("y")
        return bool(keys.waiting)

    monkeypatch.setattr(talk, "_key_waits", waits)
    monkeypatch.setattr(talk, "QUIET_SECONDS", 0.2)
    talk.forget_earlier_keys()
    assert keys.waiting == [] and next(late, None) is None


def test_an_earlier_enter_ends_neither_the_recording_nor_the_reading(monkeypatch):
    keys, speaker, ended = _Keys(monkeypatch), Talk(), []
    monkeypatch.setattr(talk, "Speech", _FakeSpeech)
    monkeypatch.setattr(sound, "record", lambda stop, add: ended.append(stop()) or add(LOUD) or "")
    monkeypatch.setattr(sound, "play", lambda wav, stop: ended.append(stop()) or True)
    speaker.turn_on()
    keys.waiting.append("\r")
    speaker.listen(lambda: None)
    keys.waiting.append("\r")
    speaker.say("Synthetic answer.")
    assert ended == [False, False]


def _hear(monkeypatch, blocks, to_text):
    def record(stop, add):
        for block in blocks:
            add(block)
        return ""

    monkeypatch.setattr(sound, "record", record)
    return speech.hear(SimpleNamespace(to_text=to_text), lambda: False)


def _samples(wav):
    with wave.open(io.BytesIO(wav)) as file:
        return file.readframes(file.getnframes())


def test_a_long_talk_is_cut_only_in_pauses_and_loses_nothing(monkeypatch):
    # Ten minutes. Every block has its own number, and there is a pause every 7 seconds.
    talk_blocks = [
        struct.pack("<h", 10 if number % 70 in (0, 1, 2) else 5000 + number) * BLOCK
        for number in range(6000)
    ]
    pieces = []

    def to_text(wav):
        pieces.append(_samples(wav))
        return f"part{len(pieces)}"

    heard = _hear(monkeypatch, talk_blocks, to_text)
    assert b"".join(pieces) == b"".join(talk_blocks)
    assert heard.words.split() == [f"part{n}" for n in range(1, len(pieces) + 1)]
    assert heard.seconds == 600 and heard.loudest == 5000 + 5999
    lengths = [len(piece) / 2 / sound.RATE for piece in pieces]
    assert max(lengths) <= 24 and min(lengths) >= 0.9
    for piece in pieces[1:]:  # each one starts inside a pause
        assert struct.unpack("<h", piece[:2]) == (10,)


def test_a_talk_without_any_pause_is_still_written_down(monkeypatch):
    lengths = []
    _hear(monkeypatch, [b"\x00\x40" * BLOCK] * 1000, lambda wav: lengths.append(len(wav)) or "x")
    assert sum(lengths) - 44 * len(lengths) == 1000 * BLOCK * 2


@pytest.mark.parametrize(("blocks", "asked"), [(0, 0), (1, 0), (3, 0), (4, 1)])
def test_a_very_short_sound_is_not_turned_into_words(monkeypatch, blocks, asked):
    calls = []
    heard = _hear(monkeypatch, [b"\x00\x40" * BLOCK] * blocks, lambda wav: calls.append(1) or "Yeah.")
    assert len(calls) == asked and bool(heard.words) == bool(asked)


def test_a_long_talk_ends_at_once_when_the_speech_program_stops(monkeypatch):
    winmm = _Winmm()
    monkeypatch.setattr(sound, "_winmm", lambda: winmm)

    def to_text(wav):
        raise SpeechError("The speech program stopped.")

    asked = []
    with pytest.raises(SpeechError):
        speech.hear(SimpleNamespace(to_text=to_text), lambda: asked.append(1) or len(asked) > 5000)
    assert len(asked) < 5000
    assert winmm.calls[-1] == "waveInClose"


def test_the_speech_program_answers_in_order_and_survives_an_error(program):
    assert program.to_text(b"abc") == "heard [2J3"
    with pytest.raises(SpeechError) as error:
        program.to_text(b"bad")
    assert "private" not in str(error.value)
    assert program.to_sound("hé") == "sound of hé".encode()


def test_a_speech_program_that_ends_or_hangs_is_noticed(program, monkeypatch):
    monkeypatch.setattr(speech, "_WORK_SECONDS", 0.5)
    with pytest.raises(SpeechError):
        program.to_text(b"slow")
    assert program._process.wait(5) is not None
    with pytest.raises(SpeechError):
        program.to_text(b"abc")


def test_missing_installation_is_explained(monkeypatch, tmp_path):
    monkeypatch.setattr(speech, "FOLDER", tmp_path / "nothing")
    with pytest.raises(TalkError, match="not installed"):
        Talk().turn_on()


def test_the_speech_program_uses_no_network_and_no_files():
    import ast

    source = open(speech_worker.__file__, encoding="utf-8").read()
    names = {
        alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert names == {"io", "os", "struct", "sys", "wave", "numpy", "sherpa_onnx"}
    assert "open(" not in source.replace("wave.open(io.BytesIO(", "").replace(
        "wave.open(memory", "").replace("os.fdopen(", "")


@pytest.mark.parametrize(
    ("answer", "pieces"),
    [
        ("## Plan\n- **First**, rest. Then *go*!", ["Plan", "First, rest.", "Then go!"]),
        ("See [docs](https://example.org/a) or www.example.org.", ["See docs or a link"]),
        ("Run:\n```\nx = 1\n```\nDone.", ["Run:", "The code is on the screen.", "Done."]),
        ("2 * 3 is 6. Use snake_case.", ["2 * 3 is 6.", "Use snake_case."]),
        ("...\n\n---", []),
        ("", []),
    ],
)
def test_answers_are_read_without_signs(answer, pieces):
    assert words_to_say(answer) == pieces


def test_long_sentences_are_cut_at_words_and_lose_nothing():
    text = "word " * 200 + "x" * 600
    pieces = words_to_say(text)
    assert max(map(len, pieces)) <= 250
    assert "".join(pieces).replace(" ", "") == text.replace(" ", "")


def test_stopping_ends_the_reading(monkeypatch):
    played = []
    monkeypatch.setattr(sound, "play", lambda wav, stop: played.append(wav) or False)
    assert speech.say(_FakeSpeech(), "One. Two. Three. Four.") is False
    assert len(played) == 1


class _Winmm:
    """A microphone that fills every buffer at once with the same loud sample."""

    def __init__(self, refuse=False, refuse_after=None):
        self.refuse, self.refuse_after, self.calls = refuse, refuse_after, []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append(name)
            if name == "waveInAddBuffer":
                if self.refuse_after and self.calls.count(name) > self.refuse_after:
                    return 1
                header = args[1]._obj
                ctypes.memmove(header.data, b"\x00\x40" * (header.length // 2), header.length)
                header.recorded, header.flags = header.length, 1
            return int(self.refuse and name == "waveInOpen")

        return call


def test_recording_stops_on_request_and_always_closes_the_microphone(monkeypatch):
    winmm = _Winmm()
    monkeypatch.setattr(sound, "_winmm", lambda: winmm)
    asked = iter([False, False, False, True])
    blocks = []
    assert sound.record(lambda: next(asked), blocks.append) == ""
    assert len(blocks) > 3 and set(blocks) == {b"\x00\x40" * BLOCK}
    assert winmm.calls[-1] == "waveInClose"

    def interrupt():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        sound.record(interrupt, blocks.append)
    assert winmm.calls[-1] == "waveInClose"


def test_recording_ends_after_its_time_limit_and_says_so(monkeypatch):
    monkeypatch.setattr(sound, "_winmm", _Winmm)
    blocks = []
    assert sound.record(lambda: False, blocks.append, max_seconds=0.05).endswith("are over.")
    assert blocks
    assert sound.MAX_SECONDS == 600


def test_a_microphone_that_stops_midway_keeps_what_was_said(monkeypatch):
    winmm = _Winmm(refuse_after=60)
    monkeypatch.setattr(sound, "_winmm", lambda: winmm)
    blocks = []
    assert sound.record(lambda: False, blocks.append) == "The microphone stopped."
    assert len(blocks) >= 10 and winmm.calls[-1] == "waveInClose"


def test_a_blocked_microphone_is_explained(monkeypatch):
    monkeypatch.setattr(sound, "_winmm", lambda: _Winmm(refuse=True))
    with pytest.raises(sound.SoundError, match="Privacy"):
        sound.record(lambda: True, lambda block: None)
