"""Narrow, read-only page opening in a browser already on the laptop (M4).

Locked: ``BrowserOpenTool`` is not in the default registry, and opening a page
sends data out of Aladdin, so the permission check refuses it (decision O7).
Playwright is optional and imported only when a page is actually opened.

Network note: the browser is a second program that uses the network, outside
``runtime/outbound.py``. Its own rules are below. Pages are opened with scripts
off, without a saved profile, and only for hosts on an exact list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from aladdin.models import Session
from aladdin.tools.base import (
    Tool,
    ToolClassification,
    ToolParameter,
    ToolResult,
    ToolSchema,
)

MAX_TEXT = 20_000
TIMEOUT_MS = 15_000


class BrowserDenied(RuntimeError):
    """The address is not on the list, or the page tried to leave it."""


class BrowserUnavailable(RuntimeError):
    """Playwright or the installed browser cannot be used."""


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    text: str
    blocked: tuple[str, ...]  # addresses the page asked for and did not get


def check_address(url: str, allowed_hosts: frozenset[str]) -> str:
    """Return ``url`` if it may be opened, otherwise raise ``BrowserDenied``."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018 - raises for a malformed port
    except ValueError:
        raise BrowserDenied("The address is malformed") from None
    if parts.scheme not in ("http", "https") or not host:
        raise BrowserDenied("Only http and https addresses can be opened")
    if parts.username is not None or parts.password is not None:
        raise BrowserDenied("An address must not contain a user name or password")
    # Backslashes and spaces are read differently by different programs.
    if "\\" in url or any(ord(c) <= 32 for c in url):
        raise BrowserDenied("The address is malformed")
    if host.lower() not in allowed_hosts:
        raise BrowserDenied(f"'{host}' is not on the list of allowed sites")
    return url


class ReadOnlyBrowser:
    """Opens one page and returns its visible text. No clicking or typing."""

    def __init__(self, allowed_hosts: frozenset[str] = frozenset(), channel: str = "msedge"):
        self._hosts = frozenset(host.lower() for host in allowed_hosts)
        self._channel = channel

    def open(self, url: str) -> Page:
        check_address(url, self._hosts)
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError:
            raise BrowserUnavailable("Playwright is not installed") from None

        blocked: list[str] = []

        def handle(route: Any) -> None:
            address = route.request.url
            try:
                if route.request.method != "GET":
                    raise BrowserDenied("Only reading is allowed")
                check_address(address, self._hosts)
                # Fetched without following redirects, which would otherwise
                # reach a site that was never checked.
                response = route.fetch(max_redirects=0, timeout=TIMEOUT_MS)
                if 300 <= response.status < 400:
                    raise BrowserDenied("Redirects are refused")
                route.fulfill(response=response)
            except (BrowserDenied, Error):
                blocked.append(address)
                route.abort()

        # Second line of defence: the browser cannot look up any other name.
        rules = ", ".join(["MAP * ~NOTFOUND", *(f"EXCLUDE {h}" for h in sorted(self._hosts))])
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    channel=self._channel,
                    headless=True,
                    args=[f"--host-resolver-rules={rules}", "--no-proxy-server"],
                )
                try:
                    context = browser.new_context(
                        java_script_enabled=False,
                        accept_downloads=False,
                        service_workers="block",
                    )
                    context.route("**/*", handle)
                    page = context.new_page()
                    page.goto(url, timeout=TIMEOUT_MS)
                    return Page(
                        url=page.url,
                        title=page.title(),
                        text=page.inner_text("body")[:MAX_TEXT],
                        blocked=tuple(blocked),
                    )
                finally:
                    browser.close()
        except Error as error:
            if url in blocked:
                raise BrowserDenied("The page was refused") from None
            raise BrowserUnavailable(f"The page could not be opened: {type(error).__name__}") \
                from None


class BrowserOpenTool(Tool):
    """The browser as a tool. Not registered by default, and refused if it is."""

    def __init__(self, browser: ReadOnlyBrowser | None = None) -> None:
        self._browser = browser or ReadOnlyBrowser()

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="browser_open",
            description="Read the text of a web page on an allowed site",
            parameters=[ToolParameter(name="url", type="string", description="Page address")],
            classification=ToolClassification.DANGEROUS,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        try:
            page = self._browser.open(arguments["url"])
        except (BrowserDenied, BrowserUnavailable) as error:
            return ToolResult.error_result(str(error))
        return ToolResult.success_result({"url": page.url, "title": page.title, "text": page.text})
