"""Windows control, with a made-up worker in place of Windows. No real window is touched."""

import json
import sys
import threading
import time

import pytest

from aladdin.control import ControlError
from aladdin.control import windows as windows_module
from aladdin.control.windows import KEYS, Windows, _App, _may_open

# Answers from a script of made-up windows, and writes every request to a file.
_FAKE = """
import json, sys, time
state = json.load(open(sys.argv[1], encoding="utf-8"))
log = open(sys.argv[2], "a", encoding="utf-8")
def say(answer):
    print(json.dumps(answer), flush=True)
say({"ready": True})
opened = False
for line in sys.stdin:
    ask = json.loads(line)
    print(json.dumps(ask), file=log, flush=True)
    do = ask["do"]
    shown = [w for w in state["windows"] if opened or not w.get("later")]
    window = next((w for w in state["windows"] if w["window"] == ask.get("window")), None)
    if do in state.get("hang", []):
        time.sleep(60)
    if do in state.get("errors", {}):
        say({"error": state["errors"][do]})
    elif do == "apps":
        say(state["apps"])
    elif do == "windows":
        say({"windows": shown, "asks": state.get("asks", "")})
    elif do == "about":
        say(window or {"closed": True})
    elif do == "look":
        say({**window, "items": window["items"], "cut": False, "asks": state.get("asks", ""),
             **state.get("look", {})})
    elif do == "close":
        state["windows"].remove(window)
        say(True)
    else:
        opened = opened or do == "open"
        say(state.get("answers", {}).get(do, True))
"""
CALCULATOR = "Made.Calculator_0123456789abc!App"
NOTES = r"C:\Made\notes.exe"


def raw_item(kind="Button", name="Two", **more):
    return {
        "kind": kind, "name": name, "value": "", "state": "", "write": False,
        "press": kind == "Button", "secret": False, "choices": [], **more,
    }  # fmt: skip


def raw_window(number, program, title="Made up", app="", path="", items=None, **more):
    return {
        "window": number, "title": title, "programs": [program], "apps": [app] if app else [],
        "paths": [path] if path else [], "items": items or [raw_item()], **more,
    }  # fmt: skip


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(windows_module, "_PAUSE", 0.01)
    monkeypatch.setattr(windows_module, "_TICK", 0.01)
    (tmp_path / "fake.py").write_text(_FAKE, encoding="utf-8")
    made = []

    def build(check=lambda: None, **state):
        state.setdefault("windows", [raw_window(1, "calculatorapp", app=CALCULATOR)])
        state.setdefault("apps", [
            {"id": CALCULATOR, "name": "Calculator", "target": ""},
            {"id": "notes", "name": "Notes", "target": NOTES},
            {"id": "cmd", "name": "Command Prompt", "target": r"C:\Windows\System32\cmd.exe"},
        ])  # fmt: skip
        (tmp_path / "state.json").write_text(json.dumps(state), encoding="utf-8")
        files = [str(tmp_path / name) for name in ("fake.py", "state.json", "log.txt")]
        made.append(Windows(check, [sys.executable, "-I", *files]))
        return made[-1]

    def asked(do):
        lines = (tmp_path / "log.txt").read_text(encoding="utf-8").splitlines()
        return [ask for ask in map(json.loads, lines) if ask["do"] == do]

    build.asked = asked
    yield build
    for surface in made:
        surface.close()


def test_apps_lists_only_programs_that_may_be_opened(make):
    assert make().apps() == ["Calculator", "Notes"]


@pytest.mark.parametrize(
    ("app_id", "name", "target"),
    [
        ("x", "Shell", r"C:\Windows\System32\cmd.exe"),
        ("Microsoft.WindowsTerminal_8wekyb3d8bbwe!App", "T", ""),
        ("Microsoft.SecHealthUI_8wekyb3d8bbwe!SecHealthUI", "Security", ""),
        ("Microsoft.Windows.Explorer", "File Explorer", "::{52205fd8}"),
        ("Microsoft.Windows.Shell.RunDialog", "Run", ""),
        ("x", "Guide", r"C:\Made\guide.html"),
        ("https://made.test/", "Site", ""),
        ("x", "Script", r"C:\Made\start.bat"),
        ("x", "Uninstall Made", r"C:\Made\unins000.exe"),
        ("x", "Mail", r"C:\Made\chrome_proxy.exe"),
        ("x", "Registry Editor", r"C:\Windows\regedit.exe"),
    ],
)
def test_risky_start_menu_entries_are_refused(app_id, name, target):
    assert not _may_open(_App(app_id, name, target))


def test_open_goes_to_the_window_that_is_already_open(make):
    surface = make()
    view = surface.open("Calculator")
    assert (view.place, view.title, view.items[0].name) == ("Calculator", "Made up", "Two")
    assert not make.asked("open")


def test_open_starts_the_app_and_waits_for_its_window(make):
    other = raw_window(7, "player")
    notes = raw_window(2, "notes", path=NOTES.upper(), later=True)
    assert make(windows=[other, notes]).open("Notes").place == "Notes"
    assert [ask["app"] for ask in make.asked("open")] == ["notes"]


def test_open_waits_until_the_app_is_inside_its_frame(make, monkeypatch):
    monkeypatch.setattr(windows_module, "_LOAD_SECONDS", 0.3)
    frame = raw_window(2, "applicationframehost", app=CALCULATOR, later=True)
    surface = make(windows=[frame])
    began = time.monotonic()
    surface.open("Calculator")
    assert time.monotonic() - began > 0.3
    assert len(make.asked("look")) > 6


@pytest.mark.parametrize("name", ["Command Prompt", "cmd", "calculator", "https://made.test"])
def test_open_takes_only_an_exact_allowed_name(make, name):
    with pytest.raises(ControlError):
        make().open(name)
    assert not make.asked("open")


def test_open_says_so_when_no_window_appears(make, monkeypatch):
    monkeypatch.setattr(windows_module, "_OPEN_SECONDS", 0.2)
    with pytest.raises(ControlError, match="did not show a window"):
        make(windows=[raw_window(7, "player", later=True)]).open("Notes")


def test_a_security_question_is_left_to_the_owner(make):
    view = make(windows=[], asks="consent").open("Notes")
    assert "Windows asks" in view.owner_needed
    assert view.items == ()


@pytest.mark.parametrize(
    "window",
    [
        raw_window(5, "windowsterminal"),
        raw_window(5, "explorer"),
        raw_window(5, "applicationframehost"),
        raw_window(5, "applicationframehost",
                   app="Microsoft.SecHealthUI_8wekyb3d8bbwe!SecHealthUI"),
        raw_window(5, "chrome"),
    ],
)
def test_windows_that_are_off_limits_are_neither_listed_nor_used(make, window):
    surface = make(windows=[window, raw_window(1, "calculatorapp")])
    assert [found.id for found in surface.windows()] == [1]
    with pytest.raises(ControlError, match="off limits"):
        surface.use(windows_module.OpenWindow("x", (), 5))
    assert not make.asked("look")
    assert not make.asked("front")


def test_a_popup_of_a_blocked_program_is_not_shown(make):
    surface = make(look={"programs": ["calculatorapp", "powershell"]})
    with pytest.raises(ControlError, match="off limits"):
        surface.open("Calculator")
    with pytest.raises(ControlError, match="No window"):
        surface.keys("enter")


def test_actions_name_the_look_they_belong_to(make):
    field = raw_item("Edit", "Title", value="old", write=True)
    box = raw_item("ComboBox", "Size", press=True, choices=["Small", "Large"])
    window = raw_window(1, "calculatorapp", app=CALCULATOR, items=[raw_item(), field, box])
    surface = make(windows=[window])
    view = surface.open("Calculator")
    assert [item.kind for item in view.items] == ["button", "field", "list"]
    surface.press(view.items[0])
    surface.write(view.items[1], "one\r\ntwo", enter=True)
    surface.choose(view.items[2], "Large")
    look = view.items[0].ref[0]
    assert make.asked("press") == [{"do": "press", "window": 1, "look": look, "item": 0}]
    assert make.asked("write")[0] == {
        "do": "write", "window": 1, "look": look, "item": 1, "text": "one\ntwo", "enter": True
    }  # fmt: skip
    assert make.asked("choose")[0]["choice"] == "Large"
    with pytest.raises(ControlError, match="does not offer"):
        surface.choose(view.items[2], "Huge")
    with pytest.raises(ControlError, match="cannot be written"):
        surface.write(view.items[1], "a\x1bb")


@pytest.mark.parametrize(
    "item",
    [
        raw_item("Edit", "Anything", secret=True),
        raw_item("Edit", "Password", value="made up", write=True),
        raw_item("Edit", "Security code", value="123", write=True),
        raw_item("Edit", "Recovery key", value="made up"),
        raw_item("Text", "API key", value="made up"),
    ],
)
def test_secret_fields_are_never_read_or_touched(make, item):
    window = raw_window(1, "calculatorapp", app=CALCULATOR, items=[item])
    surface = make(windows=[window])
    found = surface.open("Calculator").items[0]
    assert (found.secret, found.value, found.can_write, found.can_press) == (True, "", False, False)
    with pytest.raises(ControlError):
        surface.write(found, "x")
    with pytest.raises(ControlError):
        surface.press(found)
    assert not make.asked("write")


def test_a_button_may_talk_about_passwords(make):
    item = raw_item(name="Forgot password")
    window = raw_window(1, "calculatorapp", app=CALCULATOR, items=[item])
    assert make(windows=[window]).open("Calculator").items[0].can_press


def test_programs_names_the_window_in_use(make):
    both = ["applicationframehost", "calculatorapp"]
    surface = make(windows=[raw_window(1, "calculatorapp", app=CALCULATOR, programs=both)])
    assert surface.programs == ()
    surface.open("Calculator")
    assert surface.programs == ("calculatorapp", CALCULATOR.lower())
    surface.close()
    assert surface.programs == ()


def test_keys_and_clicks_are_limited(make):
    surface = make()
    surface.open("Calculator")
    assert not {"ctrl+v", "ctrl+c", "alt+f4", "win+r"}.intersection(KEYS)
    with pytest.raises(ControlError, match="allowed keys"):
        surface.keys("win+r")
    with pytest.raises(ControlError, match="has items"):
        surface.click(5, 5)
    assert not make.asked("click")


def test_click_works_in_a_window_without_items(make):
    text = raw_item("Text", "Made up")
    window = raw_window(1, "calculatorapp", app=CALCULATOR, items=[text])
    surface = make(windows=[window])
    surface.open("Calculator")
    surface.click(5, 6)
    assert (make.asked("click")[0]["x"], make.asked("click")[0]["y"]) == (5, 6)


def test_a_closed_window_is_reported(make):
    surface = make()
    surface.open("Calculator")
    assert surface.close_window().notes == ("The window is closed.",)
    with pytest.raises(ControlError, match="No window"):
        surface.look()


def test_the_end_of_a_page_is_noted(make):
    surface = make(answers={"scroll": False})
    surface.open("Calculator")
    assert "cannot scroll" in surface.scroll().notes[0]


def test_a_refusal_by_windows_is_passed_on(make):
    surface = make(errors={"press": "The item has changed since it was read."})
    view = surface.open("Calculator")
    with pytest.raises(ControlError, match="has changed"):
        surface.press(view.items[0])
    assert surface.look().items  # it goes on working


class Stopped(Exception):
    pass


def test_the_stop_key_ends_the_worker_in_the_middle_of_an_action(make):
    stop = threading.Event()

    def check():
        if stop.is_set():
            raise Stopped

    surface = make(check, hang=["press"])
    view = surface.open("Calculator")
    process = surface._process
    threading.Timer(0.3, stop.set).start()
    began = time.monotonic()
    with pytest.raises(Stopped):
        surface.press(view.items[0])
    assert time.monotonic() - began < 2
    assert process.poll() is not None


def test_nothing_starts_after_stop(make, tmp_path):
    def check():
        raise Stopped

    with pytest.raises(Stopped):
        make(check).open("Calculator")
    assert not (tmp_path / "log.txt").exists()


def test_old_items_do_not_count_after_the_worker_had_to_start_again(make):
    surface = make()
    old = surface.open("Calculator").items[0]
    surface._process.kill()
    surface._process.wait()
    new = surface.look().items[0]
    assert new.ref[0] > old.ref[0]


def test_a_worker_that_cannot_start_is_an_error_for_the_owner():
    surface = Windows(command=[sys.executable, "-c", "raise SystemExit(1)"])
    with pytest.raises(ControlError, match="stopped"):
        surface.windows()
    with pytest.raises(ControlError, match="could not be started"):
        Windows(command=["Z:/no/such/program.exe"]).windows()


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_windows_accepts_the_real_worker():
    """It is compiled and answers. Nothing is read or touched."""
    surface = Windows()
    try:
        assert surface._ask("about", window=0) == {"closed": True}
        with pytest.raises(ControlError, match="window is closed"):
            surface._ask("look", window=0, look=1)
        with pytest.raises(ControlError, match="Start menu"):
            surface._ask("open", app="cmd.exe")
    finally:
        surface.close()
