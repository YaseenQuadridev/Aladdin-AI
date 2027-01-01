"""The direct Ollama connection, with a made-up server."""

import json

import httpx
import pytest

from aladdin.config import Config, ProviderConfig
from aladdin.core import AladdinCore, _tokens
from aladdin.models import GenerationParams, Message, Prompt, ToolCall
from aladdin.providers import OllamaProvider, ProviderError, ProviderTimeoutError
from aladdin.runtime import ConsentRequired, OutboundGate, RequestCancelled

DONE = {"message": {"content": ""}, "done": True, "prompt_eval_count": 5, "eval_count": 2}


def _pieces(*pieces):
    return "\n".join(json.dumps(piece) for piece in pieces).encode()


def _provider(handler, **config):
    config = {"name": "ollama", "base_url": "http://127.0.0.1:11434", "model": "m", **config}
    return OllamaProvider(config, OutboundGate(transport=httpx.MockTransport(handler)))


def _answer(*texts, sent=None):
    def handler(request):
        if sent is not None:
            sent.append(json.loads(request.content))
        words = [{"message": {"content": text}, "done": False} for text in texts]
        return httpx.Response(200, content=_pieces(*words, DONE))

    return handler


def _ask(provider, **metadata):
    prompt = Prompt(
        messages=[Message.system("rules"), Message.user("hi")], system_instructions="rules",
        metadata=metadata,
    )
    return provider.generate(prompt, GenerationParams(max_tokens=50))


def test_the_request_limits_memory_and_thinking_and_sends_the_rules_once():
    sent = []
    reply = _ask(_provider(_answer("Hel", "lo", sent=sent)))  # no setting at all
    assert reply.text == "Hello"
    assert reply.usage == {"prompt_tokens": 5, "completion_tokens": 2}
    [body] = sent
    assert body["options"]["num_ctx"] == 8192 and body["options"]["num_predict"] == 50
    assert body["think"] is True  # the owner prefers right answers to fast ones
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_the_owner_can_turn_thinking_off_and_change_the_context():
    assert ProviderConfig(name="ollama").thinking is True
    config = ProviderConfig(name="ollama", thinking=False, context_window=4096).model_dump()
    sent = []
    provider = _provider(_answer("x", sent=sent), thinking=config["thinking"],
                         context_window=config["context_window"])
    _ask(provider)
    assert sent[0]["think"] is False and sent[0]["options"]["num_ctx"] == 4096
    assert provider.get_context_window() == 4096


@pytest.mark.parametrize(
    ("question", "thinks"),
    [("What is 17 + 26?", True), ("How many days are in a week?", True),
     ("What is seven times eight?", True), ("Is it sometimes warm in one place?", False),
     ("What is the capital of France?", False), ("Tell me more", False)],
)
def test_with_an_empty_setting_only_the_latest_question_decides(question, thinks):
    sent = []
    provider = _provider(_answer("x", sent=sent), thinking=None)
    provider.generate(
        Prompt(messages=[Message.user("What is 2 + 2?"), Message.assistant("4"),
                         Message.user(question)]), GenerationParams())
    assert sent[0]["think"] is thinks


def test_a_model_that_cannot_think_is_asked_again_without_it():
    """Finding 22: llama3.2 answered every question with a number with an error."""
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body["think"])
        if body["think"]:
            return httpx.Response(400, json={"error": '"m" does not support thinking'})
        return _answer("43")(request)

    provider = _provider(handler)
    assert _ask(provider, thinking=True).text == "43"  # the reviewer asks for it like this
    assert _ask(provider, thinking=True).text == "43"
    assert sent == [True, False, False]  # it is not tried again


def test_another_refusal_is_still_an_error():
    sent = []

    def handler(request):
        sent.append(1)
        return httpx.Response(400, json={"error": "something else"})

    with pytest.raises(ProviderError):
        _ask(_provider(handler), thinking=True)
    assert len(sent) == 1


def test_pieces_are_shown_as_they_arrive_and_a_cancel_stops_them():
    shown = []

    def check():
        if len(shown) == 1:
            raise RequestCancelled("synthetic")

    with pytest.raises(RequestCancelled):
        _ask(_provider(_answer("one", "two", "three")), check=check, on_text=shown.append)
    assert shown == ["one"]


def test_tool_requests_and_results_use_ollamas_form():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        call = {"function": {"name": "get_system_info", "arguments": {"a": 1}}}
        return httpx.Response(
            200, content=_pieces({"message": {"content": "", "tool_calls": [call]}}, DONE)
        )

    provider = _provider(handler)
    [call] = _ask(provider).tool_calls
    assert (call.name, call.arguments) == ("get_system_info", {"a": 1})
    provider.generate(
        Prompt(messages=[
            Message.assistant("", [ToolCall("get_system_info", {})]),
            Message.tool("id", "result", {"tool": "get_system_info"}),
        ]),
        GenerationParams(),
    )
    assert sent[1]["messages"][0]["tool_calls"] == [
        {"function": {"name": "get_system_info", "arguments": {}}}
    ]
    assert sent[1]["messages"][1]["tool_name"] == "get_system_info"


@pytest.mark.parametrize(
    "body",
    [_pieces({"error": "private server text"}), _pieces({"message": {"content": "cut"}}),
     b"not json", _pieces({"message": {"tool_calls": [{"function": {}}]}}, DONE)],
)
def test_a_broken_answer_is_an_error_and_never_half_an_answer(body):
    with pytest.raises(ProviderError) as caught:
        _ask(_provider(lambda request: httpx.Response(200, content=body)))
    assert "private" not in str(caught.value)


def test_getting_ready_sends_only_the_fixed_rules_and_never_fails():
    sent = []
    prompt = Prompt(messages=[], system_instructions="rules")
    _provider(_answer("x", sent=sent)).prepare(prompt)
    assert sent[0]["messages"] == [{"role": "system", "content": "rules"}]
    assert sent[0]["options"]["num_ctx"] == 8192 and sent[0]["options"]["num_predict"] == 1
    _provider(lambda request: httpx.Response(500)).prepare(prompt)
    sent.clear()
    _provider(_answer("x", sent=sent), base_url="https://a.example.test").prepare(prompt)
    assert sent == []  # an online service is not contacted before the owner's yes


def test_thinking_without_an_answer_is_an_error_and_not_an_empty_reply():
    end = {**DONE, "done_reason": "length"}
    pieces = _pieces({"message": {"content": "", "thinking": "hm"}}, end)
    with pytest.raises(ProviderError, match="too long"):
        _ask(_provider(lambda request: httpx.Response(200, content=pieces)))
    cut = _pieces({"message": {"content": "half an ans"}}, end)
    reply = _ask(_provider(lambda request: httpx.Response(200, content=cut)))
    assert (reply.text, reply.cut_off) == ("half an ans", True)
    assert _ask(_provider(_answer("whole"))).cut_off is False


def test_a_timeout_is_not_repeated():
    calls = []

    def slow(request):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderTimeoutError):
        _ask(_provider(slow, max_retries=3))
    assert len(calls) == 1


@pytest.mark.parametrize("change", [{"model": "big:120b-cloud"}, {"base_url": "https://a.example.test"}])
def test_an_online_service_still_needs_consent(change):
    sent = []
    with pytest.raises(ConsentRequired):
        _ask(_provider(_answer("x", sent=sent), **change))
    assert sent == []


def _core_with_answers(text, sent):
    core = AladdinCore(config=Config(), provider=_provider(_answer(text, sent=sent)))
    core._initialized = True
    return core


def _asked(body):
    return [m["content"] for m in body["messages"] if m["role"] == "user"]


def test_a_long_conversation_fits_and_its_beginning_rarely_changes():
    sent = []
    core = _core_with_answers("a " * 600, sent)
    firsts = []
    for number in range(40):
        response = core.process_message(f"question {number} " + "word " * 100)
        body = sent[-1]
        size = sum(_tokens(Message.user(m["content"])) for m in body["messages"])
        assert size + body["options"]["num_predict"] <= 8192
        assert body["messages"][0]["role"] == "system"
        assert body["messages"][1]["role"] == "user"
        assert _asked(body)[-1].startswith(f"question {number} ")
        assert response.left_out == number + 1 - len(_asked(body))
        firsts.append(body["messages"][1]["content"])
    assert response.left_out > 0
    assert len(set(firsts)) <= 12  # the start changed in few steps, not at every message


def test_a_long_text_is_still_there_for_the_next_question():
    """The reviewer's case: 18,900 characters, then a question about them."""
    sent = []
    core = _core_with_answers("ok", sent)
    text = ("The river runs past the old mill. " * 556)[:18_900]
    core.process_message(text)
    response = core.process_message("Summarise the text I just gave you")
    assert _asked(sent[-1]) == [text, "Summarise the text I just gave you"]
    assert response.left_out == 0


@pytest.mark.parametrize("earlier", [1, 2, 3])
def test_a_turn_that_does_not_fit_takes_no_newer_turn_with_it(earlier):
    sent = []
    core = _core_with_answers("ok", sent)
    for number in range(earlier):
        core.process_message(f"before {number}")
    big = "The river runs past the old mill. " * 600  # fits alone, but not with the last question
    core.process_message(big)
    core.process_message("after 1")
    response = core.process_message("word " * 1500)
    assert _asked(sent[-1]) == ["after 1", "word " * 1500]
    assert response.left_out == earlier + 1


def test_a_text_that_cannot_fit_is_refused_and_never_cut():
    sent = []
    core = _core_with_answers("ok", sent)
    with pytest.raises(ValueError, match="too long"):
        core.process_message("The river runs past the old mill. " * 1500)
    assert sent == [] and core.get_current_session().messages == []


@pytest.mark.parametrize(
    ("text", "measured"),  # counted by qwen3:1.7b itself on 2026-12-31
    [("4837261905" * 150, 1500), ("آج موسم بہت اچھا ہے اور ہم باہر جا رہے ہیں۔ " * 40, 1281),
     ("आज मौसम बहुत अच्छा है और हम बाहर जा रहे हैं। " * 30, 1320)],
)
def test_the_size_estimate_is_close_to_what_the_model_counted(text, measured):
    assert 0.95 * measured <= _tokens(Message.user(text)) <= 1.25 * measured


def test_half_a_character_does_not_end_the_conversation():
    core = AladdinCore(config=Config(), provider=_provider(_answer("hi \ud83d")))
    core._initialized = True
    assert core.process_message("one").text == "hi \ufffd"
    assert core.process_message("two").text == "hi \ufffd"


def test_a_missing_model_program_gets_a_plain_message():
    def refuse(request):
        raise httpx.ConnectError("[WinError 10061] raw system text", request=request)

    with pytest.raises(ProviderError) as caught:
        _ask(_provider(refuse))
    assert "does not answer" in str(caught.value) and "WinError" not in str(caught.value)
