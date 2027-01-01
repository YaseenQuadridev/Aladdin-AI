# Contributing to Aladdin

Thank you for your interest. This page explains how to set up the project, what a change needs, and which limits it must respect.

## Set up

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev,desktop]"
python -m pytest -q
```

[AGENTS.md](AGENTS.md) has a map of the code. Folders on drive `D:` that it names belong to the owner's computer.

## Before you open a pull request

- Open an issue first for a new feature or a larger change.
- Keep each pull request to one topic.
- Add a test for every change in behaviour, and run all tests.
- Run `ruff check` and `mypy src` on what you changed.
- Describe what you tried for real and what you did not.

## Limits that every change must respect

- No new network access outside `runtime/outbound.py`.
- No new package or online service without an agreement in an issue.
- The model, a web page or a voice recording must never be able to start a web search or computer control.
- Conversations are not written to disk, and the activity log holds no text from the user.
- Memory, private documents and tools stay locked until sign-in is decided.
- Tests use made-up data only. Do not weaken or skip a test to make it pass.
