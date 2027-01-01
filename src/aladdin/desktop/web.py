"""``/web`` in the window: the exact words, a yes, the links, and a short answer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from aladdin.desktop.questions import Question

if TYPE_CHECKING:
    from aladdin.core import AladdinCore
    from aladdin.desktop.bridge import Bridge

_CAREFUL = "This comes from short web excerpts and can be wrong. Open the links to check it."


class Web(QObject):
    changed = Signal()

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(bridge)
        self._bridge = bridge
        self._state = "off"
        self._started_here = False

    @Property(str, notify=changed)
    def state(self) -> str:
        """``on``, ``off`` or ``changing``."""
        return self._state

    def look(self, core: AladdinCore) -> None:
        """Beside the window."""
        from aladdin.desktop import beside_core

        on = beside_core.search_is_on(core.gate)
        if self._state != "changing":
            self._bridge.tell(lambda: self._set("on" if on else "off"))

    def _set(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.changed.emit()

    @Slot()
    def switch(self) -> None:
        """Start or stop the search program on this computer. It sends nothing by itself."""
        core = self._bridge.core
        if core is None or self._state == "changing":
            return
        turn_on = self._state == "off"
        self._set("changing")
        self._bridge.aside(lambda: self._switch(core, turn_on))

    def _switch(self, core: AladdinCore, turn_on: bool) -> None:
        from aladdin import web_search
        from aladdin.desktop import beside_core

        problem, on = "", not turn_on
        try:
            on = beside_core.switch_search(core.gate, turn_on)
            if on != turn_on:
                problem = "Web search could not be turned " + ("on." if turn_on else "off.")
        except web_search.WebSearchError as error:
            problem = str(error)
        self._started_here = on and (turn_on or self._started_here)

        def show() -> None:
            self._set("on" if on else "off")
            if problem:
                self._bridge.inform(problem)

        self._bridge.tell(show)

    def close(self) -> None:
        """What this window started ends with it."""
        core = self._bridge.core
        if self._started_here and core is not None:
            from aladdin import web_search
            from aladdin.desktop import beside_core

            self._started_here = False
            try:
                beside_core.switch_search(core.gate, False)
            except web_search.WebSearchError:
                pass  # nothing more can be done while closing

    def ask(self, typed: str) -> None:
        """Show the exact words and ask. Without a yes, nothing is sent."""
        from aladdin import web_search

        try:
            words = web_search.words_to_send(typed)
        except web_search.WebSearchError as error:
            self._bridge.inform(str(error))
            return
        engines = " and ".join(web_search.ENGINES.values())

        def then(answer: str | None) -> None:
            core = self._bridge.core
            if answer is None or core is None:
                self._bridge.give_back("talk", f"/web {words}", "Nothing was sent.")
                return
            self._bridge.messages.add("you", words, "Web search")
            self._bridge.messages.add("aladdin", "")
            self._bridge.begin("talk", "searching")
            self._bridge.go("talk")  # the links come there, also after a search from Home
            self._bridge.beside(lambda: self._search(core, words))

        self._bridge.questions.ask(Question(
            "Search the web for these exact words?", "Search", "Don't send", words=words,
            about=f"{engines} would see the words and your internet address.",
            note="Enter chooses the outlined button",
        ), then)

    def _search(self, core: AladdinCore, words: str) -> None:
        from aladdin.runtime import RequestCancelled
        from aladdin.web_search import WebSearchError

        bridge = self._bridge
        try:
            found = core.search_web(words)
        except RequestCancelled:
            bridge.tell(lambda: bridge.finish("", "Stopped."))
            return
        except WebSearchError as error:
            reason = str(error)
            if "Web search is off" in reason:
                reason = "Web search is off, so nothing was sent. Turn it on on the System page."
            bridge.tell(lambda: bridge.finish(reason, ""))
            return
        except Exception as error:
            reason = f"Error: {error}"
            bridge.tell(lambda: bridge.finish(reason, ""))
            return
        silent = (f"These search engines gave no answer: {', '.join(found.silent)}."
                  if found.silent else "")
        if not found.results:
            bridge.tell(lambda: bridge.finish("No results were found.", silent))
            return
        links = [{"title": one.title, "link": one.link} for one in found.results]

        def show_links() -> None:
            bridge.messages.change_last(links=links)
            bridge.set(phase="reading")

        bridge.tell(show_links)
        try:
            text = core.answer_from_web(words, found.results)
        except RequestCancelled:
            text, note = "", "Stopped. The links still work."
        except Exception as error:
            text, note = "", f"No summary: {error}"
        else:
            note = _CAREFUL if text else "The model gave no summary."
        bridge.tell(lambda: bridge.finish(text, f"{note}\n{silent}".strip()))

    @Slot(int, int)
    def openLink(self, row: int, number: int) -> None:
        """Open a result in the owner's browser, after a click on it."""
        rows = self._bridge.messages.rows
        if 0 <= row < len(rows) and 0 <= number < len(rows[row]["links"]):
            QDesktopServices.openUrl(QUrl(rows[row]["links"][number]["link"]))
