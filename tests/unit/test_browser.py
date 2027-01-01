"""M4: the browser reads allowed pages only. All pages here are made up."""

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from aladdin.browser import (
    BrowserDenied,
    BrowserOpenTool,
    BrowserUnavailable,
    ReadOnlyBrowser,
    check_address,
)
from aladdin.config import Config
from aladdin.models import Session
from aladdin.runtime import AuditWriter
from aladdin.tools import ToolExecutor, ToolRegistry, create_default_registry

HOSTS = frozenset({"127.0.0.1"})
# Read before the shared fixture swaps in a temporary profile.
REAL_PROFILE = os.environ.get("USERPROFILE")


@pytest.mark.parametrize(
    "url",
    ["https://other.test/", "file:///C:/x.txt", "http://127.0.0.1.other.test/",
     "http://user:pw@127.0.0.1/", "http://127.0.0.1\\@other.test/", "javascript:alert(1)",
     "http://127.0.0.1:bad/", "http://127.0.0.1 /"],
)
def test_other_addresses_are_refused(url):
    with pytest.raises(BrowserDenied):
        check_address(url, HOSTS)


def test_no_site_is_allowed_unless_listed():
    with pytest.raises(BrowserDenied):
        ReadOnlyBrowser().open("http://127.0.0.1/")


def test_the_browser_is_not_offered_to_the_model():
    assert not create_default_registry().has_tool("browser_open")


def test_the_browser_tool_is_refused_even_if_registered_and_enabled(tmp_path):
    opened = []

    class Spy(ReadOnlyBrowser):
        def open(self, url):
            opened.append(url)

    registry = ToolRegistry()
    tool = BrowserOpenTool(Spy(HOSTS))
    registry.register(tool)
    result = ToolExecutor(
        confirm_callback=lambda *a: True, config=Config(), tool_registry=registry,
        audit=AuditWriter(tmp_path / "a.jsonl"), enabled=frozenset({"browser_open"}),
    ).execute(tool, {"url": "http://127.0.0.1/"}, Session.create())
    assert not result.success and opened == []


class _Site(BaseHTTPRequestHandler):
    seen: list = []

    def do_GET(self):
        type(self).seen.append((self.headers["Host"], self.path))
        port = self.server.server_port
        if self.path == "/away":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/secret")
            self.end_headers()
            return
        body = (
            "<title>Made up</title><body><p>Plain text</p>"
            f"<img src='http://localhost:{port}/pixel'>"
            "<img src='/away'>"
            "<script>document.body.append('SCRIPT RAN')</script>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def site(monkeypatch):
    # The installed browser cannot start under a made-up Windows profile. It
    # still opens with a fresh, temporary browser profile of its own.
    if REAL_PROFILE:
        monkeypatch.setenv("USERPROFILE", REAL_PROFILE)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Site.seen = []
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _open(url):
    pytest.importorskip("playwright")
    try:
        return ReadOnlyBrowser(HOSTS).open(url)
    except BrowserUnavailable as error:
        pytest.skip(str(error))


def test_an_allowed_page_is_read_without_scripts_or_other_sites(site):
    page = _open(site + "/")
    assert page.title == "Made up"
    assert "Plain text" in page.text and "SCRIPT RAN" not in page.text
    assert any("localhost" in address for address in page.blocked)
    assert all(host.startswith("127.0.0.1") for host, _ in _Site.seen)


def test_a_redirect_to_another_site_is_refused(site):
    _open(site + "/")  # skips here, not below, when no browser can start
    with pytest.raises(BrowserDenied):
        ReadOnlyBrowser(HOSTS).open(site + "/away")
    assert "/secret" not in [path for _, path in _Site.seen]
