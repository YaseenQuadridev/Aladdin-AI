"""The models on this computer, and downloads of more through Ollama, each after a yes."""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from aladdin.desktop.questions import Question

if TYPE_CHECKING:
    from aladdin.core import AladdinCore
    from aladdin.desktop.bridge import Bridge

# Name, the name in Ollama's library, and gigabytes, read there on 2027-01-01. Nothing else
# can be downloaded from the window.
OFFERS = (
    ("Qwen3 4B", "qwen3:4b", 2.5),
    ("Llama 3.2 3B", "llama3.2:3b", 2.0),
    ("Gemma 3 4B", "gemma3:4b", 3.4),
    ("Phi-4 mini", "phi4-mini:3.8b", 2.5),
    ("Qwen2.5 Coder 3B", "qwen2.5-coder:3b", 1.9),
)
_SPARE = 2.0  # gigabytes that stay free for Windows


class _Stopped(Exception):
    """The owner stopped the download."""


class Models(QObject):
    changed = Signal()

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(bridge)
        self._bridge = bridge
        self._installed: list[tuple[str, int]] = []
        self._free = -1.0
        self._loading = ""
        self._got = self._total = 0
        self._note = ""
        self._stop = threading.Event()

    @Property("QVariantList", notify=changed)
    def installed(self) -> list[dict[str, Any]]:
        core = self._bridge.core
        if core is None:
            return []
        uses = {core.config.control.model: "Used for computer control",
                str(core.config.providers.primary.model): "Used for chat"}
        rows = [{"name": name, "size": _size(size), "use": uses.get(name, "Not used now"),
                 "used": name in uses} for name, size in self._installed]
        return sorted(rows, key=lambda row: (row["use"] != "Used for chat", not row["used"]))

    @Property("QVariantList", notify=changed)
    def offers(self) -> list[dict[str, Any]]:
        here = {name for name, _ in self._installed}
        return [{"title": title, "name": name, "size": f"{size:.1f} GB",
                 "loading": name == self._loading}
                for title, name, size in OFFERS if name not in here]

    @Property(float, notify=changed)
    def part(self) -> float:
        return self._got / self._total if self._total else 0.0

    @Property(str, notify=changed)
    def progress(self) -> str:
        return (f"{self._got / 1e9:.1f} of {self._total / 1e9:.1f} GB" if self._total
                else "Starting")

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return bool(self._loading)

    @Property(str, notify=changed)
    def note(self) -> str:
        return self._note

    @Property(str, notify=changed)
    def room(self) -> str:
        return (f"{self._free:.1f} GB free on drive {_folder().drive[:1]}, where Ollama keeps "
                "its models." if self._free >= 0 else "")

    @Slot()
    def look(self) -> None:
        core = self._bridge.core
        if core is not None:
            self._bridge.aside(lambda: self._look(core))

    def _look(self, core: AladdinCore) -> None:
        from aladdin.desktop import beside_core

        found, free = beside_core.installed_models(core), _free()

        def show() -> None:
            self._installed, self._free = found, free
            self.changed.emit()

        self._bridge.tell(show)

    @Slot(str)
    def download(self, name: str) -> None:
        core = self._bridge.core
        offer = next((one for one in OFFERS if one[1] == name), None)
        if core is None or offer is None or self._loading or self._bridge.questions.number:
            return
        title, _, size = offer
        free = _free()
        if 0 <= free < size + _SPARE:
            self._note = (f"{title} needs {size:.1f} GB, and only {free:.1f} GB are free. "
                          "Make room first.")
            self.changed.emit()
            return
        self._bridge.questions.ask(Question(
            f"Download {title} to this laptop?", "Download", "Don't download",
            words=f"{name}, {size:.1f} GB, from registry.ollama.ai",
            about="Ollama's library would see the model name and your internet address. "
                  "Your chats are not sent.",
        ), lambda answer: self._begin(core, title, name) if answer else None)

    def _begin(self, core: AladdinCore, title: str, name: str) -> None:
        self._loading, self._got, self._total, self._note = name, 0, 0, ""
        self._stop.clear()
        self.changed.emit()
        self._bridge.aside(lambda: self._load(core, title, name))

    def _load(self, core: AladdinCore, title: str, name: str) -> None:
        shown = [0]

        def on_progress(got: int, total: int) -> None:
            if total and (got - shown[0] >= total / 200 or got == total):
                shown[0] = got
                self._bridge.tell(lambda: self._progress(got, total))

        def check() -> None:
            if self._stop.is_set() or self._bridge.is_closing:
                raise _Stopped

        from aladdin.desktop import beside_core

        try:
            beside_core.download_model(core, name, on_progress, check)
            note = f"{title} is on this laptop now. It is not used until you choose it."
        except _Stopped:
            note = "Stopped. The next download goes on from here."
        except Exception as error:
            note = str(error)

        def show() -> None:
            self._loading, self._note = "", self._bridge.clean(note)
            self.changed.emit()
            self.look()

        self._bridge.tell(show)

    def _progress(self, got: int, total: int) -> None:
        self._got, self._total = got, total
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        self._stop.set()


def _folder() -> Path:
    return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


def _free() -> float:
    try:
        return shutil.disk_usage(_folder().anchor).free / 1e9
    except OSError:
        return -1.0


def _size(number: int) -> str:
    return f"{number / 1e9:.1f} GB"
