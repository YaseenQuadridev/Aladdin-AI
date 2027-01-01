import os

import pytest


@pytest.fixture(autouse=True)
def _isolated_profile(tmp_path_factory, monkeypatch):
    """No test may read or write the real user profile (audit log, consent file)."""
    for name in [name for name in os.environ if name.startswith("ALADDIN_")]:
        monkeypatch.delenv(name)
    home = str(tmp_path_factory.mktemp("profile"))
    monkeypatch.setenv("USERPROFILE", home)
    monkeypatch.setenv("HOME", home)
