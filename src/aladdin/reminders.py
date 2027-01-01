"""Aladdin has no reminders, alarms or timers, and must not promise any.

Small models say "I'll remind you tomorrow" whatever the instructions say, so the code
answers a clear request itself, and corrects such a promise in any other answer.
The matching is narrow on purpose: a text it does not know goes to the model as before.

When a real reminder tool is turned on one day, set ``NO_REMINDERS`` to False.
"""

from __future__ import annotations

import re

NO_REMINDERS = True

_CANNOT = "I can't send reminders or set alarms or timers, so nothing was set."
_INSTEAD = "Please use your phone or the Windows Clock app."
REPLY = f"{_CANNOT} {_INSTEAD} If you like, I can help you word the reminder."
NOTE = f"Please note: {_CANNOT} {_INSTEAD}"

_DAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_UNIT = r"(?:second|sec|minute|min|hour|hr)s?"
_TIME = (
    rf"(?:(?:tomorrow|tonight|noon|midnight|{_DAY}s?|later(?=$| (?:today|to|on|about)\b)"
    r"|this (?:morning|afternoon|evening|week|weekend)"
    rf"|next (?:week|month|year|{_DAY})"
    r"|every (?:\w+ )?(?:morning|evening|night|hour|day|week|month)"
    rf"|in (?:[\w-]+ ){{1,3}}?(?:{_UNIT}|(?:day|week|month)s?)"
    r"|\d[\d:.]* ?(?:am|pm))\b"
    r"|on (?:the )?\d{1,2}(?:st|nd|rd|th)?\b"
    r"|at \d[\d:.]*(?![\d:.]| ?(?:%|percent|degrees?|celsius)))"
)
# Said only about an alarm or a timer: "for 7", "10 minutes".
_LENGTH = rf"(?:{_TIME}|(?:for|by) \d[\d:.]*|(?:for )?[\w-]+[ -]{_UNIT}\b)"
_THING = (
    r"(?:reminder|alarm|timer)s?\b"
    r"(?! ?(?:e?mail|message|letter|note|text|card|list|app|\w*script)\b)"
)
_CODE = re.compile(
    r"\b(?:python|\w*script|code|function|program|html|css|react|app|web ?(?:site|page))\b"
)

# --- What the owner asks ---

_POLITE = re.compile(
    r"^(?:(?:hi|hey|hello|ok|okay|and|also|then|so|please|pls|kindly|just|aladdin)\b[,! ]*"
    r"|(?:can|could|would|will) you\b |i(?:'d| would) like you to |i (?:want|need) you to "
    rf"|{_TIME}(?: (?:morning|afternoon|evening|night|{_TIME}))*[, ]+"
    r"(?=remind|set|wake|notify|alert))+"
)
_RECALL = r"(?!(?:what|who|whom|whose|which|why|how|where|whether|if|when)\b)"
_PAST = r"(?!.*\b(?:discussed|said|talked|told|was|were|did|had|yesterday|last)\b)"
_REQUEST = re.compile(
    rf"remind (?:me|us) (?:to |that .*{_TIME}"
    r"|when (?:i (?:get|come|arrive|leave|wake|finish)|it's|it is)\b"
    rf"|{_RECALL}{_PAST}(?:.* )?{_TIME})"
    r"|don't let me forget to "
    rf"|(?:wake|notify|alert|ping|nudge) me (?:up )?(?:.* )?{_TIME}"
    rf"|(?:set|start) (?:up )?(?:me )?(?:[\w:-]+ ){{0,4}}?{_THING}"
    rf"(?:$|:| (?:for|at|to|on|about|that|every|please|now)\b| (?:.* )?{_LENGTH})"
    rf"|(?:create|add|make|schedule|i need|i want) (?:me )?(?:[\w:-]+ ){{0,4}}?{_THING}"
    rf"(?: to |.* {_LENGTH})"
    rf"|(?:reminder|alarm|timer) (?:at |in )?{_LENGTH}(?: please)?$"
)
_NEXT_PART = re.compile(r"(?:[,;] ?|\b(?:and|also|then|but)\b )+")
_ANOTHER_ASK = re.compile(
    r"(?:please )?(?:what|who|whose|which|why|how|where|when"
    r"|is|are|do|does|did|can|could|would|will"
    r"|tell|explain|write|give|show|list|translate|calculate|summari[sz]e|help|find|name)\b"
)
_NOTHING = re.compile(
    r"(?:(?:thanks?|thank you|thx|please|pls|hi|hey|hello|ok|okay|aladdin|so much)\b[, ]*)*$"
)
_EXPLAIN = re.compile(r"\bhow (?:do|to|can|does|would|should)\b|\btranslate\b|\brewrite\b")

# --- What the model says ---

_FILL = (r"(?:(?:definitely|gladly|happily|certainly|also|just|now|then|try to|go ahead and"
         r"|(?:make|be) sure to|remember to|be (?:happy|glad) to) )*")
_SUBJECT = r"\b(?:i(?:'ll| will| can| shall|'m going to| am going to)|(?:like|want) me to) "
_PROMISE = re.compile(
    rf"{_SUBJECT}{_FILL}(?:remind|alert|notify|wake|ping|nudge) you\b(?: up)?"
    r"(?=$|[.,;]| (?:to|when|about|again|then)\b"
    rf"| (?!of |that |what |how |why |who )(?:.* )?{_TIME})"
    rf"|(?:{_SUBJECT}{_FILL}(?:set|create|add|schedule|start|send)"
    rf"|\bi(?:'ve| have)? {_FILL}(?:set|created|added|scheduled|started|sent)"
    rf"|\bi(?:'m| am) {_FILL}(?:setting|creating|adding|scheduling|starting|sending))"
    rf" (?:up )?(?:you )?(?:[\w:'-]+ ){{0,4}}?{_THING}"
    r"(?! (?:to|in|at the end of) (?:the|your|this|my) (?:e?mail|message|letter|note|text|draft))"
    r"|^(?:(?:sure|done|ok|okay|great|got it)[,: ]+)?(?!once|when|after|if|until|before|check|make)"
    rf"(?:[\w:-]+ ){{0,3}}?{_THING} (?:(?:is|are|has been|have been) )?(?:now |already )?"
    r"(?:set|scheduled|created)(?=$|[,;]| (?:for|at|to|and)\b)"
)
_REFUSED_BEFORE = re.compile(r"\b(?:can't|cannot|can not|unable to|won't)[^,;]*$")
_DENIAL = re.compile(
    r"\b(?:can't|cannot|can not|unable to|not able to|don't have|do not have)\b"
    r"[^.!?]{0,60}\b(?:remind|reminders?|alarms?|timers?|alerts?)\b"
)
_WRITING = re.compile(
    r"\b(?:write|rewrite|draft|compose|translate|proofread|reword|summari[sz]e)\b"
)


def _sentences(text: str) -> list[str]:
    text = text.lower().replace("’", "'").replace("‘", "'")
    text = re.sub(r"\b([ap])\.m\.?(?=\W|$)", r"\1m", text)
    text = re.sub(r"\b(dr|mr|mrs|ms)\.", r"\1", text)
    parts = re.split(r"[!?\n]+|\.(?=\s|$)", text)
    return [" ".join(part.replace("*", "").split()) for part in parts if part.strip(" *.")]


def _asks(clause: str) -> bool:
    clause = _POLITE.sub("", clause)
    found = _REQUEST.match(clause)
    return bool(found) and (clause.startswith(("remind", "don't")) or not _CODE.search(clause))


def _asked_somewhere(text: str) -> bool:
    return any(
        _asks(sentence)
        or (not _EXPLAIN.search(sentence)
            and any(_asks(part) for part in _NEXT_PART.split(sentence)[1:]))
        for sentence in _sentences(text)
    )


def only_a_request(text: str) -> bool:
    """Whether the text asks for a reminder, an alarm or a timer, and for nothing else."""
    if not NO_REMINDERS:
        return False
    rest = [part for part in _sentences(text) if not _NOTHING.match(part)]
    return bool(rest) and all(
        _asks(part)
        and not any(_ANOTHER_ASK.match(more)
                    for more in _NEXT_PART.split(_POLITE.sub("", part))[1:])
        for part in rest
    )


def _promises(answer: str) -> bool:
    for sentence in _sentences(re.sub(r'"[^"]*"|“[^”]*”', " ", answer)):
        for found in _PROMISE.finditer(sentence):
            if not (_REFUSED_BEFORE.search(sentence[: found.start()]) or _CODE.search(sentence)):
                return True
    return False


def note_for(asked: str, answer: str) -> str:
    """What to add to an answer, so that nobody waits for a reminder. Usually nothing."""
    if not NO_REMINDERS or NOTE in answer:
        return ""
    if _asked_somewhere(asked):
        needed = _promises(answer) or not _DENIAL.search(". ".join(_sentences(answer)))
    else:
        # In a text written for someone else, "I" is not Aladdin.
        needed = not _WRITING.search(asked.lower()) and _promises(answer)
    return f"\n\n{NOTE}" if needed else ""
