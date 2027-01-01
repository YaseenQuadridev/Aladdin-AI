# Notes for coding assistants

Aladdin is a personal AI assistant for Windows that works on the owner's own computer first. It is a Python program (3.10 or newer) with a text chat. V1 is still being built.

This file is for assistants that change the code. Aladdin never loads it. Aladdin's own instructions come from `src/aladdin/personality/`.

## What is locked

Do not open any of these without the owner's clear yes. Code for a feature may exist while the feature stays off.

- **OQ-013** (how the owner proves who they are) is open. Until it is decided, private memory, private documents and tools that need the owner's identity refuse every request.
- **KD-001** (reading private documents) and **KD-002** (sending private passages to online AI) are denied.
- **Tools** are all off: `ENABLED_BY_OWNER` in `tools/permissions.py` is empty.
- **Chat history** is never written to disk (D-001).
- **The old database**, `%USERPROFILE%\.aladdin\aladdin.db`, is never opened, not even to look.
- **Network:** Aladdin's own requests go only through `OutboundGate` in `runtime/outbound.py`. Do not import a network library anywhere else.
- **No new packages and no online services.** The first exception, approved by the owner on 2026-12-31: `/web` through SearXNG on this computer. Only a typed `/web` searches, after the exact words are shown and the owner says yes. It is not a tool, and the model must never be able to start it. Searches are never saved.
- **Voice** is the second exception, asked for by the owner on 2026-12-31: `/voice` listens and speaks with programs on this computer only. The microphone opens only after the owner turns voice on and presses Enter. Spoken words are chat, never a command. Sound is never saved or sent. The old `voice/` folder stays off. Its Google speech code was removed on 2027-01-01.
- **Computer control** is the third exception, asked for by the owner on 2027-01-01: `/do` works in Chrome and in Windows apps, and can take screenshots. It is off at every start, until the owner types `/do on`. Only a typed `/do` starts a task, never the model and never voice. It is not a tool. What is on the screen goes only to a model on this computer. Chrome is a second way to the network beside `OutboundGate`: the owner accepts that Chrome, the search sites and the websites see what Aladdin does there. Sending, buying, deleting, installing, signing in and security settings stay with the owner, because O7 asks for a check that does not exist yet. The rules are in `control/rules.py`, in code, and no text from a screen may change them. A separate Claude reviewed it on 2027-01-01 (O14). See `WORK-LEDGER.md` for what is still open.
- **The desktop window** is the fourth exception, asked for by the owner on 2027-01-01 (ADR-012 in `ADR-Corrected.md`). PySide6-Essentials and shiboken6 are allowed, in `D:\Aladdin-desktop-venv` only. The window may start `/do`, but only from typed text and with the same questions. A button may open the microphone. It may ask Ollama to download a model, after a yes for each download. Settings are shown, not changed. The owner does not want the backend changed for the window, so what it needs beside the core is in `desktop/beside_core.py`. The window must run as `python.exe` or `pythonw.exe`: the rules of `/do` block these, so a task cannot press Yes in it. The owner asked on 2027-01-01 that `/do open <app>` in the window finds any app and asks "Did you mean ...?". So `desktop/open_app.py` may start an app that `rules.py` blocks, such as Hermes, after a yes for it. It never works inside it, and programs that protect or set up Windows stay refused.

Use only made-up data in tests. Do not weaken or skip a test to make it pass.

## Which documents count

The documents are in `docs/`. Inside them, files are named without the folder. Some name older reports that are not part of this repository.

- `WORK-LEDGER.md` gives the present state. Read it first.
- Where a file has a `-Corrected.md` version (PRD, Engineering-Specification, ADR, Test-Specification), that version wins.
- One part is outdated: `Engineering-Specification-Corrected.md` says V1 has no multi-agent system, but `/task` uses three agents.
- `PERFORMANCE-RECORD.md` holds speed measurements.

## Map of `src/aladdin`

- `__main__.py`: the text chat and its commands. `core.py`: joins all parts and builds each prompt.
- `config.py`, `models.py`, `session.py`, `task_models.py`: settings, data types, and chats kept in memory only.
- `personality/`: Aladdin's character and chat instructions. `providers/`: the model connections (Ollama, other local servers, a mock for tests).
- `orchestration/`: `/task` with its three agents and checkpoints, and the check for risky requests.
- `runtime/`: one request at a time, the network exit, the audit log, folder checks.
- `memory/`, `knowledge/`, `tools/`, `browser/`: built, but locked as described above.
- `web_search.py`: `/web`. SearXNG lives in `D:\SearXNG`, and `start-web-search.cmd` and `stop-web-search.cmd` turn it on and off.
- `places.py`: the folders of SearXNG, the voice and Aladdin's Chrome. The `D:` folders named here are the defaults. `ALADDIN_SEARXNG`, `ALADDIN_VOICE` and `ALADDIN_CHROME` change them, as the owner agreed on 2027-01-01.
- `control/`: `/do`. `agent.py` plans the steps, `rules.py` decides what needs a yes, `chrome.py` and `windows.py` (with `windows_worker.cs`) act, `screen.py` takes and reads pictures, `stop_key.py` is Ctrl+Alt+Q. The steps are chosen by `qwen2.5:7b` (`control.model` in the settings). Aladdin's own Chrome profile is in `D:\Aladdin-chrome\profile`.
- `talk.py`, `speech.py`, `speech_worker.py`, `sound.py`: `/voice`. The models and their own Python live in `D:\Aladdin-voice`.
- `desktop/`: the window, started with `python -m aladdin.desktop`. `bridge.py` stands between the screens in `qml/` and the core, `beside_core.py` has what the core does not offer, and `only_one.py` lets one window be open at a time. The terminal does not look at that, so do not use both at once. `packaging/build.py` makes the app in `D:\Aladdin` with `Aladdin.exe`, and `install.cmd` there adds the Start menu entry.
- `voice/`: older voice code that nothing uses, without speech recognition. `frontend/`: a web page that no Python code uses.

## Run the tests

In PowerShell, from this folder. The Python named here is on the owner's laptop and has the packages. Elsewhere, use any Python 3.11 with the packages from `pyproject.toml`:

```powershell
$env:PYTHONPATH = "src"; & "D:\Aladdin-browser-venv\Scripts\python.exe" -m pytest -q
```

`PYTHONPATH` matters: without it, Python may load an installed copy of Aladdin from another folder. Two tests are skipped when GenieX is not running, and two more when Playwright is not installed. The tests of the window are skipped without PySide6, so run `tests/unit/test_desktop_*.py` with `D:\Aladdin-desktop-venv\Scripts\python.exe`.

## Run every check

`check-aladdin.cmd`, or `python check.py` with the Python above, runs lint (ruff), types (mypy), the owner's library of fixed checks if it is on this computer, and all tests. The same files always give the same result. `--quick` leaves out the tests.

- ruff and mypy live in `D:\Aladdin-lint-venv`, apart from the packages of Aladdin.
- `check-limits.json` counts the findings that old files had on 2027-01-01. One more is a failure. The control code has no limit, so every finding there is a failure. Do not raise a limit to make a check pass.
- `tests/unit/test_control_locks.py` checks the code of `/do` itself: one way to start it, no action without a record and a judgement, no network except Chrome, and risky words in many shapes.

## Git

- Other sessions may be working in this folder. Look at `git status` first and leave changes that are not yours alone.
- Commit only your own files, by name: `git commit -m "..." -- <files>`. Never use `git add -A`, and do not stash, reset or amend here.
- Do not push to `main`, merge into it, or force push without the owner's yes.
