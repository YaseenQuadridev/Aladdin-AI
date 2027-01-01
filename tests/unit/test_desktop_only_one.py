"""The mark that lets only one Aladdin be open. It needs no window."""

import os
import uuid

import pytest

from aladdin.desktop import only_one


@pytest.fixture
def name(monkeypatch):
    mine = f"Local\\Aladdin-test-{uuid.uuid4()}"
    monkeypatch.setattr(only_one.OnlyOne.__init__, "__defaults__", (mine,))
    return mine


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_a_second_one_is_refused_until_the_first_ends(name):
    first, second = only_one.OnlyOne(), only_one.OnlyOne()
    assert first.take()
    assert not second.take()
    second.release()  # gives back nothing that is not its own
    assert not only_one.OnlyOne().take()
    first.release()
    assert second.take()
    second.release()
