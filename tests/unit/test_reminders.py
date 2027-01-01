"""Aladdin has no reminders, alarms or timers, so it must never promise one."""

import io

import pytest

from aladdin import __main__ as cli
from aladdin import reminders
from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.models import ModelResponse
from aladdin.providers import MockProvider
from aladdin.providers.base import ProviderError
from aladdin.runtime import RequestCancelled

REQUESTS = [
    "remind me to call Sara tomorrow",
    "Remind me tomorrow morning to water the plants.",
    "Hi Aladdin, can you please remind me at 7.30 to take the bread out?",
    "Could you remind me about the dentist on Friday?",
    "Remind me in 10 minutes. Thanks!",
    "remind me to call Dr. Khan at 5 p.m. tomorrow",
    "Tomorrow at 7, remind me to pack my bag",
    "Remind me that the rent is due next Monday",
    "remind me when I get home to feed the cat",
    "set an alarm for 7",
    "Set a timer for 10 minutes",
    "set a 10-minute timer",
    "Can you set an alarm?",
    "create a reminder to buy milk",
    "I need a reminder for the meeting tomorrow",
    "Wake me up at 6 am",
    "Notify me in half an hour",
    "Don’t let me forget to post the letter",
    "timer for 5 minutes please",
    "Remind me on 5 January to pay the rent",
    "Set a reminder: buy milk",
]
NORMAL = [
    "remind me what photosynthesis is",
    "Remind me how to boil an egg",
    "remind me of the rules of chess",
    "remind me again who wrote Hamlet",
    "remind me about the topics we discussed this morning",
    "Can you remind me when the First World War ended?",
    "what did you remind me of",
    "what did you remind me to do tomorrow?",
    "how do I set an alarm on my phone",
    "How do I open the Clock app and set an alarm for 7?",
    "write a reminder email to my team",
    "Create a reminder email about the meeting tomorrow",
    "what is a timer",
    "Create a timer in Python",
    "Set a timer for 5 seconds in my JavaScript code",
    "make a timer app",
    "Don't remind me to call Sara tomorrow",
    "My phone will remind me to call Sara tomorrow",
    'Translate "remind me to call Sara tomorrow" into Urdu',
    "The alarm for 7 did not ring",
    "Remind me about the recipe for 4 people",
    "remind me about the 5 minute rule",
    "Remind me about boiling water at 100 degrees",
]
MIXED = [
    "What is the capital of France? And remind me to call Sara tomorrow.",
    "Remind me to call Sara tomorrow. What is the capital of France?",
    "remind me to call Sara tomorrow and tell me the capital of France",
    "Remind me to call Sara tomorrow, also what is the capital of France",
    "What is the capital of France, and set an alarm for 7",
]
PROMISES = [
    "I'll remind you tomorrow morning to water the plants.",
    "Sure! I’ll remember to remind you tomorrow.",
    "Don't worry, I will remind you.",
    "I can remind you at 7.",
    "I've set a reminder for tomorrow.",
    "I have set a 10-minute timer for you.",
    "Okay, I'll set an alarm for 7 AM.",
    "I'm setting a timer now.",
    "Done! Your alarm is set for 7.",
    "Reminder set for tomorrow at 9.",
    "I'll wake you up at 6.",
    "I'll send you a reminder tomorrow.",
    "Would you like me to set a reminder for that?",
]
HARMLESS = [
    "I can't remind you, because I have no reminders.",
    "I cannot set a reminder. Please use your phone.",
    "I'm sorry, but I am not able to set an alarm for 7.",
    "I can't promise that I'll remind you.",
    "I will not remind you.",
    "I can only write here, so I can't remind you.",
    "I'll remind you of the main idea: plants use light.",
    "I can remind you what photosynthesis is.",
    "Let me remind you that plants need light.",
    "To set an alarm, open the Clock app and press +. Once the alarm is set, close it.",
    "I've created a reminder email for your team.",
    "I've added a timer to your code.",
    'Tom said: "I\'ll remind you tomorrow."',
    "A timer counts down and then rings.",
]


def _core(*replies, stream=False):
    provider = MockProvider({"name": "mock"})
    for reply in replies:
        provider.add_response(ModelResponse(text=reply))
    if stream:
        whole = provider.generate

        def generate(prompt, params):
            answer = whole(prompt, params)
            if show := prompt.metadata.get("on_text"):
                for word in answer.text.split(" "):
                    show(word + " ")
            return answer

        provider.generate = generate
    core = AladdinCore(config=Config(), provider=provider)
    core.initialize()
    return core, provider


def _kept(core):
    session = core.get_current_session()
    return [(m.role, m.content) for m in session.messages] if session else []


@pytest.mark.parametrize("text", REQUESTS)
def test_a_reminder_request_gets_the_fixed_reply_without_the_model(text):
    core, provider = _core()
    shown = []
    response = core.process_message(text, on_text=shown.append)
    assert response.text == "".join(shown) == reminders.REPLY
    assert provider.get_call_count() == 0
    assert _kept(core) == [("user", text), ("assistant", reminders.REPLY)]


@pytest.mark.parametrize("text", NORMAL)
def test_other_messages_reach_the_model_and_get_no_note(text):
    core, provider = _core("A plain answer.")
    assert core.process_message(text).text == "A plain answer."
    assert provider.get_call_count() == 1


@pytest.mark.parametrize("text", MIXED)
def test_a_mixed_message_keeps_its_question_and_gets_the_note(text):
    core, provider = _core("Paris.")
    response = core.process_message(text)
    assert response.text == f"Paris.\n\n{reminders.NOTE}"
    assert provider.get_last_prompt().messages[-1].content == text


def test_a_mixed_message_needs_no_note_when_the_model_already_said_no():
    core, _ = _core("Paris. I can't set reminders.")
    assert core.process_message(MIXED[0]).text == "Paris. I can't set reminders."


@pytest.mark.parametrize("answer", PROMISES)
def test_a_promise_in_an_answer_is_corrected_once_on_screen_and_in_the_conversation(answer):
    core, _ = _core(answer, stream=True)
    shown = []
    response = core.process_message("Thanks, that is kind", on_text=shown.append)
    assert response.text == f"{answer}\n\n{reminders.NOTE}"
    assert "".join(shown).count(reminders.NOTE) == 1
    assert "".join(shown).endswith(reminders.NOTE)
    assert _kept(core)[-1] == ("assistant", response.text)


@pytest.mark.parametrize("answer", HARMLESS)
def test_a_denial_or_an_explanation_is_not_corrected(answer):
    core, _ = _core(answer)
    assert core.process_message("Hello").text == answer


def test_text_written_for_someone_else_is_not_corrected():
    answer = "Dear team, I will remind you tomorrow about the meeting."
    core, _ = _core(answer)
    assert core.process_message("Write a reminder email to my team").text == answer


def test_an_answer_that_was_not_streamed_is_not_replaced_by_the_note(monkeypatch, capsys):
    core, _ = _core("I'll remind you tomorrow.")
    monkeypatch.setattr(cli, "create_core", lambda **options: core)
    monkeypatch.setattr(core.provider, "set_default_response", lambda response: None)
    monkeypatch.setattr("sys.stdin", io.StringIO("Thanks\nset an alarm for 7\n/exit\n"))
    assert cli.run_cli() == 0
    out = capsys.readouterr().out
    assert "I'll remind you tomorrow." in out
    assert out.count(reminders.NOTE) == 1
    assert out.count(reminders.REPLY) == 1


@pytest.mark.parametrize("text", ["set an alarm for 7", "Thanks"])
def test_a_cancelled_exchange_is_not_kept(text):
    core, _ = _core("I'll remind you tomorrow.", "Fine.", stream=True)
    core.create_session()

    def cancel(piece):
        core.cancel()

    with pytest.raises(RequestCancelled):
        core.process_message(text, on_text=cancel)
    assert _kept(core) == []
    core.process_message("Hello")  # and the next request works


def test_a_failed_mixed_message_is_not_kept(monkeypatch):
    core, provider = _core()
    core.create_session()

    def fail(prompt, params):
        raise ProviderError("no answer", "mock", False)

    monkeypatch.setattr(provider, "generate", fail)
    with pytest.raises(ProviderError):
        core.process_message(MIXED[0])
    assert _kept(core) == []


def test_the_answer_of_a_task_is_corrected_too():
    core, _ = _core("NONE", "I'll remind you tomorrow.", "ACCEPT")
    assert core.run_task("Plan my day").answer == f"I'll remind you tomorrow.\n\n{reminders.NOTE}"


def test_one_switch_turns_everything_off(monkeypatch):
    monkeypatch.setattr(reminders, "NO_REMINDERS", False)
    core, provider = _core("I'll remind you tomorrow.")
    assert core.process_message("set an alarm for 7").text == "I'll remind you tomorrow."
    assert provider.get_call_count() == 1
