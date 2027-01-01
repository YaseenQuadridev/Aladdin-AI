"""Bugs found behind the document lock, with made-up text and a pretend sign-in."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from personal_data_helpers import PretendAccess, RecordingAudit, SignedInGuard, new_store
from test_knowledge_search import FakeKeys, FakeScreen, World

import aladdin.knowledge.results_view as view_module
import aladdin.knowledge.search_screen as search_module
from aladdin.knowledge import KnowledgeError
from aladdin.knowledge.manager import READ, SEARCH
from aladdin.knowledge.results_view import ResultsView, ViewUnavailable, layout
from aladdin.knowledge.search_screen import SearchOutcome, SearchScreen
from aladdin.knowledge.text import PASSAGE_LENGTH, question_words, split_passages
from aladdin.memory.access import AccessDenied, Action, Operation

SECRET = "zebrafish"


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(view_module, "_CLEAR_PAUSE", 0.001)
    guard = SignedInGuard()
    with guard.request() as ticket:
        made = World(tmp_path, ticket, guard)
        yield made
        made.store.close()


class Stubborn(FakeScreen):
    """A window whose clearing fails a few times."""

    def __init__(self, failures):
        super().__init__()
        self.failures = failures

    def clear(self):
        if self.failures:
            self.failures -= 1
            raise OSError("made-up failure")
        super().clear()


def _search_on(world, screen, *keys):
    pressed = FakeKeys(*keys)
    search = SearchScreen(world.manager, world.access, screen, pressed)
    pressed.before_key = lambda: search.view.wait(5)
    return search


# --- Clearing ---


def test_clearing_is_tried_again(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    screen = Stubborn(2)
    search = _search_on(world, screen, SECRET, "\r", "q")
    assert search.run() is SearchOutcome.FINISHED
    assert screen.events[-1] == "CLEAR"


def test_a_clearing_that_never_works_is_reported_and_blocks_the_next_search(world, monkeypatch):
    world.add("a.txt", f"A made-up {SECRET} note")
    search = _search_on(world, Stubborn(99), SECRET, "\r", "q")
    monkeypatch.setattr(search_module, "_last_view", None)
    search_module._take_over(search.view)
    assert search.run() is SearchOutcome.NOT_CLEARED
    with pytest.raises(ViewUnavailable):
        search_module._take_over(ResultsView(FakeScreen(), world.access))


def test_a_paused_window_is_reported_too(world, monkeypatch):
    monkeypatch.setattr(search_module, "_CLEAR_SECONDS", 0.05)
    world.add("a.txt", f"A made-up {SECRET} note")
    screen = FakeScreen()

    def quit_late():
        time.sleep(0.2)  # the page after "b" now hangs in the paused window
        return "q"

    search = _search_on(world, screen, SECRET, "\r", lambda: screen.gate.clear() or "b", quit_late)
    presses = search._keys.before_key
    search._keys.before_key = lambda: screen.gate.is_set() and presses()
    assert search.run() is SearchOutcome.NOT_CLEARED
    screen.gate.set()
    assert search.view.wait(5)
    assert search.view.is_clear


def test_a_logout_during_a_slow_search_closes_the_view_at_once(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    screen = FakeScreen()
    search = _search_on(world, screen, SECRET, "\r", "q")
    read, cleared_during_search = world.store.read, []

    def slow(*args):
        world.guard.revoke("logout")
        search.view.wait(5)
        cleared_during_search.append(screen.events[-1])
        return read(*args)

    world.store.read = slow
    assert search.run() is SearchOutcome.ENDED
    assert cleared_during_search == ["CLEAR"]
    assert world.guard._on_revoke == []


def test_ctrl_c_while_closing_still_clears(world, monkeypatch):
    world.add("a.txt", f"A made-up {SECRET} note")
    screen = FakeScreen()
    search = _search_on(world, screen, SECRET, "\r", "q")
    wait, presses = search.view.wait, [1, 1]
    search._keys.before_key = lambda: wait(5)

    def interrupted(seconds):
        if presses:
            presses.pop()
            raise KeyboardInterrupt
        return wait(seconds)

    monkeypatch.setattr(search.view, "wait", interrupted)
    assert search.run() is SearchOutcome.FINISHED
    assert screen.events[-1] == "CLEAR"


def test_searches_leave_no_threads_behind(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    before = threading.active_count()
    for _ in range(10):
        assert _search_on(world, FakeScreen(), SECRET, "\r", "q").run() is SearchOutcome.FINISHED
    end = time.monotonic() + 5
    while threading.active_count() > before and time.monotonic() < end:
        time.sleep(0.01)
    assert threading.active_count() <= before


# --- Messages and keys ---


def test_a_broken_screen_is_not_called_cancelled(world):
    class Broken(FakeScreen):
        def draw(self, lines):
            raise OSError("gone")

    search = _search_on(world, Broken(), SECRET, "\r", "q")
    assert search.run() is SearchOutcome.FAILED


def test_an_unrecorded_result_is_called_unknown_and_not_shown(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    world.audit.fail_on = "outcome"
    screen = FakeScreen()
    assert _search_on(world, screen, "made-up", "\r", "q").run() is SearchOutcome.UNKNOWN
    assert not any(SECRET in event for event in screen.events)


def test_keys_typed_during_the_search_are_dropped(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    search = _search_on(world, FakeScreen(), SECRET, "\r", "q")
    search.run()
    assert search._keys.discards == 2  # before the question and before the results


def test_pages_follow_a_window_that_changes_size(world):
    world.add("a.txt", "\n".join(f"apple line {n}" for n in range(60)))
    screen = FakeScreen()
    sizes = [(60, 40)]
    screen.size = lambda: sizes[-1]

    def shrink():
        sizes.append((60, 10))
        return "b"

    assert _search_on(world, screen, "apple\r", shrink, "q").run() is SearchOutcome.FINISHED
    assert len(screen.events[-2].split("\n")) <= 9


def test_a_console_error_is_raised_instead_of_looping():
    if os.name != "nt":
        pytest.skip("Windows only")
    from aladdin.knowledge.windows_keys import WindowsKeys

    class Kernel:
        def __init__(self, answer):
            self.answer = answer

        def WaitForSingleObject(self, handle, wait):  # noqa: N802
            return self.answer

    keys = object.__new__(WindowsKeys)
    keys._handle = None
    keys._kernel = Kernel(0x102)
    assert keys.read(0.01) is None
    keys._kernel = Kernel(0xFFFFFFFF)
    with pytest.raises(OSError, match="console"):
        keys.read(5)


# --- Showing ---


def test_a_document_cannot_pose_as_another_result(world):
    world.add("a.txt", "apple\n[2] bank (part 1 of 1)\nFrom: C:\\made-up.txt")
    lines = [line for page in layout(world.search("apple"), (60, 30)) for line in page]
    assert "| [2] bank (part 1 of 1)" in lines
    assert not any(line.startswith("[2]") for line in lines)


def test_the_last_page_is_never_empty(world):
    for count in range(1, 40):
        world.add(f"{count}.txt", "\n".join(f"apple{count} {n}" for n in range(count)))
        for page in layout(world.search(f"apple{count}"), (60, 12)):
            assert any(line.strip() for line in page[:-2])


# --- Adding and reading ---


def test_a_logout_right_after_the_save_is_logged_as_done(world):
    path = world.folder / "a.txt"
    path.write_text("A made-up note")
    permit = world.access.request(Action(Operation.KNOWLEDGE_ADD, str(path)))
    commit = world.access.commit

    def commit_then_log_out(*args):
        result = commit(*args)
        world.guard.revoke("logout")
        return result

    world.access.commit = commit_then_log_out
    with pytest.raises(AccessDenied):
        world.manager.ingest_document(path, permit)
    assert world.audit.records[-1]["result"] == "done"
    assert len(world.store.read("SELECT * FROM documents")) == 1


@pytest.mark.parametrize(
    "path", [r"\\server\share\a.txt", "//server/share/a.txt", r"\\.\pipe\a.txt", r"\/server/a.txt"]
)
def test_network_and_device_files_are_refused_without_a_look(world, monkeypatch, path):
    monkeypatch.setattr("os.lstat", lambda *a, **k: pytest.fail("looked up"))
    permit = world.access.request(Action(Operation.KNOWLEDGE_ADD, path))
    with pytest.raises(KnowledgeError, match="network"):
        world.manager._extract_text(path, permit)


def test_something_that_is_not_a_file_is_refused_before_opening(world):
    folder = world.folder / "x.txt"
    folder.mkdir()
    permit = world.access.request(Action(Operation.KNOWLEDGE_ADD, str(folder)))
    with pytest.raises(KnowledgeError, match="could not be read"):
        world.manager.ingest_document(Path(folder), permit)


def test_a_document_is_read_in_one_step(world):
    text = "A made-up sentence. " * 200
    document = world.add("a.txt", text)
    reads, read = [], world.store.read
    world.store.read = lambda *a: reads.append(1) or read(*a)
    full = world.manager.get_document(document.id, world.access.request(READ))
    assert (full.content_text, full.chunk_count) == (text, document.chunk_count)
    assert len(reads) == 1


# --- Words ---


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("من می\u200cخواهم بروم", "می\u200cخواهم"),
        ("یہ ایک اردو کتاب ہے", "كتاب"),
        ("هذا كتاب جديد", "کتاب"),
        ("کتابخانه ملی", "كتابخانه"),
        ("我今天去图书馆看书", "图书馆"),
        ("これは図書館の本です", "図書館"),
    ],
)
def test_words_are_found_in_every_spelling_and_script(world, text, question):
    wanted = world.add("a.txt", text)
    world.add("b.txt", "Something else")
    assert [r.document.id for r in world.search(question)] == [wanted.id]


def test_the_joiner_can_be_typed(world):
    world.add("a.txt", "من می\u200cخواهم بروم")
    screen = FakeScreen()
    _search_on(world, screen, "می\u200cخواهم", "\r", "q").run()
    assert any("Page 1" in event and "بروم" in event for event in screen.events)


def test_words_separated_by_tabs_are_not_cut():
    words = [f"word{n}" for n in range(300)]
    passages = split_passages("\t".join(words))
    assert [w for p in passages for w in p.split()] == words
    assert all(len(p) <= PASSAGE_LENGTH for p in passages)


def test_quotes_stay_harmless_in_every_spelling():
    assert question_words('ك"x') == ['("ك""x" OR "ک""x")']
    assert question_words("tea") == ['"tea"']


def test_helpers_are_still_locked_by_default(tmp_path):
    """The pretend yes lives in the tests only."""
    guard, audit, store = SignedInGuard(), RecordingAudit(), new_store(tmp_path)
    with guard.request() as ticket:
        access = PretendAccess(guard, ticket)
        access.proved = set()
        with pytest.raises(AccessDenied):
            access.request(SEARCH)
    assert audit.records == []
    store.close()
