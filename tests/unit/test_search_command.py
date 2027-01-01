"""Joining M5: /search goes through Core and is refused while OQ-013 is open."""

import io

from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.knowledge.search_screen import SearchOutcome
from aladdin.providers import MockProvider


def test_search_is_refused_and_reaches_no_model(monkeypatch):
    provider = MockProvider({"name": "mock"})
    core = AladdinCore(config=Config(), provider=provider)
    core.initialize()
    outcome, _ = core.search_documents()
    assert outcome in (SearchOutcome.REFUSED, SearchOutcome.NO_SCREEN)
    assert provider.get_call_count() == 0


def test_the_command_line_drops_text_after_the_command(monkeypatch, capsys):
    from aladdin.__main__ import run_cli

    sent = []
    monkeypatch.setattr(
        AladdinCore, "process_message", lambda self, text: sent.append(text) or 1 / 0
    )
    monkeypatch.setattr("sys.stdin", io.StringIO("/search synthetic secret\n/exit\n"))
    assert run_cli() == 0
    assert sent == []
    out = capsys.readouterr().out
    assert "thrown away" in out and "synthetic secret" not in out
