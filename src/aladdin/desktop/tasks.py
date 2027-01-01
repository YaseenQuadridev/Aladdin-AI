"""``/task`` and ``/resume`` in the window: three agents, what they have done, and the answer."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

if TYPE_CHECKING:
    from aladdin.core import AladdinCore
    from aladdin.desktop.beside_core import Progress
    from aladdin.desktop.bridge import Bridge

_COUNT = ("First", "Second", "Third", "Fourth", "Fifth")
_NOW = {
    "start": ("Getting ready", "Primary"), "plan": ("Planning the work", "Primary"),
    "research": ("Writing a note", "Research"), "draft": ("Writing the draft", "Primary"),
    "check": ("Writing the draft", "Primary"), "review": ("Reading the draft", "Reviewer"),
}
_REASONS = {
    "model_unavailable": "The model did not answer.",
    "model_error": "The model gave an error.",
    "time_limit": "The time limit was reached.",
    "model_call_limit": "The limit for model calls was reached.",
    "too_long_for_model": "The text became too long for the model.",
    "corrections_used_up": "The reviewer still wanted changes after the last correction.",
    "review_unclear": "The reviewer gave no clear answer.",
    "no_answer": "The model wrote no answer.",
    "answer_cut_off": "The answer was too long and was cut off.",
}


class Tasks(QObject):
    changed = Signal()

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(bridge)
        self._bridge = bridge
        self._title = ""
        self._state = ""
        self._answer = ""
        self._note = ""
        self._steps: list[dict[str, str]] = []
        self._last: Progress | None = None
        self._seconds = 0.0
        self._since = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(300)
        self._clock.timeout.connect(self._look)

    @Property(str, notify=changed)
    def title(self) -> str:
        return self._title

    @Property(str, notify=changed)
    def state(self) -> str:
        """Empty, ``working``, ``paused``, ``done`` or ``ended`` without an accepted answer."""
        return self._state

    @Property(str, notify=changed)
    def answer(self) -> str:
        return self._answer

    @Property(str, notify=changed)
    def note(self) -> str:
        return self._note

    @Property("QVariantList", notify=changed)
    def steps(self) -> list[dict[str, str]]:
        return list(self._steps)

    @Property(str, notify=changed)
    def now(self) -> str:
        return _NOW.get(self._last.step, ("", ""))[0] if self._last else "Getting ready"

    @Property(int, notify=changed)
    def seconds(self) -> int:
        return int(self._seconds + (time.monotonic() - self._since if self._clock.isActive()
                                    else 0))

    @Property(str, notify=changed)
    def counts(self) -> str:
        if self._last is None:
            return ""
        fixes = self._last.corrections
        return (f"{self._last.model_calls} of at most {self._last.max_model_calls} model calls "
                f"used. " + ("No corrections so far." if not fixes else
                             "1 correction." if fixes == 1 else f"{fixes} corrections."))

    @Property("QVariantList", notify=changed)
    def agents(self) -> list[dict[str, Any]]:
        """``part`` is ``working``, ``done`` or ``waiting``."""
        last = self._last
        step = last.step if last else "start"
        active = _NOW.get(step, ("", ""))[1] if self._state == "working" else ""
        notes, over = last.notes if last else 0, self._state in ("done", "ended")
        written = bool(last and last.has_draft) or self._state == "done"
        finished_notes = sum(one["agent"] == "Research" for one in self._steps)
        texts = {
            "Primary": "Finished" if over else "The draft is written" if written
            else "The plan is ready" if last and step not in ("start", "plan") else "Waiting",
            "Research": ("1 note finished" if finished_notes == 1
                         else f"{finished_notes} notes finished") if finished_notes
            else "Not needed" if step in ("draft", "check", "review", "end") else "Waiting",
            "Reviewer": "Accepted the draft" if self._state == "done"
            else "Did not accept it" if self._state == "ended" and written
            else "Waiting for the draft",
        }
        done = {
            "Primary": over or written, "Research": finished_notes > 0 and active != "Research"
            and (notes > 0 or over or written), "Reviewer": self._state == "done",
        }
        return [
            {"name": name, "about": about,
             "now": _NOW[step][0] if active == name else texts[name],
             "part": "working" if active == name else "done" if done[name] else "waiting"}
            for name, about in (("Primary", "Plans the work and writes the answer"),
                                ("Research", "Answers one question at a time"),
                                ("Reviewer", "Accepts the draft or sends it back"))
        ]

    def start(self, core: AladdinCore, text: str) -> None:
        self._title = text
        self._steps, self._last, self._seconds = [], None, 0.0
        self._go(core, lambda: core.run_task(text))

    @Slot()
    def resume(self) -> None:
        core = self._bridge.core
        if core is None or self._bridge.phase or self._bridge.questions.number:
            return
        if not core.has_task or self._state != "paused":
            self._note = "There is no task to continue."
            self.changed.emit()
            return
        self._go(core, core.resume_task)

    @Slot()
    def clear(self) -> None:
        """Back to an empty page for the next task."""
        if self._state != "working":
            self.forget()

    def forget(self) -> None:
        self._title = self._state = self._answer = self._note = ""
        self._steps, self._last, self._seconds = [], None, 0.0
        self.changed.emit()

    def _go(self, core: AladdinCore, run: Any) -> None:
        self._answer = self._note = ""
        self._state = "working"
        self._since = time.monotonic()
        self._clock.start()
        self._bridge.begin("task", "working")
        self.changed.emit()
        self._bridge.beside(lambda: self._run(core, run))

    def _run(self, core: AladdinCore, run: Any) -> None:
        from aladdin.runtime import ConsentRequired, RequestCancelled

        answer = ""
        needed = None
        try:
            result = run()
        except RequestCancelled:
            state = "paused" if core.has_task else ""
            note = "Stopped. Continue starts again at the last finished step."
        except ConsentRequired as error:
            state, note, needed = "ended", str(error), error.service
        except Exception as error:
            state, note = "ended", f"Error: {error}"
        else:
            reason = _REASONS.get(result.reason, "")
            if result.paused:
                state, note = "paused", f"{reason} You can continue the task.".strip()
            elif result.answer is not None:
                state, answer = "done", result.answer
                note = "Nothing in this answer was checked against a source."
            elif result.draft:
                state, answer = "ended", result.draft
                note = f"{reason} The reviewer did not accept this draft.".strip()
            else:
                state, note = "ended", f"{reason} The task ended without an answer.".strip()

        def show() -> None:
            self._look()
            self._clock.stop()
            self._seconds += time.monotonic() - self._since
            self._state, self._answer, self._note = state, self._bridge.clean(answer), note
            self._bridge.begin("", "")
            self.changed.emit()
            if not state:  # stopped before it began, so there is nothing to continue
                text = self._title
                self.forget()
                self._bridge.give_back("task", text, "")
            if needed is not None:
                self._bridge.ask_to_allow(core, needed)
            self._bridge.attention()

        self._bridge.tell(show)

    def _look(self) -> None:
        """Turn what changed since the last look into finished steps."""
        from aladdin.desktop.beside_core import task_progress

        core = self._bridge.core
        now = task_progress(core) if core is not None else None
        if now is None:
            return
        was, self._last = self._last, now
        step, before = now.step, was.step if was else "start"

        def add(text: str, agent: str) -> None:
            self._steps.append({"text": text, "agent": agent})

        if before in ("start", "plan") and step not in ("start", "plan"):
            add("Planned the work", "Primary")
        for number in range(was.notes if was else 0, now.notes):
            add(f"{_COUNT[number] if number < len(_COUNT) else 'Next'} note finished", "Research")
        if before in ("draft", "check", "research", "plan") and step == "review":
            add("Wrote the draft", "Primary")
        if was and now.corrections > was.corrections:
            add(*(("Sent the draft back with comments", "Reviewer") if before == "review"
                  else ("The draft was not usable", "Primary")))
        if before != "end" and step == "end" and now.state == "completed":
            add("Accepted the draft", "Reviewer")
        self.changed.emit()
