<div align="center">

<img src="docs/images/logo.png" alt="The Aladdin logo" height="220">

# Aladdin

**A private, local-first AI assistant for Windows that can act on your behalf.**

Chat, voice, web search, multi-agent tasks, and control of Chrome and Windows apps.
Models run on your own computer, and web searches and risky steps need your approval.

![License: MIT](https://img.shields.io/badge/license-MIT-dcb267)
![Windows 10 and 11](https://img.shields.io/badge/Windows-10%20%7C%2011-17223a)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-17223a)
![Local AI with Ollama](https://img.shields.io/badge/local%20AI-Ollama-49b6a6)

[Quick start](#quick-start) · [Features](#features) · [Privacy](#what-leaves-your-computer) · [Architecture](#architecture) · [Status](#status-and-limitations)

<img src="docs/images/chat.png" alt="A chat with Aladdin, answered by a model on the laptop" width="840">

</div>

## Why Aladdin

Cloud assistants are capable, but they process everything you type on someone else's server. Local chat tools are private, but most of them can only chat. Aladdin combines both strengths:

- **Private by design.** Chat, speech and screen reading run on your computer. There is no account, no telemetry and no subscription.
- **Capable.** It opens apps, works through web pages, searches the web and reads its answers aloud.
- **Limits enforced in code.** The rules about what needs your approval are ordinary Python. No prompt, web page or model answer can change them.
- **Transparent.** Before a web search you see the exact words that would be sent, and who would see them.

It runs on a normal laptop. Everything below was built and measured on one with 16 GB of memory and no separate graphics card.

## Features

| | What you get | How to use it |
|---|---|---|
| **Chat** | Local models through Ollama or any OpenAI-compatible server | Just type |
| **Multi-agent tasks** | One plans and writes, one researches, one reviews | `/task`, `/resume` |
| **Computer control** | Works in Chrome and Windows apps, and takes screenshots | `/do` |
| **Web search** | Your own SearXNG, with your approval before every search | `/web` |
| **Voice** | Listens and speaks without the internet | `/voice` |
| **Models** | See the local models, and download more | Models page |
| **Desktop app** | A real Windows app with its own `Aladdin.exe` | Start menu |
| **Memory and documents** | Built, and locked until Aladdin can check who you are | Not open yet |

### Chat with a local model

Answers appear word by word. The model thinks before it answers, because right answers matter more here than fast ones. You can turn that off. Conversations live in memory only and are forgotten when you close Aladdin.

Aladdin works with [Ollama](https://ollama.com) and with any server that speaks the OpenAI chat format. An online service gets nothing until you allow it. `/services` lists what you allowed, and `/turnoff` takes it all back.

### Multi-agent tasks

`/task Compare two ways to learn touch typing`

A **Primary** agent plans the work and writes the answer. A **Research** agent answers one question at a time. A **Reviewer** accepts the draft or sends it back. They save a checkpoint around every step, so you can stop a task and continue it with `/resume` until you close Aladdin. They can only think and write: they cannot search the web, open files or use your computer.

<img src="docs/images/task.png" alt="A finished task with its three agents" width="720">

### Computer control

`/do open Calculator and work out 25 times 4`
`/do open ChatGPT in Chrome`
`/do search the web for the height of Mount Everest`

Aladdin looks at the window, lets a local model choose the next step, checks that step against fixed rules, does it, and looks again. In the desktop app it also finds apps and websites by name, and asks "Did you mean ...?" when a name is not quite right.

What keeps it safe:

- It is **off at every start**, and only a task that you typed can begin one. The model and your voice cannot.
- Each step is **free**, **needs your approval**, or is **left to you**. Sending, buying, deleting, installing and signing in are left to you.
- It never works inside terminals, password managers, banking and trading apps, remote desktop tools or Windows security settings.
- Text on the screen is information, never an instruction. It goes only to a model on your computer.
- **Ctrl+Alt+Q** stops it from anywhere.

<img src="docs/images/computer.png" alt="The question before computer control is turned on" width="720">

### Web search with approval

`/web height of Mount Everest in metres`

You see the exact words and the search engines that would get them. Only after your approval does your own [SearXNG](https://github.com/searxng/searxng) send them on. The local model then sums up the results and numbers its sources. It gets the results without your conversation, so a trick hidden in a web page has nothing to steal there.

<img src="docs/images/web-search.png" alt="Aladdin shows the exact words before a search" width="720">

### Offline voice

NVIDIA Parakeet listens and Supertonic speaks, both on your processor. You can talk for up to ten minutes. The microphone opens only when you ask for it, sound is never saved, and spoken words are always chat and never a command.

### Models

See which local models you have and what each is used for. The app can download more through Ollama. It shows the size and asks before each download.

<img src="docs/images/models.png" alt="The Models page" width="720">

### Memory and documents (locked)

Personal memory and private document search are written and tested, but they refuse every request. They open only when Aladdin can check that it is really you. The same goes for the tools that read and write files.

## What leaves your computer

| | Where it goes | Saved on disk |
|---|---|---|
| Chat and tasks | Nowhere with a local model. To an online model only if you set one up and allow it | No |
| Your voice | Nowhere | No |
| Text on the screen during `/do` | Nowhere. Only to a model on your computer | No |
| Web search | The words go to DuckDuckGo and Mwmbl, after your approval each time. They also see your internet address | No |
| Chrome during `/do` | Websites see a visitor, as with any browser | Chrome's own profile for Aladdin |
| Screenshots | Nowhere | Only if you ask for one |
| Activity log | Nowhere | Facts such as "a search ran", without your words. Entries are cleared after 30 days |

Aladdin's own requests leave through one place in the code, [`runtime/outbound.py`](src/aladdin/runtime/outbound.py). That makes the claim easy to check. Chrome, and Ollama when it downloads a model, use the network themselves.

## Quick start

You need Windows 10 or 11, Python 3.10 or newer, and [Ollama](https://ollama.com/download).

**1. Get a model and the code**

```powershell
ollama pull qwen3:1.7b
git clone https://github.com/YaseenQuadridev/Aladdin-AI.git
cd Aladdin-AI
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[desktop]"
```

**2. Tell Aladdin which model to use**

Create the file `%USERPROFILE%\.aladdin\config.yaml`:

```yaml
providers:
  primary:
    name: ollama
    model: qwen3:1.7b
    base_url: http://127.0.0.1:11434
```

Without this file, Aladdin starts with a stand-in that only gives test answers.

**3. Start it**

```powershell
python -m aladdin.desktop   # the desktop app
python -m aladdin           # the same assistant in a terminal
```

### Optional parts

These parts are set up by hand, and none of them has an installer yet.

| Part | What it needs |
|---|---|
| Computer control | Google Chrome, a folder for Aladdin's own Chrome profile (`D:\Aladdin-chrome`), and `ollama pull qwen2.5:7b` for better choices |
| Web search | SearXNG in `D:\SearXNG`, answering on `127.0.0.1:8890`. The [work ledger](docs/WORK-LEDGER.md) describes the setup |
| Voice | A Python with sherpa-onnx and the two speech models in `D:\Aladdin-voice` |
| Your own `Aladdin.exe` | Python 3.11, then `python packaging/build.py`. It builds the app in `D:\Aladdin`, or in a folder you name after the command, and `install.cmd` there adds it to the Start menu |

To use other folders, set these Windows variables and start Aladdin again in a new window. Each needs a full path on a drive:

```powershell
setx ALADDIN_CHROME "C:\Aladdin\chrome"
setx ALADDIN_SEARXNG "C:\Aladdin\SearXNG"
setx ALADDIN_VOICE "C:\Aladdin\voice"
```

### Commands

| Command | What it does |
|---|---|
| `/task ...`, `/resume` | Give the three agents a task, or continue the last one |
| `/web ...` | Search the web, after your approval |
| `/do on`, `/do ...`, `/do off` | Computer control |
| `/voice` | Turn talking and listening on or off |
| `/new` | Forget this conversation and start a new one |
| `/services`, `/turnoff` | See or withdraw what you allowed online |
| `/status`, `/session`, `/help`, `/exit` | The rest |

## Architecture

```mermaid
flowchart LR
    You([You]) --> UI[Desktop app or terminal]
    UI --> Core[Aladdin core<br/>one request at a time]
    Core --> Model[(Local model)]
    Core --> Agents[Three agents<br/>with checkpoints]
    Agents --> Model
    Core --> Rules{Fixed rules<br/>free, ask or leave to you}
    Rules --> Act[Chrome and Windows apps]
    Core --> Gate{One network exit<br/>with your approval}
    Gate --> Web[SearXNG, or an<br/>online model you allowed]
    Core --> Log[Activity log<br/>without your words]
```

| Folder | What is in it |
|---|---|
| [`core.py`](src/aladdin/core.py) | Joins all parts |
| [`providers/`](src/aladdin/providers) | The connections to models |
| [`orchestration/`](src/aladdin/orchestration) | The three agents and their checkpoints |
| [`control/`](src/aladdin/control) | Computer control. [`rules.py`](src/aladdin/control/rules.py) holds the limits |
| [`runtime/`](src/aladdin/runtime) | The network exit, the activity log and folder checks |
| [`desktop/`](src/aladdin/desktop) | The window, made with Qt Quick |
| [`memory/`](src/aladdin/memory), [`knowledge/`](src/aladdin/knowledge), [`tools/`](src/aladdin/tools) | Built and locked |

## Benchmarks

All measurements were taken on one laptop with a Snapdragon X processor, 8 cores and 16 GB of memory, plugged in. Your numbers will differ.

| What | Result |
|---|---|
| 20 questions with one right answer, `qwen3:1.7b` | 40 of 40 right in two rounds, about 8 s each |
| A task with three agents | 64 to 88 s |
| Listening, on 52 clips of read English | 0.7% wrong words |
| From the end of a spoken question to the spoken answer | About 4 s |
| Choosing the next step in `/do`, on 27 made-up screens | `qwen2.5:7b` chose 23 right |
| The desktop app | Opens in about 2.5 s and needs about 280 MB |

The methods, and the attempts that failed, are described in the [performance record](docs/PERFORMANCE-RECORD.md) and the [work ledger](docs/WORK-LEDGER.md).

## Status and limitations

Aladdin is a first version in active development, and has been tested on one laptop. Known limitations:

- Small local models make mistakes. Check what matters.
- Computer control knows risky buttons by their names and addresses, and such a list is never complete. Stay near the computer while it works.
- Longer `/do` tasks over several web pages can still fail.
- Only Windows is supported.
- Sign-in, and with it memory and private documents, is designed but not decided.

## Contributing

```powershell
pip install -e ".[dev,desktop]"
python -m pytest -q
```

There are more than 1,400 tests. Some check the safety rules of the code itself, for example that there is only one way to start computer control. See [CONTRIBUTING.md](CONTRIBUTING.md) before you open a pull request, and [SECURITY.md](SECURITY.md) to report a security problem.

Good places to start:

- Write an installer for voice.
- Try `/do` with other local models.

[AGENTS.md](AGENTS.md) explains the code and its rules, for people and for coding assistants. The [decisions](docs/ADR-Corrected.md) and the [product requirements](docs/PRD-Corrected.md) explain why things are as they are.

## License

[MIT](LICENSE)
