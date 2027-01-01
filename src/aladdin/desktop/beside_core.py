"""What the window needs beside the core. The files of the core stay as they are (owner's rule).

Two of these read private parts of the core, because it has no public name for them. They change
nothing there. The network is still used only through the core's ``OutboundGate``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from aladdin import speech, web_search
from aladdin.places import place
from aladdin.providers import OllamaProvider, ProviderError
from aladdin.runtime.outbound import HTTPError, OutboundGate
from aladdin.talk import Talk, TalkError

if TYPE_CHECKING:
    from aladdin.core import AladdinCore

SEARXNG = place("ALADDIN_SEARXNG", "D:/SearXNG")  # as in the owner's two files
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def when_cancelled(core: AladdinCore, step: Callable[[], object]) -> None:
    """Run ``step`` at every cancel, such as to close a question that nobody needs now."""
    core._guard.on_revoke(step)


# --- Tasks ---


@dataclass(frozen=True)
class Progress:
    """What can be shown while a task runs. It holds no text of the task."""

    step: str
    state: str
    notes: int  # finished by the research agent
    has_draft: bool
    model_calls: int
    max_model_calls: int
    corrections: int


def task_progress(core: AladdinCore) -> Progress | None:
    tasks = core._tasks
    with tasks._lock:
        work = tasks._tasks.get(core._last_task or "")
    if work is None:
        return None
    return Progress(
        work.step.value, work.state.value, len(work.findings), bool(work.draft),
        work.model_calls, tasks._limits.max_model_calls, work.corrections,
    )


# --- Models ---


def _ollama(core: AladdinCore) -> OllamaProvider | None:
    main = core.provider
    return main if isinstance(main, OllamaProvider) and not main.online_service() else None


def _address(core: AladdinCore) -> str:
    return str(core.config.providers.primary.base_url or "http://127.0.0.1:11434").rstrip("/")


def installed_models(core: AladdinCore) -> list[tuple[str, int]]:
    """Every model on this computer, with its size in bytes. Empty if Ollama is silent."""
    if _ollama(core) is None:
        return []
    try:
        answer = core.gate.client_for("ollama", timeout=5.0).get(f"{_address(core)}/api/tags")
        return [(str(one["name"]), int(one["size"])) for one in answer.json()["models"] or []]
    except Exception:
        return []


def download_model(
    core: AladdinCore, name: str, on_progress: Callable[[int, int], None],
    check: Callable[[], None],
) -> None:
    """Ollama gets one model from its own library, after a yes for it. Only the name is sent.

    ``check`` is called again and again, and raises to stop. Ollama keeps what is already there.
    """
    if _ollama(core) is None:
        raise ProviderError("Only Ollama on this computer can download models.", "ollama")
    number = core.audit.record("about_to", action="download_model", model=name)
    result = "failed"
    try:
        _pull(core.gate, _address(core), name, on_progress, check)
        result = "done"
    finally:
        core.audit.record("outcome", about=number, result=result)


def _pull(
    gate: OutboundGate, address: str, name: str, on_progress: Callable[[int, int], None],
    check: Callable[[], None],
) -> None:
    sizes: dict[str, tuple[int, int]] = {}
    done = False
    try:
        with gate.client_for("ollama", name, timeout=120.0).stream(
            "POST", f"{address}/api/pull", json={"model": name}
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                check()
                if not line.strip():
                    continue
                news = json.loads(line)
                if news.get("error"):
                    raise ProviderError(f"Ollama could not download it: {news['error']}", "ollama")
                done = news.get("status") == "success"
                if news.get("total"):
                    sizes[str(news.get("digest"))] = (
                        int(news.get("completed") or 0), int(news["total"]))
                    on_progress(*(sum(part) for part in zip(*sizes.values(), strict=True)))
    except (HTTPError, ValueError) as error:
        raise ProviderError(
            "The download stopped. Is Ollama running, and the internet on?", "ollama") from error
    if not done:
        raise ProviderError("The download ended too early.", "ollama")


# --- Web search ---


def search_is_on(gate: OutboundGate) -> bool:
    """Whether the search program answers. Sends no words, and nothing leaves this computer."""
    try:
        address = f"{web_search.ADDRESS}/healthz"
        return bool(gate.client_for("searxng", timeout=1.0).get(address).status_code == 200)
    except HTTPError:
        return False


def switch_search(gate: OutboundGate, on: bool) -> bool:
    """Start or stop the search program, as the owner's two files do. Returns whether it is on."""
    file = SEARXNG / ("start.bat" if on else "stop.bat")
    if not (SEARXNG / "searxng").is_dir() or not file.is_file():
        raise web_search.WebSearchError(f"SearXNG is not installed. It belongs in {SEARXNG}.")
    try:
        subprocess.run(  # a fixed file, and no words from anybody
            [str(Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")),
             "/d", "/c", str(file)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW, timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise web_search.WebSearchError(
            "The search program could not be started or stopped.") from error
    return search_is_on(gate)


# --- Voice ---


class WindowTalk(Talk):
    """The voice of the terminal, ended by a button instead of Enter."""

    def __init__(self, stop: Callable[[], bool]) -> None:
        super().__init__()
        self._stop = stop

    def turn_on(self) -> None:
        # The same program as in the terminal, by the Python that opens no black window.
        python = speech.FOLDER / "venv" / "Scripts" / "pythonw.exe"
        models = speech.FOLDER / "models"
        if not (python.is_file() and (models / "listen").is_dir()):
            raise TalkError(f"Voice is not installed. It belongs in {speech.FOLDER}.")
        try:
            self._speech = speech.Speech(
                [str(python), "-I", str(speech._WORKER), str(models), str(speech.VOICE)])
        except speech.SpeechError as error:
            raise TalkError(str(error)) from error

    def listen(self, ready: Callable[[], None]) -> speech.Heard:
        ready()
        heard: speech.Heard = self._try(lambda program: speech.hear(program, self._stop))
        if heard.seconds >= speech.SHORTEST and heard.loudest < 150:  # as in ``Talk.listen``
            raise TalkError("The microphone gave only silence. Check that it is not muted.")
        return heard

    def say(self, answer: str) -> bool:
        return bool(self._try(lambda program: speech.say(program, answer, self._stop)))


# --- Computer control ---


def window_is_off_limits() -> bool:
    """Whether the rules of ``/do`` keep it out of this window. Else it could press Yes itself.

    They block ``python.exe`` and ``pythonw.exe``, and Aladdin.exe starts the window with one.
    """
    from aladdin.control.rules import blocked_program

    return bool(blocked_program([Path(sys.executable).name]))
