"""Adding, searching and showing documents, with made-up text and a pretend sign-in."""

from __future__ import annotations

import ast
import io
import logging
import threading
import time
from pathlib import Path

import pytest
from personal_data_helpers import (
    PretendAccess,
    RecordingAudit,
    SignedInGuard,
    new_store,
)

import aladdin
from aladdin.core import AladdinCore
from aladdin.knowledge import KnowledgeAccessDenied, KnowledgeError, KnowledgeManager
from aladdin.knowledge.manager import READ, SEARCH
from aladdin.knowledge.repository import KnowledgeRepository
from aladdin.knowledge.results_view import (
    ResultsView,
    TerminalScreen,
    ViewUnavailable,
    clean,
    layout,
    wrap,
)
from aladdin.knowledge.search_screen import (
    SearchOutcome,
    SearchScreen,
    has_extra_text,
    is_search_command,
)
from aladdin.knowledge.text import PASSAGE_LENGTH, decode, question_words, split_passages
from aladdin.memory.access import AccessDenied, Action, CoreAccess, Operation, Permit
from aladdin.models import ModelResponse, ToolCall
from aladdin.providers import MockProvider
from aladdin.runtime import AuditError, StateGuard

SOURCE = Path(aladdin.__file__).parent
SECRET = "zebrafish"


class FakeScreen:
    def __init__(self) -> None:
        self.events: list = []
        self.has_screen = True
        self.gate = threading.Event()
        self.gate.set()

    def available(self):
        return self.has_screen

    def size(self):
        return 60, 20

    def draw(self, lines):
        self.gate.wait(5)
        self.events.append("\n".join(lines))

    def clear(self):
        self.events.append("CLEAR")


class FakeKeys:
    """Presses prepared keys. A callable in the list is run instead of pressed."""

    def __init__(self, *keys) -> None:
        self.keys = [k for part in keys for k in (part if isinstance(part, str) else [part])]
        self.discards = 0
        self.before_key = lambda: None

    def read(self, seconds):
        self.before_key()
        if not self.keys:
            raise AssertionError("The screen waited for a key that never came")
        key = self.keys.pop(0)
        if callable(key):
            return key()
        return key

    def discard(self):
        self.discards += 1


class World:
    def __init__(self, tmp_path, ticket, guard) -> None:
        self.folder = tmp_path
        self.guard = guard
        self.access = PretendAccess(guard, ticket)
        self.audit = RecordingAudit()
        self.store = new_store(tmp_path)
        self.manager = KnowledgeManager(self.store, self.audit, self.access)

    def add(self, name, text):
        path = self.folder / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        permit = self.access.request(Action(Operation.KNOWLEDGE_ADD, str(path)))
        return self.manager.ingest_document(path, permit)

    def search(self, question, limit=10):
        return self.manager.search(question, limit, self.access.request(SEARCH))

    def screen(self, *keys):
        fake, pressed = FakeScreen(), FakeKeys(*keys)
        search = SearchScreen(self.manager, self.access, fake, pressed)
        pressed.before_key = lambda: search.view.wait(5)  # Look first, then press.
        return fake, search


@pytest.fixture
def world(tmp_path):
    guard = SignedInGuard()
    with guard.request() as ticket:
        made = World(tmp_path, ticket, guard)
        yield made
        made.store.close()


# --- Normal routes stay locked ---


def test_a_store_without_a_real_yes_still_refuses(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    records = len(world.audit.records)
    for access in (None, CoreAccess(world.guard, world.access._ticket)):
        manager = KnowledgeManager(world.store, world.audit, access)
        for permit in (None, Permit("forged")):
            for call in (
                lambda: manager.search(SECRET, permit=permit),
                lambda: manager.list_documents(permit=permit),
                lambda: manager.get_stats(permit=permit),
                lambda: manager.get_document("x", permit),
                lambda: manager.delete_document("x", permit),
                lambda: manager.ingest_document(world.folder / "a.txt", permit),
                lambda: manager._extract_text(world.folder / "a.txt", permit),
                manager.initialize,
            ):
                with pytest.raises(KnowledgeAccessDenied, match="KD-001"):
                    call()
    assert len(world.audit.records) == records


def test_the_repository_checks_for_itself(world):
    with pytest.raises(KnowledgeAccessDenied):
        KnowledgeRepository(world.store)
    repository = KnowledgeRepository(world.store, CoreAccess(world.guard, world.access._ticket))
    forged = Permit("forged")
    for call in (
        lambda: repository.search(forged, SEARCH, "word", 5),
        lambda: repository.search(forged, SEARCH, "?", 5),
        lambda: repository.get(forged, READ, "x"),
        lambda: repository.list(forged, READ, 5, 0),
        lambda: repository.delete(forged, READ, "x"),
        lambda: repository.add(forged, READ, {}, []),
        lambda: repository.statistics(forged, READ),
    ):
        with pytest.raises(AccessDenied):
            call()


def test_the_real_program_refuses_and_never_asks_for_the_question(tmp_path):
    guard, audit = StateGuard(), RecordingAudit()
    with guard.request() as ticket:
        access = CoreAccess(guard, ticket)
        screen, keys = FakeScreen(), FakeKeys(SECRET, "\r")
        outcome = SearchScreen(KnowledgeManager(None, audit, access), access, screen, keys).run()
    assert outcome is SearchOutcome.REFUSED
    assert screen.events == []
    assert "".join(keys.keys) == SECRET + "\r"
    assert audit.records == []


def test_a_model_that_asks_for_a_search_is_refused():
    provider = MockProvider({"name": "mock", "model": "test"})
    provider.add_response(
        ModelResponse(
            text="",
            tool_calls=[ToolCall(name="search_knowledge", arguments={"query": SECRET})],
            model="mock",
            provider="mock",
        )
    )
    provider.add_response(ModelResponse(text="refused", model="mock", provider="mock"))
    core = AladdinCore(provider=provider)
    core.initialize()
    core.process_message("search my documents")
    results = [m for m in core.get_current_session().messages if m.role == "tool"]
    assert [m.metadata["success"] for m in results] == [False]


def test_the_source_has_no_way_to_say_yes():
    says_yes, creates_store = [], []
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and node.name == "_verified":
                says_yes.append((path.name, ast.unparse(node.body[-1])))
            if isinstance(node, ast.Attribute) and ast.unparse(node) == "ProtectedStore.create":
                creates_store.append(path.name)
    assert says_yes == [("access.py", "return False")]
    assert creates_store == []


def test_personal_data_code_cannot_reach_a_model_or_the_network():
    forbidden = {"providers", "core", "session", "tools", "voice", "orchestration", "outbound"}
    network = {"httpx", "requests", "socket", "urllib", "http", "aiohttp", "subprocess"}
    files = [*(SOURCE / "knowledge").glob("*.py")]
    files += [SOURCE / "memory" / n for n in ("access.py", "personal.py", "protected_store.py")]
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            for name in names:
                parts = name.split(".")
                assert parts[0] not in network, (path.name, name)
                assert parts[0] != "aladdin" or not forbidden & set(parts), (path.name, name)


# --- Adding documents ---


def test_add_search_and_read_back(world):  # TS-KB-001
    text = "Aladdin is a personal AI assistant.\r\nSecond line with café."
    document = world.add("test_doc.md", text)
    assert (document.title, document.mime_type, document.chunk_count) == (
        "test_doc",
        "text/markdown",
        1,
    )
    assert document.content_text == ""
    found = world.search("assistant")
    assert [(r.document.id, r.position) for r in found] == [(document.id, 1)]
    full = world.manager.get_document(document.id, world.access.request(READ))
    assert full.content_text == text.replace("\r\n", "\n")
    assert world.manager.get_document("missing", world.access.request(READ)) is None


def test_the_same_content_is_stored_once(world):
    first = world.add("a.txt", "The same made-up text")
    second = world.add("b.txt", "The same made-up text")
    assert first.id == second.id
    stats = world.manager.get_stats(world.access.request(READ))
    assert stats == {"document_count": 1, "chunk_count": 1, "total_size_bytes": 21}


@pytest.mark.parametrize(
    ("name", "data", "reason"),
    [
        ("a.pdf", b"%PDF", "Only .txt"),
        ("a.txt", b"\xff\x00\xfe\x81", "not readable"),
        ("a.txt", b"zero\x00byte", "not readable"),
        ("a.txt", b" \n ", "empty"),
        ("a.txt", b"x" * 5_000_001, "too large"),
    ],
)
def test_unusable_files_are_refused_and_leave_nothing(world, name, data, reason):
    with pytest.raises(KnowledgeError, match=reason) as caught:
        world.add(name, data)
    assert str(world.folder) not in str(caught.value)
    assert world.store.read("SELECT * FROM documents") == []
    assert world.audit.records[-1]["result"] == "failed"


def test_missing_and_relative_files_are_refused(world):
    for path, reason in (
        (world.folder / "none.txt", "could not be read"),
        (Path("a.txt"), "full path"),
    ):
        permit = world.access.request(Action(Operation.KNOWLEDGE_ADD, str(path)))
        with pytest.raises(KnowledgeError, match=reason) as caught:
            world.manager.ingest_document(path, permit)
        assert caught.value.__context__ is None


def test_a_logout_while_adding_leaves_nothing_behind(world, monkeypatch):
    import aladdin.knowledge.manager as module

    def split_then_log_out(text):
        world.guard.revoke("logout")
        return [text]

    monkeypatch.setattr(module, "split_passages", split_then_log_out)
    with pytest.raises(AccessDenied):
        world.add("a.txt", "A made-up note")
    assert world.store.read("SELECT * FROM documents") == []
    assert world.store.read("SELECT * FROM passages") == []


def test_delete_removes_the_text_from_the_file_but_not_the_original(world):
    document = world.add("a.txt", f"A made-up {SECRET} note")
    world.add("b.txt", "Another note")
    action = Action(Operation.KNOWLEDGE_DELETE, document.id)
    permit = world.access.request(action)
    assert world.manager.delete_document(document.id, permit) is True
    with pytest.raises(KnowledgeAccessDenied):
        world.manager.delete_document(document.id, permit)
    assert world.search(SECRET) == []
    listed = world.manager.list_documents(permit=world.access.request(READ))
    assert [d.title for d in listed] == ["b"]
    world.store.close()
    for file in (world.folder / "protected").iterdir():
        assert SECRET.encode() not in file.read_bytes()
    assert SECRET in (world.folder / "a.txt").read_text()


# --- Searching ---


def test_the_right_document_comes_first(world):  # TS-KB-002
    world.add("a.txt", "Bread needs flour, water and time.")
    wanted = world.add("b.txt", "Aladdin is a personal AI assistant.")
    world.add("c.txt", "The garden has roses and an apple tree.")
    assert [r.document.id for r in world.search("personal AI assistant")] == [wanted.id]
    assert [r.document.id for r in world.search("What is my assistant called?")] == [wanted.id]
    assert [r.document.id for r in world.search("gardens")] != []


def test_no_match_gives_an_empty_list(world):  # TS-KB-003
    world.add("a.txt", "Bread needs flour.")
    for question in ("quantum computing", "", "???", "🙂"):
        assert world.search(question) == []


@pytest.mark.parametrize(
    "question",
    [
        '"',
        "flour AND",
        "content:flour",
        "flour*",
        "NEAR(flour water)",
        "fl(our",
        "-flour ^",
        "a\x00b",
        "'; DROP TABLE documents; --",
        "\ud800",
    ],
)
def test_nothing_in_a_question_acts_as_a_command(world, question):
    world.add("a.txt", "Bread needs flour.")
    world.search(question)
    assert len(world.search("flour")) == 1


def test_other_scripts_are_searchable(world):
    hindi = world.add("hindi.txt", "यह एक हिन्दी किताब है")
    urdu = world.add("urdu.txt", "یہ ایک اردو کتاب ہے")
    accent = world.add("accent.txt", "Un cafe\u0301 noir")
    assert [r.document.id for r in world.search("किताब")] == [hindi.id]
    assert [r.document.id for r in world.search("کتاب")] == [urdu.id]
    assert [r.document.id for r in world.search("café")] == [accent.id]
    assert world.search("तब") == []


def test_result_count_is_limited(world):
    for number in range(5):
        world.add(f"{number}.txt", f"Made-up apple note {number}")
    assert len(world.search("apple", 3)) == 3
    assert len(world.search("apple", 0)) == 1


def test_a_thousand_documents_are_searched_within_a_second(world):  # PRD-NFR-015
    def fill(connection):
        for number in range(1000):
            connection.execute(
                "INSERT INTO documents VALUES (?, 't', 'p', 'm', 1, ?, '2026-01-01')",
                (str(number), str(number)),
            )
            connection.executemany(
                "INSERT INTO passages (document_id, position, content) VALUES (?, ?, ?)",
                [(str(number), p, f"apple word{number} " + "filler text " * 60) for p in range(5)],
            )

    world.store.write(fill, lambda step: step())
    start = time.perf_counter()
    assert world.search("word777 apple")[0].document.id == "777"
    assert len(world.search("apple", 10)) == 10
    assert time.perf_counter() - start < 1


def test_a_logout_during_the_read_throws_the_result_away(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    permit = world.access.request(SEARCH)
    read = world.store.read

    def read_then_log_out(*args):
        rows = read(*args)
        world.guard.revoke("logout")
        return rows

    world.store.read = read_then_log_out
    with pytest.raises(AccessDenied):
        world.manager.search(SECRET, permit=permit)


# --- Text helpers ---


def test_passages_are_bounded_and_lose_nothing():
    text = ("Sentence one. " * 40 + "\n\n") * 10 + "x" * 3000
    passages = split_passages(text)
    assert "".join(passages) == text
    assert all(0 < len(p) <= PASSAGE_LENGTH for p in passages)
    assert split_passages("") == []


def test_text_and_question_helpers():
    assert decode("héllo".encode("utf-16")) == "héllo"
    assert decode("\ufeffhi".encode()) == "hi"
    assert question_words("find my diagnosis!") == ['"diagnosis!"']
    assert question_words("who is who") == ['"who"', '"is"']
    assert len(question_words(" ".join(f"w{n}" for n in range(100)))) == 32


def test_a_document_cannot_control_the_window():
    assert clean("a\x1b[2J\x07\u202eb\r\u200d\tc\x9b") == "a[2Jb\u200d    c"


def test_wrapping_fits_the_window():
    text = "word " * 50 + "y" * 100 + " 漢字" * 30
    for line in wrap(text, 20):
        assert sum(2 if c in "漢字" else 1 for c in line) <= 20
    joined = "".join(wrap(text, 20)).replace(" ", "")
    assert joined == text.replace(" ", "")


# --- The results view ---


def test_a_full_search_shows_the_source_and_clears_last(world):
    world.add("a.txt", f"A made-up {SECRET} note")
    screen, search = world.screen(SECRET, "\r", "q")
    assert search.run() is SearchOutcome.FINISHED
    assert any("[1] a (part 1 of 1)" in e and "A made-up" in e for e in screen.events)
    assert screen.events[-1] == "CLEAR"
    assert screen.events.count("CLEAR") == 1
    assert not search.view.is_open
    assert world.access.requested[-1] == SEARCH


def test_paging_and_an_empty_result(world):
    world.add("long.txt", "\n".join(f"apple line {n}" for n in range(60)))
    screen, search = world.screen("apple\r", "nnb", "\x1b")
    assert search.run() is SearchOutcome.FINISHED
    shown = [e[e.index("Page ") :][:6] for e in screen.events if "Page " in e]
    assert shown == ["Page 1", "Page 2", "Page 3", "Page 2"]
    screen, search = world.screen("nothing\r", "q")
    assert search.run() is SearchOutcome.FINISHED
    assert "No matching text" in screen.events[-2]


@pytest.mark.parametrize("keys", [(SECRET, "\x1b"), (SECRET, "\x03"), ("\r",), ("ab\b\b\r",)])
def test_a_cancelled_question_searches_nothing(world, keys):
    screen, search = world.screen(*keys)
    assert search.run() is SearchOutcome.CANCELLED
    assert screen.events[-1] == "CLEAR"
    assert world.audit.records == []


def test_a_window_without_a_separate_screen_asks_nothing(world):
    screen, search = world.screen(SECRET, "\r")
    screen.has_screen = False
    assert search.run() is SearchOutcome.NO_SCREEN
    assert screen.events == []


@pytest.mark.parametrize("moment", ["typing", "reading"])
def test_a_logout_closes_the_screen_while_it_waits_for_a_key(world, moment):
    world.add("a.txt", f"A made-up {SECRET} note")

    def log_out():
        world.guard.revoke("logout")

    keys = ("ze", log_out) if moment == "typing" else (SECRET, "\r", log_out)
    screen, search = world.screen(*keys)
    assert search.run() is SearchOutcome.ENDED
    assert screen.events[-1] == "CLEAR"


def test_the_question_is_in_no_record_log_or_message(world, caplog, capsys):
    caplog.set_level(logging.DEBUG)

    def fail(*args, **kwargs):
        raise RuntimeError(f"syntax error near {SECRET}")

    outcomes = []
    for ending in ("found", "failed", "audit"):
        if ending == "failed":
            world.store.read = fail
        if ending == "audit":
            world.audit.fail_on = "about_to"
        _, search = world.screen(SECRET, "\r", "q")
        outcomes.append(search.run())
    assert outcomes == [SearchOutcome.FINISHED, SearchOutcome.FAILED, SearchOutcome.FAILED]
    printed = capsys.readouterr()
    everything = [repr(world.audit.records), caplog.text, printed.out, printed.err]
    everything += [o.value for o in SearchOutcome]
    assert not any(SECRET in text for text in everything)


def test_a_failed_audit_record_stops_the_search_before_reading(world):
    world.audit.fail_on = "about_to"
    world.store.read = lambda *a: pytest.fail("read without a record")
    with pytest.raises(AuditError):
        world.search(SECRET)


def test_closing_never_waits_and_clearing_is_last_when_the_window_is_paused(world):
    screen = FakeScreen()
    view = ResultsView(screen, world.access)
    permit = world.access.request(SEARCH)
    number = view.open()
    screen.gate.clear()  # The window is paused.
    for page in ("one", "two", "three"):
        assert view.show(number, [page], permit, SEARCH)
    start = time.perf_counter()
    world.guard.revoke("logout")
    view.close()
    assert time.perf_counter() - start < 0.5
    with pytest.raises(AccessDenied):
        view.show(number, ["late"], permit, SEARCH)
    screen.gate.set()
    assert view.wait(5)
    assert screen.events[-1] == "CLEAR"
    assert not {"two", "three", "late"} & set(screen.events)


def test_an_old_view_cannot_draw_into_a_new_one(world):
    screen = FakeScreen()
    view = ResultsView(screen, world.access)
    permit = world.access.request(SEARCH)
    old = view.open()
    view.show(old, ["old"], permit, SEARCH)
    view.wait(5)
    new = view.open()
    assert view.show(old, ["stale"], permit, SEARCH) is False
    assert view.show(new, ["new"], permit, SEARCH) is True
    view.close()
    assert view.wait(5)
    assert screen.events == ["old", "CLEAR", "new", "CLEAR"] or screen.events == [
        "old",
        "CLEAR",
        "CLEAR",
    ]


def test_clearing_is_last_under_many_races(world):
    permit = world.access.request(SEARCH)
    screen = FakeScreen()
    view = ResultsView(screen, world.access)
    for _ in range(100):
        number = view.open()
        writers = [
            threading.Thread(target=view.show, args=(number, ["page"], permit, SEARCH))
            for _ in range(4)
        ]
        closer = threading.Thread(target=view.close)
        for thread in (*writers[:2], closer, *writers[2:]):
            thread.start()
        for thread in (*writers, closer):
            thread.join()
        assert view.wait(5)
        assert screen.events[-1] == "CLEAR"


def test_a_screen_that_breaks_closes_the_view(world):
    class Broken(FakeScreen):
        def draw(self, lines):
            raise OSError("gone")

    screen = Broken()
    view = ResultsView(screen, world.access)
    view.show(view.open(), ["page"], world.access.request(SEARCH), SEARCH)
    assert view.wait(5)
    assert not view.is_open
    assert screen.events == ["CLEAR"]


def test_pages_fit_the_window(world):
    world.add("a.txt", "\x1b[31mapple " + "long made-up text " * 100)
    for size in ((60, 20), (10, 3), (200, 50)):
        for page in layout(world.search("apple"), size):
            assert len(page) <= max(6, size[1] - 1)
            assert all(len(line) <= max(20, size[0] - 1) for line in page)
            assert "\x1b" not in "".join(page)


class FakeTerminal(io.StringIO):
    encoding = "ascii"

    def isatty(self):
        return True


def test_the_terminal_uses_its_separate_screen(monkeypatch):
    import aladdin.knowledge.results_view as module

    monkeypatch.setattr(module, "_understands_sequences", lambda output: True)
    output = FakeTerminal()
    screen = TerminalScreen(output)
    assert screen.available()
    screen.clear()
    assert output.getvalue() == ""
    screen.draw(["café"])
    screen.draw(["two"])
    screen.clear()
    assert output.getvalue() == (
        "\x1b[?1049h\x1b[2J\x1b[Hcaf?\x1b[2J\x1b[Htwo\x1b[2J\x1b[H\x1b[?1049l"
    )
    assert not TerminalScreen(io.StringIO()).available()


def test_opening_without_a_screen_is_refused(world):
    screen = FakeScreen()
    screen.has_screen = False
    with pytest.raises(ViewUnavailable):
        ResultsView(screen, world.access).open()


# --- The command ---


def test_the_command_carries_no_question():
    assert is_search_command("/search")
    assert is_search_command(" /SEARCH my secret ")
    assert not is_search_command("/searching")
    assert not is_search_command("search")
    assert has_extra_text("/search my secret")
    assert not has_extra_text("/search ")


def test_going_back_to_chat_drops_text_typed_ahead(world):
    keys = FakeKeys(lambda: None, "\r", lambda: None)
    search = SearchScreen(world.manager, world.access, FakeScreen(), keys)
    shown = []
    search.return_to_chat(shown.append)
    assert keys.discards == 2
    assert shown == ["Press Enter to go back to the chat."]
