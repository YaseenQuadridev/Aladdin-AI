"""
Aladdin AI - Main entry point.

This module provides the CLI entry point for the Aladdin application.
"""

from __future__ import annotations

import sys

from aladdin.control import ControlError, stop_key
from aladdin.core import create_core
from aladdin.knowledge.results_view import clean
from aladdin.knowledge.search_screen import has_extra_text, is_search_command
from aladdin.models import ModelResponse
from aladdin.providers import MockProvider, ProviderStatus
from aladdin.runtime import AuditError, ConsentRequired, RequestCancelled, Service
from aladdin.sound import MAX_SECONDS, SoundError
from aladdin.talk import Talk, TalkError, forget_earlier_keys
from aladdin.web_search import ENGINES, WebSearchError, words_to_send


def _show(text: str) -> None:
    """Print text from a model or a service without anything that controls the window."""
    print(clean(text))


def _confirm_callback(tool_name: str, description: str, arguments: dict) -> bool:
    """CLI confirmation callback for CONFIRM/DANGEROUS tools."""
    print(f"\n⚠️  Confirmation required for tool: {tool_name}")
    print(f"   Description: {description}")
    print(f"   Arguments: {arguments}")
    forget_earlier_keys()
    while True:
        try:
            choice = input("   Proceed? (y/n): ").strip().lower()
            if choice in ("y", "yes"):
                return True
            elif choice in ("n", "no"):
                return False
            else:
                print("   Please enter 'y' or 'n'")
        except (EOFError, KeyboardInterrupt):
            return False


def _ask_to_allow(core, service: Service) -> None:
    """Consent for one online chat service (decision O16). The default is no."""
    store = core.gate.consent
    problem = store.problem(create=True) if store else "consent cannot be stored"
    if problem:
        print(f"Online services cannot be allowed yet: {problem}.")
        return
    print(f"Service: {service.name}")
    print(f"Address: {service.address}")
    print("Everything you type in this chat would be sent there.")
    if _yes("Allow this service? (y/N): "):
        try:
            core.allow_service(service)
        except (AuditError, OSError) as error:
            print(f"Not allowed, because it could not be saved: {error}")
            return
        print("Allowed. Send your message again. Turn it off with /turnoff.")


def _run_task(core, line: str) -> None:
    text = line[len("/task"):].strip() if line != "/resume" else ""
    if line != "/resume" and not text:
        print("Type the task after /task.")
        return
    print("Working. This can take several minutes on this computer.")
    try:
        result = core.resume_task() if line == "/resume" else core.run_task(text)
    except ConsentRequired as error:
        print(error)
        _ask_to_allow(core, error.service)
        return
    except (KeyboardInterrupt, RequestCancelled):
        core.cancel()
        more = " Type /resume to continue the task." if core.has_task else ""
        print(f"\nStopped.{more}")
        return
    except Exception as error:
        _show(f"Error: {error}")
        return
    if result.paused:
        print(f"Paused ({result.reason}). Type /resume to continue.")
    elif result.answer is not None:
        _show(f"Aladdin: {result.answer}")
        print("Nothing in this answer was checked against a source.")
    elif result.draft:
        _show(f"The reviewer did not accept this draft:\n{result.draft}")
    else:
        print(f"The task ended without an answer ({result.reason}).")


def _run_web(core, line: str) -> None:
    """Show the exact words, ask, search, and show the links and a short answer."""
    try:
        words = words_to_send(line[len("/web"):])
        print(f"These exact words would be sent to search engines: {words}")
        print(f"{' and '.join(ENGINES.values())} would see the words and your internet address.")
        if not _yes("Search the web? (y/N): "):
            print("Nothing was sent.")
            return
        print("Searching...", flush=True)
        found = core.search_web(words)
    except WebSearchError as error:
        print(error)
        return
    except RequestCancelled:
        print("Stopped.")
        return
    results = found.results
    if found.silent:
        _show(f"These search engines gave no answer: {', '.join(found.silent)}.")
    if not results:
        print("No results were found.")
        return
    for number, result in enumerate(results, 1):
        _show(f"[{number}] {result.title}\n    {result.link}")
    print("(reading the results...)", flush=True)
    try:
        text = core.answer_from_web(words, results)
    except (KeyboardInterrupt, RequestCancelled):
        core.cancel()
        print("\nStopped. The links above still work.")
        return
    except Exception as error:
        _show(f"No summary: {error}")
        return
    _show(f"Aladdin: {text}" if text else "The model gave no summary.")
    print("This comes from short web excerpts and can be wrong. Open the links to check it.")


class _Window:
    """The owner at Aladdin's own window. Only keys pressed after a question answer it."""

    def tell(self, text: str) -> None:
        _show(f"  {text}")

    def allow(self, question: str) -> bool:
        _call_owner()
        _show(f"\n{question}")
        return _yes("(y/N): ", stops=True)

    def wait(self, text: str) -> bool:
        _call_owner()
        _show(f"\n{text}")
        return self._line("Press Enter here to go on, or type stop: ").lower() in ("", "go on")

    def ask(self, question: str) -> str:
        _call_owner()
        _show(f"\nAladdin asks: {question}")
        answer = self._line("Your answer, or stop (never a password or code): ")
        return "" if answer.lower() == "stop" else answer

    @staticmethod
    def _line(question: str) -> str:
        try:
            forget_earlier_keys()
            return input(question).strip()
        except EOFError:
            return "stop"


def _call_owner() -> None:
    """A short sound, because another window may be in front."""
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except (ImportError, RuntimeError):
        pass


def _switch_control(core, turn_on: bool) -> None:
    if not turn_on:
        core.allow_control(False)
        print("Computer control is off.")
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Computer control works only in Aladdin's own window.")
        return
    print("With /do, Aladdin can use Chrome and your Windows apps for a task you type.")
    print("- What it reads on the screen stays on this computer. Chrome, Google and the websites")
    print("  see what it does there, as with any visitor.")
    print("- It asks before risky steps. Sending, buying, deleting, installing and signing in")
    print("  stay with you.")
    print("  It knows such steps by their names, and can miss one. Read each question.")
    print("- Websites can try to trick it, so stay near the laptop.")
    print(f"- {stop_key.NAME} stops it at any time.")
    if _yes("Turn it on until Aladdin closes? (y/N): "):
        core.allow_control(True)
        print("It is on. Example: /do search the web for the height of Mount Everest")


def _run_control(core, line: str) -> None:
    """Do one typed task on the computer, and show what really happened."""
    task = line[len("/do"):].strip()
    if task.lower() in ("on", "off"):
        _switch_control(core, task.lower() == "on")
        return
    if not core.may_control:
        print("Computer control is off. Type /do on to turn it on.")
        return
    if not task:
        print("Type the task after /do, such as: /do open Calculator and work out 25 times 4")
        return
    print(f"Working. {stop_key.NAME} stops it.", flush=True)
    try:
        report = core.control(task, _Window())
    except ControlError as error:
        _show(str(error))
        return
    except (KeyboardInterrupt, RequestCancelled):
        core.cancel()
        print("\nStopped. What was already done stays done.")
        return
    except Exception as error:
        _show(f"Error: {error}")
        return
    if report.steps:
        print("What happened:")
        for step in report.steps:
            _show(f"  - {step}")
    _show(f"Aladdin: {report.answer}" if report.finished else f"Not finished: {report.answer}")
    if report.read:
        print("This is what the AI model read on the screen. Only the steps above were checked.")
    if report.sources:
        print("From:")
        for address in report.sources:
            _show(f"  {address}")
        print("Web pages can be wrong. Open them to check.")
    if core.has_open_chrome:
        print("The Chrome window stays open until the next /do, /do off or /exit.")


def _show_services(store) -> None:
    try:
        saved = store.saved() if store else {}
    except OSError as error:
        print(f"{error}. Until that is fixed, no online service is used.")
        print("Type /turnoff to clear the list.")
        return
    if not saved:
        print("No online service is allowed.")
        return
    allowed = store.allowed()
    for service, date in saved.items():
        state = f"allowed {date}" if service in allowed else "saved, but not used now"
        _show(f"{service.name} at {service.address}, {state}")
    if len(allowed) < len(saved):
        print(f"Reason: {store.problem() or 'turned off, but that could not be saved'}.")


def _turn_off_services(core) -> None:
    store = core.gate.consent
    try:
        if not (store and store.saved()):
            print("No online service is allowed.")
            return
    except OSError:
        pass  # turned off below without reading it
    try:
        core.turn_off_service()
        print("All online services are turned off.")
    except OSError as error:
        print("All online services are off until Aladdin closes.")
        print(f"This could not be saved, so check /services next time: {error}")
    print("Earlier conversations were forgotten.")


def run_cli() -> int:
    """Run the Aladdin CLI."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a character the window lacks is no error
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(errors="replace")
    print("Aladdin AI v0.1.0 - Local-first Personal AI Assistant")
    print("Type '/help' for commands, '/exit' to quit.\n")

    # Create core using configuration (respects ~/.aladdin/config.yaml
    # and pyproject.toml embedded defaults per documented precedence).
    # Falls back to mock only if no real provider is configured.
    try:
        # Without its model Aladdin still starts, with the warning below.
        core = create_core(require_model=False)
    except ValueError as e:
        # Raised by _create_default_provider() for unrecognized provider names
        print(f"Configuration error: {e}")
        print()
        print("Supported provider names:")
        print("  mock   - Mock provider (testing only)")
        print("  test   - Mock provider (testing only)")
        print("  ollama - Ollama/OpenAI-compatible endpoint (production)")
        print("  local  - Local OpenAI-compatible endpoint (production)")
        print()
        print("Set providers.primary.name in ~/.aladdin/config.yaml or pyproject.toml")
        return 1
    except Exception as e:
        print(f"Failed to initialize core: {e}")
        return 1

    # Configure real confirmation callback for AL-005
    core.tool_executor.set_confirm_callback(_confirm_callback)

    # If mock provider, configure demo response
    if isinstance(core.provider, MockProvider):
        core.provider.set_default_response(
            ModelResponse(
                text="I'm a mock provider. In a real implementation, I'd use an AI model.",
                model="mock",
                provider="mock",
            )
        )
    else:
        # Real provider - verify it's healthy and warn if degraded
        health = core.get_provider_status()
        if health == ProviderStatus.UNAVAILABLE:
            print(f"Warning: Provider '{core.provider.name}' is unavailable.")
            print("Check that the endpoint is running and the model is available.")
        elif health != ProviderStatus.HEALTHY:
            print(f"Warning: Provider '{core.provider.name}' status: {health.value}.")

    try:
        core.audit.prune()
        unknown = len(core.audit.unfinished())
        if unknown:
            print(f"Actions with no known result: {unknown}. They may or may not have run.")
    except AuditError as error:
        print(f"Warning: {error}")

    core.prepare_model()
    try:
        _chat(core)
    finally:
        core.shutdown()
    return 0


def _switch_voice(core, talk: Talk) -> None:
    if talk.is_on:
        talk.turn_off()
        print("Voice is off.")
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Voice works only in Aladdin's own window.")
        return
    print("Turning voice on...", flush=True)
    try:
        core.audit.record("voice_on")
        talk.turn_on()
    except TalkError as error:
        print(error)
        return
    print("Voice is on. It runs on this computer, and no sound is saved.")
    print("Press Enter to talk, and Enter again when you are done. You can still type.")
    print(f"You can talk for up to {MAX_SECONDS // 60} minutes at a time.")
    print("Answers are read aloud. Press Enter to stop the reading. /voice turns it off.")


def _listen(core, talk: Talk) -> None:
    """Record one message and send it as chat. Spoken words are never a command."""
    try:
        heard = talk.listen(lambda: print("Listening... press Enter when done.", flush=True))
    except (TalkError, SoundError) as error:
        print(error)
        return
    if heard.reason:
        print(f"{heard.reason} I stopped listening.")
    if not heard.words:
        print("I heard no words. Press Enter to try again.")
        return
    _show(f"You said: {heard.words}")
    # The owner did not end it. An Enter meant to end it must not throw the words away.
    if heard.reason and not _yes("Send this? (y/N): ", enter_is_no=False):
        print("Nothing was sent.")
        return
    _send(core, heard.words, talk)


def _yes(question: str, enter_is_no: bool = True, stops: bool = False) -> bool:
    """Ask, and accept only an answer typed after the question can be seen.

    ``stops``: Ctrl+C ends the whole task instead of meaning no.
    """
    try:
        forget_earlier_keys()
        answer = input(question).strip().lower()
        while not answer and not enter_is_no:
            answer = input("Please type y or n: ").strip().lower()
        return answer in ("y", "yes")
    except KeyboardInterrupt:
        if stops:
            raise
        return False
    except EOFError:
        return False


def _read_aloud(talk: Talk, answer: str) -> None:
    try:
        talk.say(answer)
    except KeyboardInterrupt:
        print("Stopped reading.")
    except (TalkError, SoundError) as error:
        print(error)


def _chat(core) -> None:
    """The main interaction loop, until the person leaves."""
    talk = Talk()
    try:
        _chat_lines(core, talk)
    finally:
        talk.turn_off()


def _chat_lines(core, talk: Talk) -> None:
    while True:
        try:
            if talk.is_on:
                forget_earlier_keys()  # an earlier Enter must not open the microphone
            line = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break
        try:
            if line == "/voice":
                _switch_voice(core, talk)
            elif not line:
                if talk.is_on:
                    _listen(core, talk)
            elif not _handle(core, line, talk):
                break
        except KeyboardInterrupt:
            core.cancel()
            print("\nCancelled.")
        except (AuditError, OSError) as error:
            _show(f"Error: {error}")


def _handle(core, user_input: str, talk: Talk) -> bool:
    """Do what one typed line asks. False ends the chat."""
    # A private search has its own screen. Nothing typed after the command is used.
    if is_search_command(user_input):
        if has_extra_text(user_input):
            print("Text after /search was thrown away. Type only /search.")
        try:
            outcome, screen = core.search_documents()
            print(outcome.value)
        except KeyboardInterrupt:
            screen = None
        if screen is None or not sys.stdin.isatty():
            # Waiting lines cannot be thrown away here, and one could be the question.
            print("Aladdin closes now, so that nothing meant for the search reaches the chat.")
            return False
        screen.return_to_chat(print)
        return True

    if user_input == "/resume" or user_input.split(maxsplit=1)[0] == "/task":
        _run_task(core, user_input)
        return True

    if user_input.split(maxsplit=1)[0] == "/web":
        _run_web(core, user_input)
        return True

    if user_input.split(maxsplit=1)[0] == "/do":
        _run_control(core, user_input)
        return True

    # Handle special commands
    if user_input.startswith("/"):
        if user_input in ("/exit", "/quit"):
            print("Goodbye!")
            return False
        elif user_input == "/help":
            print("Commands:")
            print("  /help     - Show this help")
            print("  /exit     - Exit Aladdin")
            print("  /status   - Show system status")
            print("  /session  - Show current session info")
            print("  /task ... - Let three agents work on a task, with a review")
            print("  /resume   - Continue the latest task")
            print("  /search   - Search your documents (locked)")
            print("  /web ...  - Search the web, after showing you what would be sent")
            print("  /do ...   - Let Aladdin use Chrome and Windows apps (/do on, /do off)")
            print("  /voice    - Turn talking and listening on or off")
            print("  /new      - Forget this conversation and start a new one")
            print("  /services - Show allowed online services")
            print("  /turnoff  - Turn off all online services")
            return True
        elif user_input == "/status":
            print(f"Provider: {core.provider.name}")
            print(f"Provider status: {core.get_provider_status().value}")
            session = core.get_current_session()
            if session:
                print(f"Session: {session.session.id} ({session.turn_count} turns)")
            return True
        elif user_input == "/session":
            session = core.get_current_session()
            if session:
                print(f"Session ID: {session.session.id}")
                print(f"Created: {session.created_at}")
                print(f"Turns: {session.turn_count}")
                print(f"Messages: {len(session.messages)}")
            else:
                print("No active session")
            return True
        elif user_input == "/new":
            session = core.get_current_session()
            if session:
                core.end_session(session.session.id)
            core.create_session()
            print("Started a new conversation.")
            return True
        elif user_input == "/services":
            _show_services(core.gate.consent)
            return True
        elif user_input == "/turnoff":
            _turn_off_services(core)
            return True
        else:
            print(f"Unknown command: {user_input}")
            return True

    _send(core, user_input, talk)
    return True


def _send(core, message: str, talk: Talk) -> None:
    """Send one chat message and show the answer, aloud too if voice is on."""
    shown = []

    def show_piece(text: str) -> None:
        print(clean(text) if shown else f"Aladdin: {clean(text)}", end="", flush=True)
        shown.append(True)

    print("(thinking...)", flush=True)  # the first words can take half a minute
    try:
        response = core.process_message(message, on_text=show_piece)
        if shown:
            print()
        else:
            _show(f"Aladdin: {response.text}")
        if response.left_out:
            print(f"  [Too long to read again: {response.left_out} earlier message(s) of yours. "
                  "Send them again if they matter.]")
        if response.tool_calls:
            _show(f"  [Tool calls: {', '.join(tc.name for tc in response.tool_calls)}]")
        if response.judgment and response.judgment.advice:
            _show(f"  [Advice: {response.judgment.advice}]")
        if talk.is_on:
            _read_aloud(talk, response.text)
    except ConsentRequired as e:
        print(e)
        _ask_to_allow(core, e.service)
    except (KeyboardInterrupt, RequestCancelled):
        core.cancel()
        print("\nCancelled. Nothing from that message was kept.")
    except Exception as e:
        _show(("\n" if shown else "") + f"Error: {e}")


if __name__ == "__main__":
    sys.exit(run_cli())
