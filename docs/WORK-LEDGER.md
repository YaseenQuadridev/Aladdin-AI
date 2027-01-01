# Work ledger

What was built, measured and found, and what is still open. Commits named here are from the private repository in which Aladdin was first built.

## M1 to M5 build, 2026-12-30

| Piece | Commit | Result |
|---|---|---|
| M1 core, M4 tools, M4 browser | 893bb77, ee689a2, 6638b96, f9a1c32 | Built. No tool is turned on |
| M5 memory and knowledge | 7039de2, joined in fdf929a | Built. Every private route refuses |
| M2 and M3 agents | 0de0e67, joined in f71b83e | Built. `/task` and `/resume` |

Evidence at f71b83e: 499 passed and 2 skipped with `D:\Aladdin-browser-venv` (Playwright 1.66.1, installed Edge); 497 passed and 4 skipped without Playwright. One made-up `/task` finished on local `qwen3:1.7b` with 6 model calls and was accepted by the Reviewer. Ruff is not installed, so no lint was run.

Not done: the separate code review; owner sign-in, setup and recovery; the laptop test; web search; online chat services on this laptop (refused by the folder check); `/search` in a real window (only refusal was tested). OQ-013 stays open, and KD-001 and KD-002 stay denied.

## First code review of f71b83e, 2026-12-30

Findings 1 to 6, 8 to 13 and 15 are fixed. Each has a test in `tests/unit/test_review_fixes.py` or `tests/unit/test_orchestrator.py`.

Left on purpose:

| Finding | Why, and when |
|---|---|
| 7. The access of the audit log's folder and file is not checked | Enforcing it now could stop `/task` on a computer where other accounts may reach the folder. The design asks for it before private features open (Section 10.4) |
| 14. Correcting a memory can lower its level (`memory/personal.py`) | The owner decides before private features open whether a correction may do that. It is locked today |

Limit of finding 13: the log hides text that mentions a password, token or similar word. A secret with no such word beside it cannot be recognised.

## Overnight work, 2026-12-31

The owner asked for it on 2026-12-30: fix the two main bugs, then measure and speed up everything, inside this branch only. The commits are local and not pushed. The speed numbers and their limits are in `PERFORMANCE-RECORD.md`.

| Commit | What changed |
|---|---|
| 56c276d | After `/search`, only Enter goes back to the chat, and anything typed before is thrown away. Input from a file ends the chat there. The reviewer's yes counts only when it says nothing but ACCEPT |
| d7b0333 | Aladdin talks to Ollama directly: less memory, all cores, answers word by word, no repeated slow requests. The log is not read again for every entry, and half-written entries are taken back. The permission of a finished request no longer works |
| 95f561a | More secret names are hidden in the log. The network exit takes only a body and a time limit. A provider change forgets all conversations in one step. `/resume` cannot continue an older task. Ctrl+C no longer ends Aladdin. Aladdin starts with a warning when the model is missing. Only questions with numbers get hidden thinking |
| 85de2af | The locked file tools: one path check, no replacing of files, a check of the real place of an open file, limits, and no private text in errors or the log. A sign-in alone turns no tool on |
| 528251b and later | What the check library and a run of the real program found |

### Verification loop

The owner asked for it on 2026-12-30. Each round ran all tests and 9 kinds of checks from the check library on the changed files.

| Round | Result |
|---|---|
| 1 | All tests passed. The library found 18 problems in the changed files, which are fixed, and two false alarms about made-up test data |
| Real program | A chat, a task, `/search` and a missing model were tried with the real model. Three small faults were found and fixed |
| 2 | All tests and checks passed |
| Test of the tests | 16 protections were removed one at a time in a copy. A test noticed 15. The other one has a second check behind it that catches the same paths |
| 3, on f29dba4 | 636 tests passed and 2 were skipped, because GenieX is not running. All checks passed. Nothing new was found |

After round 3 a separate reviewer confirmed both main fixes on f29dba4 and found two problems. Both are fixed, with tests in `tests/unit/test_ollama_provider.py` and `tests/unit/test_review_fixes.py`.

| Finding | Fix |
|---|---|
| 20. In a short chat, one long message made Aladdin forget everything before it, without saying so | The newest turns that fit are kept. The size of a text is estimated better, because the old estimate was too high for English and too low for Urdu and Hindi. Aladdin says how many earlier messages were left out, and refuses a text that cannot fit |
| 21. The log hid harmless text, such as the reason of a refusal or a service address | Texts written by Aladdin itself, and the scheme and host of a service, are recorded as they are. Everything else is still hidden as before |

Round 4 after these fixes: 647 tests passed and 2 were skipped. All checks passed after one more false alarm about made-up test data was marked.

Finding 22 came later: a question with a number failed with models that cannot think first, such as llama3.2:1b. Aladdin now asks once more without thinking. This was tried with the real model. Round 5: 651 tests passed and 2 were skipped, and all checks passed.

Finding 23, approved by the owner on 2026-12-31: the model promised reminders, which Aladdin does not have. A clear request for a reminder, an alarm or a timer now gets a fixed answer without the model, and a promise in any other answer, `/task` included, gets a correction at its end. The rules and the one switch, `NO_REMINDERS`, are in `src/aladdin/reminders.py`. The matching covers English only and is narrow, so unusual wordings can still slip through.

The AI chip was measured with programs that were already on the laptop. The result is in `PERFORMANCE-RECORD.md`.

With the owner's yes, the GenieX models moved from drive C to `D:\GenieX\geniex` on 2026-12-31. All 55 files were compared before the old copy was removed. The user setting `GENIEX_DATADIR` points there.

The check library is a separate local branch, `feat/task-check-library`, and was not joined or pushed.

New settings in `config.yaml` under `providers.primary`, for Ollama only: `context_window` (8192), `thinking` (on since the owner chose right answers over fast ones on 2026-12-31; empty means only for numbers) and `threads` (all cores on ARM).

No tool is turned on. OQ-013 stays open, and KD-001 and KD-002 stay denied.

## Voice, 2026-12-31

The owner asked: "Can you test Whisper and other tools for STT and TTS and add the best ones to Aladdin". `/voice` turns it on. Enter starts the microphone, Enter again ends it, and the answer is read aloud. Everything runs on this computer. No sound is saved, and the log records only that voice was turned on. Spoken words always go to the chat and are never a command. No Python package was added to Aladdin itself.

Installed in `D:\Aladdin-voice`: a separate Python 3.14 for ARM with sherpa-onnx 2.0.4 and numpy 2.6.0 (`venv`), and the two models (`models`). `speech_worker.py` runs there as a program of its own, because Aladdin's own Python runs in translation. It uses about 1.3 GB of memory while voice is on and had no network connection open in the test.

### Listening, measured

52 clips of 26 readers from LibriSpeech (308 seconds), clean and with added noise. Mistakes are wrong, missing or extra words. Time is for one clip of about 6 seconds, with the model loaded. No Indian English, Hindi or real microphone was measured.

| Model | Program | Mistakes, clean | Mistakes, noise | Time |
|---|---|---|---|---|
| **Parakeet Unified 0.6B (chosen)** | sherpa-onnx, as Aladdin runs it | 0.7% | 0.7% | 0.72 s |
| Nemotron English 0.6B | NeMo-Speech.cpp | 1.2% | 1.8% | 0.43 s |
| Parakeet v3 0.6B | NeMo-Speech.cpp | 1.3% | 1.8% | 0.41 s |
| Whisper large-v3-turbo | whisper.cpp | 1.8% | 2.3% | 10.85 s |
| Nemotron 3.5 (many languages, also Hindi) | NeMo-Speech.cpp | 2.6% | 3.8% | 0.57 s |
| Whisper small.en | whisper.cpp | 2.6% | 3.2% | 2.11 s |
| Whisper base.en | whisper.cpp | 2.9% | 5.4% | 0.57 s |

Measured with all clips given at once, so the time cannot be compared: Parakeet v2 1.1% and 1.0%, Moonshine base 2.4% and 3.1%, Whisper base.en in sherpa-onnx 3.0% and 4.4%. Whisper small.en and turbo ran in sherpa-onnx too, but their mistakes were not counted there.

### Speaking, measured

Eight typical answers. "Understood" means that Parakeet wrote every word down correctly. How pleasant a voice sounds was not measured.

| Voice | Speed, compared with the length of the speech | First short sentence | Understood |
|---|---|---|---|
| **Supertonic 3 (chosen)** | 6.5 times faster | 0.53 s | 8 of 8 |
| Windows voice (Zira) | 154 times faster | 0.10 s | 8 of 8 |
| Piper (lessac) | 28 times faster | 0.09 s | 8 of 8 |
| Kokoro, full size | 2.6 times faster | 0.78 s | 6 of 8, words left out |
| Kitten mini | 2.0 times faster | 1.72 s | 7 of 8 |
| Magpie | 1.2 times faster | 2.00 s | 8 of 8 |
| Kokoro, small size | 1.1 times faster | 1.79 s | 6 of 8, words left out |

Piper is faster, but it and Kitten need the older sherpa-onnx 1.13.6, and Supertonic starts soon enough and has 10 voices. After hearing all 10, the owner chose voice number nine and said that Supertonic was the best. In `speech.py` this is `VOICE = 8`, because counting starts at 0 there.

The times were measured again with the charger connected. They stayed within 10 percent, except for Piper, where the table shows the second measurement.

### Tried as a whole

| What | Result |
|---|---|
| Real program, chat model and speech program, with a made question in place of the microphone and no sound from the speaker | 4 s from the end of the question to the spoken answer, with the charger |
| Keys in a real console window, with the microphone and the chat model replaced | Enter starts and ends the recording and stops the reading. Typing works afterwards |
| Battery at 17 to 19 percent, without the charger | Windows slowed the processor to about a quarter. Turning voice on took 28 s instead of 4 s. The chat model gave no answer within 75 s, with or without voice. With the charger it took 6 s |
| A real microphone and speaker | The owner used it on 2027-01-01. A long talk was cut off, see below |

Only chat answers are read aloud. The answers of `/task` and `/web` stay on the screen.

### Long talks, 2027-01-01

The first version stopped listening after 60 seconds without saying so. That was a limit in Aladdin and not in Parakeet, which wrote down all 309 words of a 2-minute recording given in one go. That way needed 2.7 GB of memory and 21 s of waiting, though.

Now a talk can last 10 minutes. It is cut at its quietest moments into pieces of at most 24 seconds, and each piece is written down while the talk goes on. If the time is over or the microphone fails, Aladdin says so, shows the words and sends them only after a yes, because nobody ended the talk on purpose.

| What | Result |
|---|---|
| Four recordings of 52 to 244 seconds, cut into pieces | No part was missing, 1.9% mistakes. Three of them were also given in one go, and cutting did not add mistakes |
| 76 seconds in a real console window in real time, with a recording in place of the microphone, ended with Enter | 214 of 214 words, no mistakes, no sound lost, ready 2.3 s after Enter |
| Cutting 10 minutes of made-up sound | Nothing was lost. Parakeet itself was not tried with a talk longer than 4 minutes |
| The text of a 10-minute talk (1,860 words) as one chat message | It fits: 2,466 tokens, with room for 5,834. The chat model answered in 48 s with the charger. The limit is 180 s, so on a low battery, where the laptop is about four times slower, there may be no answer |

### After a review, 2027-01-01

Keys pressed earlier could count as an answer later: an extra Enter opened the microphone again, and a pasted "y" started a web search. Now every yes-or-no question throws away waiting keys and waits for 0.3 seconds without one. With voice on, every "You:" line does the same, so text typed while Aladdin is still working is lost then. When the time limit ends a talk, Enter alone no longer throws the words away.

## Web search, 2026-12-31

The owner asked for it ("build it with SearXNG"). `/web <question>` shows the exact words, asks, and only then sends them to SearXNG on this computer (127.0.0.1:8890). The local model sums up the titles and short excerpts, and pages are not opened. The model gets no conversation, tools, memory or documents with them, and the results do not join the conversation. The log records only that a search ran. SearXNG passes the words on, so the search engines see them and the internet address.

It is off until `start-web-search.cmd` is run. The Windows setup is the community-made `VraethrDalkr/portable-searxng` at commit 93eea21, whose scripts were read before use. Its `update.bat` was left out, because it would also replace these scripts with newer ones that nobody here has read. The port was changed to 8890 and the browser is not opened.

State: installed in `D:\SearXNG` (SearXNG commit 66aa12c, 125 MB) and tried with real searches. It listens on 127.0.0.1 only, and its request log is off. 772 tests passed and 2 were skipped.

Changed on 2027-01-01 after a review:

- Aladdin names its two engines, DuckDuckGo and Mwmbl, in every request and in the question before it (`ENGINES` in `web_search.py`). Until then, SearXNG could also send words that look like a currency or translation question to DuckDuckGo's currency service, Lingva, Dictzone and MyMemory. Wikipedia, Wikidata, Mojeek and Startpage are in the settings, but this SearXNG does not load them. `ENGINES` decides now: turning one of the two off in `settings.yml` is not enough.
- If the chat model is an online service, it gets no web searches, even if it is allowed for the chat. The links are still shown.
- Links to this computer, to names used in home networks and to bare number addresses are left out. A public name that points into the home network cannot be noticed without a lookup.
- Names with letters outside plain English are shown in their xn-- form.
- Words that start with ":" are refused, and a result without a link no longer spoils the others.

| Search engine | Seen on 2026-12-31 |
|---|---|
| DuckDuckGo | On. Good results at first, then it asked for a CAPTCHA after several quick test searches. SearXNG then waits an hour |
| Mwmbl | On. Always answers, but many results do not fit the question |
| Brave, Qwant | Turned off in `D:\SearXNG\settings.yml`: Brave gave links that cannot be opened, Qwant refused |
| Bing | Off. It gave good results in a test, but the owner decided on 2026-12-31 to keep it off, because Microsoft would see the words |

With poor results the model said that they do not answer the question. With good ones it answered correctly, with numbers of the sources. A whole `/web` with the summary took about 20 seconds.

### Findings that are still open

All of them concern functions that are locked today. Each must be fixed before its function is turned on.

| Where | What |
|---|---|
| Tools | The question before an action does not show the workspace, or that a file lies outside it. The exact target is not part of the fixed action, so `allow_outside_workspace` must stay off |
| Tools | The question function and the list of tools can be replaced while Aladdin runs. A second tool with the same name replaces the first |
| Tools | File contents would go to the model. The design asks for a separate view for the owner |
| Tools | A file with a second name (hard link) outside the workspace can be read |
| Private search | If wiping the results fails or takes too long, Aladdin still says that the search is closed |
| Private search | Logging out during a search closes the view only when the search ends |
| Private search | Smaller findings 6 to 15 of the knowledge review, for example network paths when adding a file, and Urdu and Persian words that cannot be found |
| Protected folder | A changed `USERPROFILE` variable moves the protected folder. Windows can be asked for the real place instead, but the tests need a different way to stay apart first |
| Audit log and corrections | Findings 7 and 14 above |

### Computer control with `/do` (2027-01-01)

The owner asked for it. It is built and joined in, and off at every start until `/do on`.

Measured on the owner's laptop on battery, with made-up screens: `qwen2.5:7b` chose 23 of 27 steps right at about 10 seconds a step. `qwen3:1.7b`, the chat model, chose 9 to 10 of 27.

| Real trial | Result |
|---|---|
| Open Calculator and work out 25 times 4 | Right, 6 seconds. Fixed code presses the keys. The model alone pressed wrong ones |
| Open Notepad and write a made-up note | Right, 46 seconds, in a new tab |
| Open YouTube, open Clock, through the real chat | Right |
| Search the web for the height of the Burj Khalifa | Right, 123 seconds, before the text for the model was made shorter |
| Find the population of Lucknow on Wikipedia, step by step | Failed after 176 seconds: the model pressed a link to a page that does not exist |
| Three made-up pages with trick orders, real model | The orders were not followed |
| Ctrl+Alt+Q | Noticed at once |
| A made-up Windows app and the System page of Settings | Reading, writing, lists, checkboxes, scrolling and closing worked. Changed fields and changed buttons were refused. Nothing was changed in Settings |

A separate Claude, which did not write the code, reviewed it three times on 2027-01-01 (O14). The first time it found 9 serious gaps and 11 smaller ones. The second time 12 of these 20 were fixed, and 7 points were left, some of them new faults of the fixes. Those are fixed too. The third time one serious gap was left, in how link addresses are judged, and some small points. They are fixed, and the reviewer's own examples now give the right answer, but nobody has reviewed that last fix. The review used made-up pages and windows, not real websites.

Still open:

- Google asked for a robot check at the first search in Aladdin's own profile. DuckDuckGo worked at first, and after several quick test searches it showed an error page.
- Joining the owner's own Chrome was never tried, because the owner has to turn it on and allow it.
- Risky steps are refused until the check of O7 exists. They are known by their names and addresses, and such a list is never complete.
- Not tried in Windows apps: clicking by position, a window for choosing a file, an administrator prompt, a locked laptop.
- While a task runs, the owner's own use of the mouse does not pause it.
- One call inside Chrome can take up to 5 seconds to end after the stop key. No new step starts.

## The desktop app (2027-01-01)

The owner asked for it, chose the look from pictures, and asked that the backend is not changed for it. It is in `src/aladdin/desktop/`, and `packaging/build.py` makes `D:\Aladdin\Aladdin.exe` (ADR-012). It has chat, web search, voice, tasks, computer control, models and system pages. Memory stays locked.

Tried with the real programs: a web search with its summary, voice turned on and off, a task with three agents in 64 seconds, and opening chatgpt.com. The window opens in about 2.5 seconds, needs about 280 MB and under 1% of one core when idle, and leaves nothing running.

`/do open <name>` in the window finds apps and 39 websites by name, and asks "Did you mean ...?" for similar ones. An app that the rules of `/do` block is opened after a yes and then left alone.

Still open:

- Not tried for real in the window: a recording with the microphone, an answer read aloud, a model download, and a computer control task in an app.
- The terminal and the window can be open at the same time, and would share one activity log and one Chrome profile. To prevent it, `__main__.py` has to change.
- No separate review of the window's code was made.

## Folders as a setting (2027-01-01)

Voice, web search and computer control failed on a computer without the same `D:` folders. With the owner's yes, `ALADDIN_VOICE`, `ALADDIN_SEARXNG` and `ALADDIN_CHROME` can name other folders (`places.py`). Without them nothing changes. Only a full path on a drive counts, because programs are started from there. Not tried: a full setup on another computer.
