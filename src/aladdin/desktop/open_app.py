"""``/do open <name>`` in the window: finds the app or the website by its name.

If it finds none, it asks "Did you mean ...?" with a similar name. A website is opened by ``/do``
itself, from its address, with every check that an address gets there.

An app that ``control/rules.py`` blocks is opened only after a yes for it, and is then left
alone: this file can start a program and see that its window came, and nothing else. An app that
is not blocked is opened by ``/do`` itself, with its exact name.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any, Protocol

from aladdin.control import ControlError
from aladdin.control.rules import blocked_program
from aladdin.control.windows import Windows, _App, _may_open, _words

if TYPE_CHECKING:
    from aladdin.runtime import AuditWriter

# The sites that ``/do`` knows by name. A test compares them with the list in control/agent.py.
SITES = frozenset({
    "wikipedia", "youtube", "google maps", "google", "gmail", "amazon", "flipkart", "github",
    "reddit", "linkedin", "whatsapp web", "bbc",
})
# More sites that the owner can name without an address. Only fixed, well-known addresses.
MORE_SITES = {
    "chatgpt": "chatgpt.com", "chat gpt": "chatgpt.com", "claude": "claude.ai",
    "gemini": "gemini.google.com", "perplexity": "www.perplexity.ai",
    "copilot": "copilot.microsoft.com", "deepseek": "chat.deepseek.com",
    "google drive": "drive.google.com", "google docs": "docs.google.com",
    "google calendar": "calendar.google.com", "google translate": "translate.google.com",
    "outlook": "outlook.live.com", "whatsapp": "web.whatsapp.com",
    "instagram": "www.instagram.com", "facebook": "www.facebook.com", "twitter": "x.com",
    "telegram": "web.telegram.org", "discord": "discord.com", "pinterest": "www.pinterest.com",
    "quora": "www.quora.com", "stack overflow": "stackoverflow.com", "spotify": "open.spotify.com",
    "netflix": "www.netflix.com", "canva": "www.canva.com", "notion": "www.notion.so",
    "hugging face": "huggingface.co", "ollama": "ollama.com",
}
_MOST = 3  # suggestions, one after another
_ALIKE = 0.72  # of 1; "calculater" and "Calculator" have 0.9
_WINDOW_SECONDS = 15.0
_PROTECTED = "it changes how Windows is protected or set up"
_KIND = r"(?:app|application|software|program)"
_REQUEST = re.compile(
    r"^(?:(?:please|can you|could you|will you)\s+)*(?:open|start|launch|run)\s+(?:up\s+)?"
    rf"(?:(?:the|my)\s+)?(?:{_KIND}\s+(?:called\s+|named\s+)?)?(?P<name>.+?)(?:\s+{_KIND})?"
    r"(?:\s+(?:on|in)\s+(?:my|this)\s+(?:pc|computer|laptop))?(?:\s+(?:for me|please))*\s*[.!?]*$",
    re.IGNORECASE)
# More than opening, or a website: the planner of ``/do`` does these.
_MORE = re.compile(r"\b(?:and|then|in|on|with|to|website|site|page)\b|[,;:/\\]|\w\.\w", re.I)
_BROWSER = r"(?:(?P<own>my)\s+(?:own\s+)?|the\s+|a\s+)?(?:google\s+)?(?:chrome|browser)"
_POLITE = r"^(?:(?:please|can you|could you|will you)\s+)*"
_END = r"(?:\s+(?:for me|please))*\s*[.!?]*$"
_TO = r"(?:open|launch|start|show|go to|visit)(?:\s+up)?(?:\s+the)?"
_SITE_REQUESTS = tuple(re.compile(_POLITE + pattern + _END, re.IGNORECASE) for pattern in (
    # "open ChatGPT in Chrome", "open Chrome and go to ChatGPT", "open the ChatGPT website"
    rf"{_TO}\s+(?P<name>.+?)(?:\s+(?:web)?(?:site|page))?\s+(?:in|on|with|using)\s+{_BROWSER}",
    rf"(?:open|launch|start|use)\s+{_BROWSER}\s*(?:,|and|then)+\s*(?:then\s+)?{_TO}"
    r"\s+(?P<name>.+?)(?:\s+(?:web)?(?:site|page))?",
    rf"{_TO}\s+(?P<name>.+?)\s+(?:web)?(?:site|page)",
    r"(?:go to|visit)\s+(?:the\s+)?(?P<name>.+?)",
))


@dataclass(frozen=True)
class Result:
    """What came out, in the form that the page shows."""

    answer: str
    steps: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    finished: bool = True
    read: bool = False


class Ask(Protocol):
    def __call__(self, title: str, yes: str, about: str) -> bool: ...


def app_name(task: str) -> str:
    """The name, if the task is only to open one app. Else nothing."""
    found = _REQUEST.match(" ".join(task.split()))
    name = found["name"].strip(" \"'") if found else ""
    return "" if _MORE.search(name) or name.casefold() in SITES else name


def site_name(task: str) -> tuple[str, bool]:
    """The name, if the task is only to open one website, and whether in the owner's Chrome."""
    for pattern in _SITE_REQUESTS:
        found = pattern.match(" ".join(task.split()))
        if found:
            name = found["name"].strip(" \"'")
            own = bool(found.groupdict().get("own"))
            return ("", False) if re.search(r"\b(?:and|then)\b|,", name, re.I) else (name, own)
    return "", False


def open_site(name: str, own: bool, ask: Ask) -> Result | str:
    """What ``/do`` should open: an address, or a name that it knows itself."""
    where = " in my Chrome" if own else ""
    known = name.casefold()
    if known in SITES or re.search(r"\w\.\w", name):
        return name + where
    if known in MORE_SITES:
        return MORE_SITES[known] + where
    for one in similar(name, [*SITES, *MORE_SITES]):
        address = MORE_SITES.get(one, "")
        if ask(f"Did you mean {address or one}?", "Open it",
               f'I know no website called "{name}".'):
            return (address or one) + where
    return Result(f'I know no website called "{name}". Write its address, such as bbc.com, '
                  f'or: /web {name}', finished=False)


def similar(name: str, names: list[str]) -> list[str]:
    """The names that may be meant, the best first."""
    asked = _words(name)
    scores = {one: _likeness(asked, _words(one)) for one in names}
    good = [one for one in scores if scores[one] >= _ALIKE]
    return sorted(good, key=lambda one: (-scores[one], len(one), one))[:_MOST]


def _likeness(asked: list[str], words: list[str]) -> float:
    if not asked or not words:
        return 0.0
    # "store" for Microsoft Store, "vs code" for Visual Studio Code
    short = "".join(word[0] for word in words)
    if all(any(word.startswith(part) for word in words) or (len(part) > 1 and part in short)
           for part in asked) and len("".join(asked)) > 2:
        return 0.95
    whole, other = "".join(asked), "".join(words)
    alike = SequenceMatcher(None, whole, other).ratio()
    return max(alike, *(0.95 * SequenceMatcher(None, whole, word).ratio()
                        for word in words if len(word) > 3), 0.0)


def _is_program(app: _App) -> bool:
    """The same kinds as for ``/do``: no documents, web addresses, scripts or uninstallers."""
    words = [*_words(app.id), *_words(app.name), *_words(app.target)]
    if any(word.startswith("unins") for word in words):
        return False
    return _may_open(app) or bool(_blocked(app)) and (
        app.target.lower().endswith(".exe") or "!" in app.id)


def _blocked(app: _App) -> str:
    file = re.split(r"[\\/]", app.target)[-1].lower()
    return blocked_program([*_words(app.id), *_words(app.name), *_words(file), file, app.name])


def open_app(
    name: str, ask: Ask, check: Callable[[], None], audit: AuditWriter,
    make: Callable[[Callable[[], None]], Any] = Windows,
) -> Result | str:
    """Open the app, or return the exact name of one that ``/do`` may open itself."""
    if _words(name) == ["aladdin"]:
        return Result("Aladdin is already open.")
    windows = make(check)
    try:
        apps: dict[str, _App] = {}
        for raw in windows._ask("apps"):
            app = _App(raw["id"], " ".join(raw["name"].split()), raw["target"])
            if _is_program(app) and _words(app.name) != ["aladdin"]:
                # Of two with one name, the one that may be used counts.
                if app.name not in apps or _blocked(apps[app.name]):
                    apps[app.name] = app
        exact = next((app for one, app in apps.items() if _words(one) == _words(name)), None)
        if exact is not None:
            reason = _blocked(exact)
            if reason == _PROTECTED:
                return _refused(exact)
            if reason and not ask(f"Open {exact.name}?", "Open", _about(reason)):
                return Result("Nothing was opened.", finished=False)
            return _start(windows, exact, check, audit) if reason else exact.name
        if name.casefold() in MORE_SITES:  # no such app, but a website
            return MORE_SITES[name.casefold()]
        offers = [apps[one] for one in similar(name, list(apps))
                  if _blocked(apps[one]) != _PROTECTED]
        for app in offers:
            reason = _blocked(app)
            about = f'I found no app called "{name}".'
            if ask(f"Did you mean {app.name}?", f"Open {app.name}",
                   f"{about}\n{_about(reason)}" if reason else about):
                return _start(windows, app, check, audit) if reason else app.name
        if offers:
            return Result(f'Nothing was opened. I know no other app like "{name}".',
                          finished=False)
        return Result(f'I found no app called "{name}", and none with a similar name. '
                      "For a website, write its address, such as bbc.com.", finished=False)
    finally:
        windows.close()


def _about(reason: str) -> str:
    return (f"I will only open it. Computer control never works inside it, because {reason}.")


def _refused(app: _App) -> Result:
    return Result(f"{app.name} is one that only you open, because {_PROTECTED}.", finished=False)


def _start(windows: Any, app: _App, check: Callable[[], None], audit: AuditWriter) -> Result:
    number = audit.record("about_to", action="control_open", where="windows")
    result = "failed"
    try:
        windows._ask("open", app=app.id)
        result = "done"
    finally:
        audit.record("outcome", about=number, result=result)
    end = time.monotonic() + _WINDOW_SECONDS
    while time.monotonic() < end:
        check()
        if any(_is_its_window(window, app) for window in windows._raw_windows()[0]):
            return Result(f"{app.name} is open. I leave it to you from here.",
                          (f"Opened {app.name}",))
        time.sleep(0.2)
    raise ControlError(f"Windows was asked to open {app.name}, but I saw no window of it.")


def _is_its_window(window: dict, app: _App) -> bool:
    target = app.target.casefold()
    return (app.id.casefold() in (one.casefold() for one in window["apps"])
            or bool(target) and target in (path.casefold() for path in window["paths"])
            or app.name.casefold() in window["title"].casefold())


__all__ = ["MORE_SITES", "SITES", "Result", "app_name", "open_app", "open_site", "similar",
           "site_name"]
