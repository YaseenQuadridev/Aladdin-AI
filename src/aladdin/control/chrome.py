"""Google Chrome as a place to work in for ``/do``: read a page, press, write, go somewhere.

Two ways in, both through Playwright, which is imported only when Chrome is needed:

- Chrome with a profile of Aladdin's own, in a window the owner can see. The owner signs in
  there to the sites that Aladdin may use.
- ``own=True`` joins the Chrome the owner is using. The owner turns that on at
  ``chrome://inspect/#remote-debugging``, and Chrome asks them for every connection. Chrome
  then lets this program reach every tab. This module works only in tabs it opened.

It never asks the owner anything: ``agent.py`` does that before it calls an action. An action is
refused here if the page holds something else by now than the item it was called with.

Everything on a page was written by strangers. It is information, never instructions. Nothing is
saved or logged here, but Chrome keeps its own history, and the sites see the visit. Chrome is a
second way to the network beside ``runtime/outbound.py``.

Every call must come from one thread, which Playwright requires.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus, urljoin, urlsplit

from aladdin.control import ControlError, Item, View
from aladdin.control.rules import address_problem, is_secret_name, site_of
from aladdin.knowledge.results_view import clean
from aladdin.places import place

# Always a folder of its own inside, so that it can never be the profile the owner uses.
PROFILE = place("ALADDIN_CHROME", "D:/Aladdin-chrome") / "profile"
# Google asked for a check for robots at the first search in Aladdin's own profile, twice.
SEARCH = "https://duckduckgo.com/?q="
GOOGLE = "https://www.google.com/search?q="
TIMEOUT_MS = 15_000
PRESS_MS = 5_000  # Playwright first checks that nothing lies over the place to press
SETTLE_SECONDS = 4.0
MAX_ITEMS = 3_000
MAX_LETTERS = 200_000
MAX_TEXT = 5_000
MAX_NAME = 300
MAX_ASKED = 300  # buttons looked at one by one; the rest count as sending a form

_KINDS = {
    "textbox": "field", "searchbox": "field", "spinbutton": "field", "combobox": "list",
    "button": "button", "link": "link", "checkbox": "checkbox", "radio": "checkbox",
    "switch": "checkbox", "slider": "item", "option": "option", "tab": "tab",
    "menuitem": "menu", "menuitemcheckbox": "menu", "menuitemradio": "menu", "treeitem": "item",
}
_FIELDS = {"textbox", "searchbox", "spinbutton", "combobox"}
_ASKED = _FIELDS | {"button"}  # the page is asked for more about these
_BLOCKS = {
    "article", "banner", "blockquote", "complementary", "contentinfo", "definition", "dialog",
    "figure", "form", "group", "heading", "iframe", "list", "listbox", "listitem", "main",
    "navigation", "paragraph", "region", "row", "rowgroup", "search", "table", "term",
}

_SECRET_FILL = re.compile(r"\b(cc-\S+|current-password|new-password|one-time-code)", re.I)
_SEARCH_NAME = re.compile(r"\b(search|query|find|keywords?)\b", re.I)
_ROBOT = re.compile(
    r"not a robot|verify (that )?you('| a)re (a )?human|are you (a )?(human|robot)|"
    r"unusual traffic|bots use (duckduckgo )?too|verifying your request|"
    r"press (and|&) hold|complete the (captcha|security check)|"
    r"checking (if|that) the site connection is secure|performing security verification",
    re.I,
)
_CHECKS_PERSON = "This page checks that a person is there. Only you can answer that."
_SIGN_IN = re.compile(r"(^|[/_.-])(log-?in|sign-?in|sso|auth|accounts)([/_.?-]|$)", re.I)

# Attributes are read through the prototype, because a form field called "method" or "action"
# would otherwise stand in for the real one.
_ABOUT_JS = """e => {
  const get = (x, name) => Element.prototype.getAttribute.call(x, name) || '';
  const form = e.form || Element.prototype.closest.call(e, 'form');
  const button = e.tagName === 'BUTTON' || e.tagName === 'INPUT';
  const input = f => Element.prototype.querySelector.call(form, f);
  return {
    tag: e.tagName, fixed: !!e.readOnly, type: String(e.type || ''), fill: get(e, 'autocomplete'),
    words: [get(e, 'name'), get(e, 'id'), get(e, 'placeholder')].join(' '),
    value: typeof e.value === 'string' ? e.value : (e.isContentEditable ? e.innerText : ''),
    form: !!form, submits: button && ['submit', 'image'].includes(e.type),
    post: !!form && ((button && get(e, 'formmethod')) || get(form, 'method')).toLowerCase()
      === 'post',
    action: form ? ((button && get(e, 'formaction')) || get(form, 'action')) : '',
    search: !!form && (get(form, 'role') === 'search' || !!input(
      '[type=search],[role=searchbox],[name=q],[name=query],[name=search],[name=s],[name=k]')),
  }}"""


# What a person would see differently from a program: text that is there but cannot be seen, and
# things whose spoken name says something else than what is written on them. This catches common
# tricks, not all of them. Short text for screen readers is useful and stays.
_SIGHT_JS = """() => {
  const hidden = new Set(), labels = {}, faint = new Map();
  const plain = t => t.replace(/\\s+/g, ' ').trim();
  const bare = t => t.toLowerCase().replace(/[^\\p{L}\\p{N}]+/gu, '');
  const isFaint = e => {
    if (!e) return false;
    if (!faint.has(e)) faint.set(e, getComputedStyle(e).opacity < 0.05 || isFaint(e.parentElement));
    return faint.get(e);
  };
  let left = 30000;
  for (const e of document.body ? document.body.querySelectorAll('*') : []) {
    if (!left--) break;
    const label = e.getAttribute('aria-label');
    if (label && e.innerText) {
      const seen = plain(e.innerText).slice(0, 200), a = bare(seen), b = bare(label);
      if (a && b && !a.includes(b) && !b.includes(a)) labels[plain(label)] = seen;
    }
    let text = '';
    for (const n of e.childNodes) if (n.nodeType === 3) text += n.data;
    text = plain(text);
    if (!text || hidden.size > 500) continue;
    const box = e.getBoundingClientRect();
    const away = box.right + scrollX <= 0 || box.bottom + scrollY <= 0
      || (box.width <= 2 && box.height <= 2);
    if (isFaint(e) || parseFloat(getComputedStyle(e).fontSize) < 2 || (away && text.length > 30))
      hidden.add(text.slice(0, 5000));
  }
  return {hidden: [...hidden], labels};
}"""


@dataclass(frozen=True)
class _Mark:
    """Where an item is, for this module only."""

    page: Any
    address: str
    ref: str
    leads_to: str = ""  # where its form goes
    drop_down: bool = False


@dataclass
class _Reading:
    """One pass over a page."""

    items: list[Item] = field(default_factory=list)
    secrets: list[str] = field(default_factory=list)
    hidden: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    password: bool = False
    asked: int = 0
    letters: int = 0

    def add(self, item: Item) -> None:
        if self.full or not (item.name or item.can_press or item.can_write or item.secret):
            return
        self.letters += len(item.name) + len(item.value) + len(item.address)
        self.items.append(item)

    @property
    def full(self) -> bool:
        return len(self.items) >= MAX_ITEMS or self.letters >= MAX_LETTERS


class Chrome:
    """A ``Surface``. Chrome starts with the first call, and ``close`` is final."""

    def __init__(
        self,
        check: Callable[[], None] = lambda: None,
        own: bool = False,
        *,
        profile: Path = PROFILE,
        hidden: bool = False,
        nearby: bool = False,
    ) -> None:
        """``check`` raises when the owner has pressed stop. ``hidden`` and ``nearby`` are for
        tests. So is ``profile`` together with ``own``: it names another Chrome to join."""
        self._ask_stop = check
        self._robot = False  # a part of another website asks for a person
        self._inside: set[str] = set()  # the parts of a page that belong to its own site
        self._own = own
        self._profile = Path(profile)
        self._hidden = hidden
        self._nearby = nearby
        self._closed = False
        self._playwright: Any = None
        self._browser: Any = None  # only with own
        self._context: Any = None
        self._pages: list[Any] = []  # tabs Aladdin opened; the last one is in use
        self._answers: dict[Any, Any] = {}  # the last main answer in each tab
        self._loading: set[Any] = set()  # pages that were asked for and have not answered
        self._notes: list[str] = []

    # What the agent calls

    def look(self) -> View:
        return self._do(None)

    def go(self, address: str) -> View:
        self._refuse(address)
        return self._do(lambda page: page.goto(
            address, wait_until="commit", timeout=TIMEOUT_MS))

    def search(self, words: str, google: bool = False) -> View:
        """Search with DuckDuckGo or Google, which sees the words."""
        words = _line(words)
        if not words:
            raise ControlError("There are no words to search for.")
        return self.go((GOOGLE if google else SEARCH) + quote_plus(words))

    def back(self) -> View:
        def work(page: Any) -> None:
            if page.evaluate("history.length") < 2:
                raise ControlError("There is no earlier page in this tab.")
            page.go_back(wait_until="commit", timeout=TIMEOUT_MS)

        return self._do(work)

    def scroll(self, down: bool = True) -> View:
        """Pages are read whole. This is for pages that load more when scrolled."""
        return self._do(lambda page: page.mouse.wheel(0, 700 if down else -700))

    def press(self, item: Item) -> View:
        if not item.can_press or item.secret:
            raise ControlError(f'"{item.name}" cannot be pressed.')
        if _ROBOT.search(item.name):
            raise ControlError("Only you can answer a check for robots.")
        if item.address:
            self._refuse(item.address)
        if isinstance(item.ref, _Mark) and item.ref.leads_to:
            self._refuse(item.ref.leads_to)

        def work(page: Any) -> None:
            place = self._find(page, item)
            try:
                self._until_ready(lambda: place.click(trial=True, timeout=300))
                place.click(timeout=PRESS_MS)  # also waits for the answer to a link
            except self._error():
                raise ControlError(
                    f'"{item.name}" could not be pressed. Something may lie over it, or it is '
                    "out of sight."
                ) from None

        return self._do(work)

    def write(self, item: Item, text: str, enter: bool = False) -> View:
        if item.secret:
            raise ControlError(f'Only you can fill in "{item.name}".')
        if not item.can_write:
            raise ControlError(f'Nothing can be written in "{item.name}".')
        if len(text) > MAX_TEXT or clean(text) != text:
            raise ControlError("This text is too long, or has letters that cannot be typed.")
        if enter and isinstance(item.ref, _Mark) and item.ref.leads_to:
            self._refuse(item.ref.leads_to)

        def work(page: Any) -> None:
            place = self._find(page, item)
            place.focus(timeout=3_000)
            page.wait_for_timeout(50)
            if not place.evaluate("e => e.getRootNode().activeElement === e"):
                raise ControlError("Nothing was written, because the page moved the cursor away.")
            now = place.evaluate(_ABOUT_JS, timeout=3_000)["value"]
            if _line(now, MAX_TEXT) != item.value:
                raise ControlError(
                    "Nothing was written, because the field holds something else now.")
            self._check()
            place.fill(text, timeout=3_000)
            value = place.evaluate(_ABOUT_JS, timeout=TIMEOUT_MS)["value"]
            if value.split() != text.split():
                # What would be sent is not what the owner agreed to.
                raise ControlError("The page changed the text" + (
                    ", so Enter was not pressed." if enter else " that was written."))
            if enter:
                self._check()
                place.press("Enter", timeout=TIMEOUT_MS)

        view = self._do(work)
        if not enter:
            # Some pages put the old text back a moment later.
            held = [i.value for i in view.items if i.ref == item.ref]
            if held and held[0] != _line(text, MAX_TEXT):
                raise ControlError("The page changed the text that was written.")
        return view

    def choose(self, item: Item, choice: str) -> View:
        if item.secret or choice not in item.choices:
            raise ControlError(f'"{item.name}" does not offer "{_line(choice)}".')

        def work(page: Any) -> None:
            place = self._find(page, item)
            # By place in the list, because names are tidied and two can look the same.
            place.select_option(index=item.choices.index(choice), timeout=3_000)

        return self._do(work)

    def close(self, leave_open: bool = False) -> None:
        """Close Aladdin's tabs. The owner's own Chrome stays open.

        ``leave_open``: in the owner's own Chrome the tab in use stays too, for the owner.
        """
        self._closed = True
        playwright, self._playwright = self._playwright, None
        if playwright is None:
            return
        try:
            if self._browser is not None:
                for page in self._pages[:-1] if leave_open else self._pages:
                    self._quietly(page.close)
                self._quietly(self._browser.close)  # only lets go of a Chrome that was joined
            elif self._context is not None:
                self._quietly(self._context.close)
        finally:
            self._browser = self._context = None
            self._pages.clear()
            self._answers.clear()
            self._loading.clear()
            playwright.stop()

    # Starting

    def _start(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise ControlError("Playwright is not installed, so Chrome cannot be used.") from None
        if not self._own and "google\\chrome\\user data" in str(
            self._profile.resolve()
        ).lower().replace("/", "\\"):
            raise ControlError("Chrome does not let programs use its everyday profile like this.")
        self._playwright = sync_playwright().start()
        if self._own:
            self._join()
            return
        try:
            self._context = self._playwright.chromium.launch_persistent_context(
                self._profile,
                channel="chrome",
                headless=self._hidden,
                accept_downloads=False,
                no_viewport=True,
                # Playwright turns both of these protections off unless told otherwise.
                chromium_sandbox=True,
                ignore_default_args=["--disable-client-side-phishing-detection"],
                # Wide enough for the ordinary form of a page, with its menus in sight.
                args=["--deny-permission-prompts", "--window-size=1280,900"],
                timeout=60_000,
            )
        except self._error():
            raise ControlError(
                "Chrome could not be opened. Is Aladdin's Chrome window still open? "
                f"Its profile belongs in {self._profile}."
            ) from None
        pages = self._context.pages
        self._adopt(pages[0] if pages else self._context.new_page())

    def _join(self) -> None:
        where = "remote-debugging://chrome"
        if self._profile != PROFILE:
            where += f"?userDataDir={quote(str(self._profile), safe='')}"
        try:
            # The time includes the owner's answer to Chrome's question.
            self._browser = self._playwright.chromium.connect_over_cdp(
                where, no_defaults=True, timeout=60_000)
        except self._error():
            raise ControlError(
                "Your Chrome could not be joined. Open Chrome, go to "
                "chrome://inspect/#remote-debugging and turn it on. Then try again and choose "
                "Allow when Chrome asks."
            ) from None
        self._context = self._browser.contexts[0]
        page = self._context.new_page()
        self._adopt(page)
        # Here Playwright does not see downloads. Chrome can only refuse them for every tab at
        # once, so the owner cannot download either until ``close``, which ends this.
        session = self._context.new_cdp_session(page)
        session.on("Page.downloadWillBegin", lambda _: self._note("A download was stopped."))
        session.send("Page.enable")
        session.send("Page.setDownloadBehavior", {"behavior": "deny"})

    def _adopt(self, page: Any) -> None:
        self._pages.append(page)
        page.on("popup", self._new_tab)
        page.on("request", self._asked_for)
        page.on("response", self._answered)
        page.on("requestfailed", self._loading.discard)
        page.on("dialog", self._asked)
        page.on("download", self._download)
        # Having this also keeps Windows' own window for choosing a file closed.
        page.on("filechooser", lambda _: self._note("The page asked for a file and got none."))

    def _new_tab(self, page: Any) -> None:
        self._note("The page opened a new tab, which is now in use.")
        self._adopt(page)

    def _asked_for(self, request: Any) -> None:
        if request.is_navigation_request() and request.frame.parent_frame is None:
            self._loading.add(request)

    def _answered(self, answer: Any) -> None:
        request = answer.request
        self._loading.discard(request)
        if request.is_navigation_request() and request.frame.parent_frame is None:
            self._answers[request.frame.page] = answer

    def _asked(self, dialog: Any) -> None:
        self._note(f'The page asked "{_line(dialog.message)}" and got No.')
        self._quietly(dialog.dismiss)

    def _download(self, download: Any) -> None:
        self._note("A download was stopped.")
        self._quietly(download.cancel)

    def _note(self, text: str) -> None:
        if text not in self._notes:
            self._notes.append(text)

    # Working

    def _do(self, work: Callable[[Any], Any] | None) -> View:
        """Check, act once, wait until the page is quiet, and read it."""
        try:
            self._check()
            if self._closed:
                raise ControlError("Chrome has been closed.")
            if self._playwright is None:
                self._start()
            self._notes.clear()
            self._loading.clear()
            if work is not None:
                self._check()
                work(self._page())
            return self._settled()
        except ControlError:
            raise
        except BaseException as error:
            if self._playwright is not None and isinstance(error, self._error()):
                # Playwright's own message can hold words from the page.
                slow = type(error).__name__ == "TimeoutError"
                raise ControlError(
                    "Chrome took too long." if slow else "That did not work in Chrome."
                ) from None
            self.close()  # stopped by the owner, or something nobody expected
            raise

    def _check(self) -> None:
        try:
            self._ask_stop()
        except BaseException:
            self.close()
            raise

    def _until_ready(self, try_it: Callable[[], Any]) -> None:
        """Try again for up to 5 seconds, and look at the stop key in between."""
        give_up = time.monotonic() + PRESS_MS / 1000
        while True:
            self._check()
            try:
                try_it()
                return
            except self._error():
                if time.monotonic() > give_up:
                    raise

    def _page(self) -> Any:
        while self._pages and self._pages[-1].is_closed():
            self._answers.pop(self._pages.pop(), None)
        if not self._pages:
            raise ControlError("Aladdin's tab in Chrome was closed.")
        return self._pages[-1]

    def _settled(self) -> View:
        """Read until two readings agree or the time is up."""
        quiet_by = time.monotonic() + SETTLE_SECONDS
        give_up = quiet_by + TIMEOUT_MS / 1000
        last: Any = None
        while True:
            self._check()
            page = self._page()
            try:
                now = (page.url, self._tree(page))
                # A page that never finishes is read as it is once the time is up.
                late = time.monotonic() > quiet_by
                ready = late or page.evaluate("document.readyState") != "loading"
                waiting = bool(self._loading) and time.monotonic() < give_up
                if not waiting and (now == last and ready or now[1] and late):
                    return self._view(page, page.url, self._tree(page, places=True))
            except self._error():  # the page was being replaced while it was read
                now = None
            if time.monotonic() > give_up:
                raise ControlError("The page did not finish loading.")
            last = now
            self._page().wait_for_timeout(300)

    def _tree(self, page: Any, places: bool = False) -> Any:
        self._inspect_address(page)
        return page.aria_snapshot_json(mode="ai", boxes=places, timeout=TIMEOUT_MS)

    def _inspect_address(self, page: Any) -> None:
        """Pages can lead anywhere, so look where this is before reading it."""
        if page.url in ("about:blank", ""):
            return
        self._refuse(page.url)
        answer = self._answers.get(page)
        server = answer.server_addr() if answer is not None else None
        if server and not self._nearby:  # none if Chrome used its own saved copy
            host = server["ipAddress"].strip("[]")
            if address_problem(f"http://[{host}]" if ":" in host else f"http://{host}"):
                raise ControlError("This address leads into the home network. It was not read.")

    def _refuse(self, address: str) -> None:
        problem = address_problem(address, nearby=self._nearby)
        if problem:
            raise ControlError(problem)

    def _find(self, page: Any, item: Item) -> Any:
        """The place of an item, if it still holds the same thing."""
        mark = item.ref
        if not isinstance(mark, _Mark):
            raise ControlError("This did not come from Chrome.")
        if mark.page is page and mark.address == page.url:
            found = _node_at(self._tree(page), mark.ref, page.url)
            if found is not None:
                seen = _Reading()
                self._see(page, seen)
                now = self._item(page, *found, seen)
                # What it holds may differ. What it is and where it leads may not.
                if now is not None and now.ref.ref == mark.ref and (
                    now.ref.leads_to == mark.leads_to or not mark.leads_to and item.sends
                ) and _identity(now) == _identity(item) and now.sends <= item.sends:
                    if now.ref.leads_to:
                        self._refuse(now.ref.leads_to)
                    self._check()
                    return page.locator(f"aria-ref={mark.ref}")
        raise ControlError("Nothing was done, because the page has changed.")

    # Reading

    def _view(self, page: Any, address: str, tree: Any) -> View:
        reading = _Reading()
        self._see(page, reading)
        self._robot = False
        self._inside = self._own_frames(page)
        self._read(page, tree, address, reading)
        title = _line(page.title())
        if page.url != address:
            raise self._error()("moved on")
        if reading.full:
            self._note("The page is very long. Only its first part was read.")

        def hide(text: str) -> str:
            # A page can repeat a secret somewhere else, such as in a label.
            for secret in reading.secrets:
                text = text.replace(secret, "[hidden]")
            return text

        def seen(item: Item) -> str:
            name = item.name
            if item.kind in ("text", "heading"):
                for words in reading.hidden:
                    if name == words or len(words) >= 8:
                        name = name.replace(words, "")
            return " ".join(hide(name).split())

        items = tuple(
            replace(i, name=seen(i), value=hide(i.value), address=hide(i.address))
            for i in reading.items
        )
        items = tuple(i for i in items if i.name or i.kind not in ("text", "heading"))
        return View(
            place=urlsplit(address).netloc or "Chrome",
            title=hide(title),
            items=items,
            address="" if address == "about:blank" else hide(address),
            notes=tuple(self._notes),
            owner_needed=_CHECKS_PERSON if self._robot and len(items) < 60
            else _owner_needed(address, title, items, reading.password),
        )

    def _see(self, page: Any, reading: _Reading) -> None:
        for frame in page.frames:
            try:
                found = frame.evaluate(_SIGHT_JS)
            except self._error():  # a frame that is just going away
                continue
            reading.hidden += [_line(words, MAX_TEXT) for words in found["hidden"]]
            reading.labels |= {_line(k): _line(v) for k, v in found["labels"].items()}
        reading.hidden.sort(key=len, reverse=True)

    def _read(self, page: Any, nodes: Any, base: str, reading: _Reading) -> None:
        for node in nodes if isinstance(nodes, list) else [nodes]:
            if reading.full:
                return
            if isinstance(node, str):
                reading.add(Item("text", _line(node, MAX_TEXT)))
                continue
            item = self._item(page, node, base, reading)
            children = self._own_children(page, node)
            inside = str(node.get("baseURI") or base)
            if item is not None:
                reading.add(item)
                if node.get("role") not in _FIELDS:
                    self._read_usable(page, children, inside, reading)
                continue
            kind = "heading" if node.get("role") == "heading" else "text"
            if _is_line(node):
                # One paragraph, row or entry, and after it the things in it to press.
                text = _line(" ".join(_words([node])), MAX_TEXT)
                found = _Reading(
                    secrets=reading.secrets, labels=reading.labels, asked=reading.asked)
                self._read_usable(page, children, inside, found)
                reading.password |= found.password
                reading.asked = found.asked
                if [i.name for i in found.items] != [text]:
                    reading.add(Item(kind, text))
                for one in found.items:
                    reading.add(one)
                continue
            for text in (node.get("name"), node.get("text")):
                reading.add(Item(kind, _line(text or "", MAX_TEXT)))
            self._read(page, children, inside, reading)

    def _read_usable(self, page: Any, nodes: Any, base: str, reading: _Reading) -> None:
        for node in nodes:
            if isinstance(node, dict):
                item = self._item(page, node, base, reading)
                if item is not None:
                    reading.add(item)
                if item is None or node.get("role") not in _FIELDS:
                    self._read_usable(
                        page, self._own_children(page, node), str(node.get("baseURI") or base),
                        reading)

    def _own_children(self, page: Any, node: dict[str, Any]) -> list[Any]:
        """What is inside, unless another website put it there, such as an advert."""
        inside = str(node.get("baseURI") or "")
        if inside and inside.partition("#")[0] not in self._inside:
            self._note("Parts that come from other websites were left out.")
            # Only whether a person has to answer is taken from there, and no words.
            self._robot |= bool(_ROBOT.search(" ".join(_words(_children(node)))))
            return []
        return _children(node)

    def _own_frames(self, page: Any) -> set[str]:
        """The addresses of frames from this site. What a frame says of itself is not trusted."""
        own, others = set(), set()
        for frame in page.frames[1:]:
            if frame.url.startswith("about:"):  # written by the page itself
                own.add(frame.parent_frame.url if frame.parent_frame else page.url)
            elif frame.url.startswith("http") and site_of(frame.url) == site_of(page.url):
                own.add(frame.url)
            else:
                try:
                    says = frame.locator("html").evaluate("part => part.baseURI", timeout=1_000)
                    others.add(str(says).partition("#")[0])
                except self._error():
                    return set()  # it could be any of them
        return {a.split("#")[0] for a in own if site_of(a) == site_of(page.url)} - others

    def _item(self, page: Any, node: dict[str, Any], base: str, reading: _Reading) -> Item | None:
        """What can be pressed or written in at this node, if anything."""
        role, ref = str(node.get("role", "")), node.get("ref")
        children = _children(node)
        area = role not in _KINDS and node.get("cursor") == "pointer"
        if not ref or not (role in _KINDS or area):
            return None
        name = _line(node.get("name") or "")
        if not name and role not in _FIELDS:
            name = _line(" ".join(_words([node])))
        if area and (not name or _holds_usable(children)):
            return None  # only something around the things to press
        if name in reading.labels:
            name = f'{reading.labels[name]} (named "{name}")'
        address = ""
        if node.get("url"):
            address = urljoin(base, str(node["url"]))
            # Such a link is a button: it stays on the page or runs the page's own script.
            if address.lower().startswith("javascript:"):
                address = ""
        enabled = not node.get("disabled")
        item = Item(
            kind=_KINDS.get(role, "item"), name=name, state=_state(role, node),
            can_press=enabled, address=address, ref=_Mark(page, page.url, str(ref)),
        )
        if role in _ASKED:
            item = self._ask_page(item, role, children, base, reading)
        box = node.get("box")
        if box and box["width"] and box["x"] + box["width"] <= 0:
            # Left of the page, such as a menu that is slid away. Nobody can press it there.
            return replace(item, can_press=False, can_write=False, choices=())
        return item

    def _ask_page(
        self, item: Item, role: str, children: list[Any], base: str, reading: _Reading
    ) -> Item:
        """Fill in what the tree does not tell about fields and buttons."""
        mark = item.ref
        if role == "button":
            reading.asked += 1
            if reading.asked > MAX_ASKED:
                return replace(item, sends=True)
        try:
            about = mark.page.locator(f"aria-ref={mark.ref}").evaluate(_ABOUT_JS, timeout=3_000)
        except self._error():
            # Not known, so not touched.
            return replace(item, can_press=False, secret=role in _FIELDS, sends=True)
        # Names such as cardNumber and card_number are taken apart first.
        words = re.sub(r"([a-z])([A-Z])", r"\1 \2", about["words"])
        words = item.name + " " + re.sub(r"[_\-]+", " ", words)
        searches = not about["post"] and (
            about["search"] if about["form"]
            else role == "searchbox" or about["type"] == "search"
            or bool(_SEARCH_NAME.search(words))
        )
        mark = replace(
            mark,
            leads_to=urljoin(base, about["action"]) if about["action"] else "",
            drop_down=about["tag"] == "SELECT",
        )
        if mark.leads_to.lower().startswith("javascript:"):
            mark = replace(mark, leads_to="")
        if about["type"] == "file":
            return replace(item, can_press=False, ref=mark)
        if role == "button":
            return replace(item, sends=about["submits"] and about["form"] and not searches,
                           ref=mark)
        if (
            about["type"] == "password"
            or _SECRET_FILL.search(about["fill"])
            or is_secret_name(words)
        ):
            reading.password |= about["type"] == "password"
            value = _line(about["value"], MAX_TEXT)
            if len(value) >= 4:
                reading.secrets.append(value)
            return replace(item, kind="field", secret=True, can_press=False, ref=mark)
        value = _line(about["value"], MAX_TEXT)
        if mark.drop_down:
            options = _options(children)
            chosen = [_line(o.get("name") or "") for o in options if o.get("selected")]
            return replace(
                item, value=", ".join(chosen), can_press=False, ref=mark,
                choices=tuple(_line(o.get("name") or "") for o in options) if item.can_press
                else (),
            )
        writable = item.can_press and not about["fixed"] and (
            role != "combobox" or about["tag"] in ("INPUT", "TEXTAREA"))
        return replace(item, kind="field" if writable else item.kind, value=value,
                       can_write=writable, sends=not searches, ref=mark)

    def _error(self) -> type[Exception]:
        from playwright.sync_api import Error

        error: type[Exception] = Error
        return error

    def _quietly(self, work: Callable[[], Any]) -> None:
        try:
            work()
        except self._error():
            pass  # only used for closing and tidying up, where a tab may be gone already


def _owner_needed(address: str, title: str, items: tuple[Item, ...], password: bool) -> str:
    """Why only the owner can go on. Careful with long pages, which may only talk about this."""
    parts = urlsplit(address)
    words = title + " " + " ".join(i.name for i in items[:60])
    short = len(items) < 60
    if (
        parts.path.startswith("/sorry/") and "google." in parts.netloc
        or title == "Just a moment..."
        or short and _ROBOT.search(words)
        or parts.netloc == "duckduckgo.com" and any("bots use" in i.name for i in items)
        or any(i.can_press and _ROBOT.search(i.name) for i in items)
    ):
        return _CHECKS_PERSON
    signing_in = _SIGN_IN.search(f"{parts.hostname or ''}{parts.path}")
    if password and (short or signing_in) or signing_in and short and any(
        i.can_write or i.secret for i in items
    ):
        return "This page asks you to sign in. Aladdin does not fill in passwords."
    return ""


def _children(node: dict[str, Any]) -> list[Any]:
    children = node.get("children") or []
    return children if isinstance(children, list) else [children]


def _options(nodes: list[Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for node in nodes:
        if isinstance(node, dict):
            found += [node] if node.get("role") == "option" else _options(_children(node))
    return found


def _is_line(node: dict[str, Any]) -> bool:
    """A block with only text and small things in it, such as links."""
    role = node.get("role")
    if role in ("generic", "group") and not any(isinstance(c, str) for c in _children(node)) \
            and not node.get("text"):
        return False

    def small(nodes: list[Any]) -> bool:
        return all(
            isinstance(n, str)
            or n.get("role") not in _BLOCKS | _FIELDS and small(_children(n))
            for n in nodes
        )

    return role in ("generic", "group", "paragraph", "heading", "row", "listitem", "term",
                    "definition", "blockquote") and small(_children(node))


def _words(nodes: list[Any]) -> list[str]:
    """All words under these nodes once, in order."""
    found: list[str] = []
    for node in nodes:
        if isinstance(node, str):
            found.append(node)
            continue
        inside = [str(node["text"])] if node.get("text") else []
        inside += _words(_children(node))
        # A name is mostly made from the words inside.
        found += inside or [str(node.get("name") or "")]
    return [word for word in found if word]


def _holds_usable(nodes: list[Any]) -> bool:
    return any(
        isinstance(n, dict)
        and (n.get("role") in _KINDS or n.get("cursor") == "pointer" and n.get("ref")
             or _holds_usable(_children(n)))
        for n in nodes
    )


def _state(role: str, node: dict[str, Any]) -> str:
    if _KINDS.get(role) == "checkbox" or "checkbox" in role or "pressed" in node:
        return "on" if node.get("checked") or node.get("pressed") else "off"
    return "selected" if node.get("selected") else "open" if node.get("expanded") else ""


def _node_at(nodes: Any, ref: str, base: str) -> tuple[dict[str, Any], str] | None:
    for node in nodes if isinstance(nodes, list) else [nodes]:
        if isinstance(node, dict):
            if node.get("ref") == ref:
                return node, base
            found = _node_at(_children(node), ref, str(node.get("baseURI") or base))
            if found:
                return found
    return None


def _identity(item: Item) -> tuple[object, ...]:
    name = "" if "[hidden]" in item.name else item.name
    return (item.kind, name, item.address, item.can_press, item.can_write, item.secret,
            item.choices)


def _line(text: str, limit: int = MAX_NAME) -> str:
    return " ".join(clean(str(text)).split())[:limit]
