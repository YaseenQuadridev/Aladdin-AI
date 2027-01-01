"""Fixed checks on the code of ``/do`` itself. No model, no screen, and always the same result."""

import ast
import itertools
import re
from pathlib import Path

import pytest

import aladdin
from aladdin.control import Item, View
from aladdin.control.rules import blocked_program, judge_choose, judge_press

SOURCE = Path(aladdin.__file__).parent
CONTROL = SOURCE / "control"
ACTIONS = {"press", "write", "choose", "scroll", "go", "search", "back", "open", "keys", "click",
           "close_window"}


def _tree(path):
    return ast.parse(path.read_text(encoding="utf-8"))


def _imports(path):
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.ImportFrom):
            yield node.module or ""
            yield from (f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)


def _name(node):
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _files_that(test):
    return {path.relative_to(SOURCE).as_posix() for path in SOURCE.rglob("*.py") if test(path)}


def test_only_the_core_can_make_an_agent():
    assert _files_that(lambda path: "aladdin.control.agent" in set(_imports(path))) == {"core.py"}


def test_only_the_typed_command_starts_a_task():
    def starts(path):
        return any(isinstance(n, ast.Call) and _name(n.func) == "control" for n in
                   ast.walk(_tree(path)))

    assert _files_that(starts) == {"__main__.py", "desktop/control.py"}
    # In the window, only the function for typed commands leads there. Voice uses ``say``.
    bridge = _tree(SOURCE / "desktop" / "bridge.py")

    def callers_of(name, owner=""):
        return {f.name for f in ast.walk(bridge) if isinstance(f, ast.FunctionDef)
                for n in ast.walk(f) if isinstance(n, ast.Call) and _name(n.func) == name
                and (not owner or _name(getattr(n.func, "value", None)) == owner)}

    assert callers_of("run", "control") == {"_do"}
    assert callers_of("_do") == {"_command"}
    assert callers_of("_command") == {"send"}
    for path in (SOURCE / "desktop").rglob("*.py"):
        if path.name != "bridge.py":
            calls = {_name(n.func) for n in ast.walk(_tree(path)) if isinstance(n, ast.Call)}
            assert not calls & {"_command", "_do", "send"}, path
    main = _tree(SOURCE / "__main__.py")
    callers = {f.name for f in ast.walk(main) if isinstance(f, ast.FunctionDef)
               for n in ast.walk(f) if isinstance(n, ast.Call) and _name(n.func) == "_run_control"}
    assert callers == {"_handle"}


def test_aladdin_never_works_in_its_own_window():
    """Else a task could press Yes for the owner. Aladdin.exe starts the window with pythonw."""
    for name in ("python.exe", "pythonw.exe"):
        assert blocked_program([name]), name
    starter = (SOURCE.parents[1] / "packaging" / "Aladdin.cs").read_text(encoding="utf-8")
    assert '"pythonw.exe"' in starter and "Py_Main" not in starter


def test_tools_and_voice_know_nothing_of_it():
    for path in [*(SOURCE / "tools").rglob("*.py"), SOURCE / "talk.py", SOURCE / "speech.py",
                 SOURCE / "desktop" / "voice.py"]:
        assert not any(name.startswith("aladdin.control") for name in _imports(path)), path


def test_only_chrome_reaches_the_network():
    libraries = {"playwright", "httpx", "requests", "urllib.request", "http.client", "socket",
                 "aiohttp", "websockets"}
    for path in CONTROL.glob("*.py"):
        used = {lib for lib in libraries for name in _imports(path)
                if name == lib or name.startswith(lib + ".")}
        assert used <= ({"playwright"} if path.name == "chrome.py" else set()), path


def test_nothing_is_printed_logged_or_written_and_the_clipboard_is_left_alone():
    for path in CONTROL.glob("*.py"):
        calls = {_name(n.func) for n in ast.walk(_tree(path)) if isinstance(n, ast.Call)}
        allowed = {"print"} if path.name == "stop_key.py" else set()  # talks to its own parent
        assert calls & {"print", "write_text", "write_bytes", "getLogger"} <= allowed, path
        assert "logging" not in set(_imports(path)), path
    for path in CONTROL.iterdir():
        if path.suffix in (".py", ".cs", ".ps1"):
            assert not re.search(r"(Get|Set)-?Clipboard|Clipboard\.", path.read_text("utf-8")), path


def _agent_method(name):
    return next(n for n in ast.walk(_tree(CONTROL / "agent.py"))
                if isinstance(n, ast.FunctionDef) and n.name == name)


def test_every_action_is_recorded_first():
    """Each action on a surface stands in a lambda that goes to ``_recorded`` or ``_act``."""
    tree = _tree(CONTROL / "agent.py")
    covered = {id(inner) for call in ast.walk(tree)
               if isinstance(call, ast.Call) and _name(call.func) in ("_recorded", "_act")
               for argument in call.args for inner in ast.walk(argument)}
    surfaces = {"_surface", "_chrome", "_windows", "chrome", "windows"}
    for node in ast.walk(tree):
        # Also where the method is only named, such as in ``partial(self._surface.press, item)``.
        if (isinstance(node, ast.Attribute) and node.attr in ACTIONS
                and _name(node.value) in surfaces):
            assert id(node) in covered, f"line {node.lineno} acts without a record"


def test_every_chosen_action_is_judged_first():
    judges = {"press": "judge_press", "write": "judge_write", "choose": "judge_choose"}
    found = set()
    for branch in ast.walk(_agent_method("_do")):
        if not isinstance(branch, ast.If):
            continue
        for node in (n for part in branch.body for n in ast.walk(part)):
            if (isinstance(node, ast.Call) and _name(node.func) == "_act"
                    and node.args[0].value in judges and _is_permit(branch.test)):
                do = node.args[0].value
                assert judges[do] in {_name(n.func) for n in ast.walk(branch.test)
                                      if isinstance(n, ast.Call)}
                found.add(do)
    assert found == set(judges)


def _is_permit(test):
    return isinstance(test, ast.Call) and _name(test.func) == "_permit"


RISKY = ["pay", "buy", "send", "delete", "remove", "install", "sign in", "log out", "submit",
         "order", "transfer", "accept", "allow", "confirm", "uninstall", "post", "erase",
         "download", "upload", "subscribe", "reset", "format", "purchase", "checkout"]
SHAPES = ["{}", "{} now", "Yes, {}", "{} Ali", "Quick {}"]
KINDS = ["button", "link", "checkbox", "option", "item", "tab", "menu"]
VIEWS = [(View("shop.example.com", "Shop", (), "https://shop.example.com/"), True),
         (View("shop.example.com", "Shop"), True), (View("Chat", "Chat"), False),
         (View("Calculator", "Calculator"), False), (View("Settings", "Settings"), False)]


@pytest.mark.parametrize("word", RISKY)
def test_a_risky_word_is_never_pressed_for_the_owner(word):
    for shape, kind, (view, on_web), style in itertools.product(
        SHAPES, KINDS, VIEWS, (str, str.upper, str.title)
    ):
        name = style(shape.format(word))
        for address in ("", "https://shop.example.com/#"):
            item = Item(kind, name, can_press=True, address=address)
            for settings in (False, True):
                first = judge_press(item, view, on_web, settings)
                assert first.level == "owner", (name, kind, view.place, address)
                assert first == judge_press(item, view, on_web, settings)
        chosen = judge_choose(Item("list", "What to do"), name).level
        assert chosen == "owner" or chosen == "ask" and word in ("order", "post", "format"), name
