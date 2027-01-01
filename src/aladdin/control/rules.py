"""The fixed rules of ``/do``. Neither the model nor a page can change them."""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import unquote_plus, urlsplit

from aladdin.control import Item, View

# Programs that are never looked at or touched. Names as Windows gives them, without ".exe".
_BLOCKED = {
    "it can run commands": """
        agents antigravity antigravityide docker dockerdesktop gflags globalflags hermes openclaw
        openclawcompanion opencode pad pad.console.host powerautomate windbg windbgx
        powertoysrun warp
        alacritty bash bun claude cmd code codex conhost cscript cursor debian deno devenv hyper
        idea64 kali kitty mintty mshta msiexec node openconsole perl powershell powershell_ise putty
        pwsh py pycharm64 python pythonw pyw regsvr32 ruby rundll32 sh tabby ubuntu webstorm64
        wezterm-gui windowsterminal windsurf wscript wsl wslg wslhost wt""",
    "it changes how Windows is protected or set up": """
        recoverydrive recoverydisc visualstudioinstaller windowstools
        bcdedit computerdefaults consent credentialuibroker diskpart fodhelper lockapp logonui mmc
        msconfig netplwiz optionalfeatures regedit regedt32 sechealthui securityhealthsystray
        securityhealthui systemreset systemsettingsadminflows taskmgr useraccountcontrolsettings""",
    "it holds passwords": """
        1password authy bitwarden dashlane enpass keepass keepassxc keeperpasswordmanager kleopatra
        lastpass nordpass protonpass roboform samsungpass stickypassword winauth""",
    "others could use this laptop through it": """
        anydesk mobaxterm mstsc parsec quickassist remotedesktopconnection rustdesk teamviewer
        termius""",
    "it handles money": """
        atomic binance bitcoin-qt coinbase ctrader electrum exodus ledgerlive metaeditor
        metaeditor64 ninjatrader paypal paytm phonepe terminal terminal64 thinkorswim tradingview
        trezorsuite tws""",
    "web pages have a part of their own": """
        arc brave chrome chromium comet duckduckgo firefox iexplore librewolf msedge opera
        vivaldi waterfox""",
}
_REASONS = {name: reason for reason, names in _BLOCKED.items() for name in names.split()}

_NEARBY = (".localhost", ".local", ".lan", ".home", ".internal", ".intranet", ".home.arpa")
# Names under these belong to different people, so each one counts as a site of its own.
_SHARED = {
    "azurewebsites.net", "cloudfront.net", "firebaseapp.com", "glitch.me", "myshopify.com",
    "notion.site", "onrender.com", "r2.dev", "surge.sh", "webflow.io", "weebly.com",
    "wixsite.com", "wordpress.com", "tumblr.com", "azureedge.net", "fly.dev", "repl.co",
    "replit.app", "000webhostapp.com", "amazonaws.com", "googleusercontent.com",
    "blogspot.com", "github.io", "gitlab.io", "herokuapp.com", "netlify.app", "pages.dev",
    "vercel.app", "web.app", "workers.dev", "substack.com", "ngrok-free.app", "trycloudflare.com",
}
# Under these the part that belongs to one person can stand anywhere, so the whole host counts.
_WHOLE = (".amazonaws.com", ".blogspot.co.uk", ".googleusercontent.com", ".azurewebsites.net")
_SECOND_LEVEL = {"ac", "co", "com", "edu", "gen", "go", "gov", "net", "nic", "or", "org", "res",
                 "me", "ltd", "plc", "gob", "gouv", "nom", "info", "biz"}
# Anybody can put a page here, although the name belongs to a big company.
_OWN_HOSTS = {"sites.google.com", "docs.google.com", "script.google.com", "forms.gle"}


def blocked_program(names: Iterable[str]) -> str:
    """Why a window of these programs is off limits, or nothing."""
    for name in names:
        plain = re.sub(r"\.exe$", "", name.strip().lower())
        reason = _REASONS.get(plain) or _REASONS.get(plain.replace(" ", ""))
        if reason:
            return reason
    return ""


def holds_passwords(name: str) -> bool:
    return blocked_program([name]) == "it holds passwords"


def address_problem(address: str, nearby: bool = False) -> str:
    """Why this address is never opened, or nothing.

    ``nearby`` allows this computer and the home network, where routers and local programs
    answer. Only tests use it.
    """
    try:
        parts = urlsplit(address)
        host = (parts.hostname or "").rstrip(".")
        parts.port  # noqa: B018 - raises for a malformed port
    except ValueError:
        return "The address is malformed."
    # Backslashes and spaces are read differently by different programs.
    if "\\" in address or any(ord(letter) <= 32 for letter in address):
        return "The address is malformed."
    if parts.scheme not in ("http", "https") or not host:
        return "Only web addresses can be opened."
    if parts.username is not None or parts.password is not None:
        return "An address must not contain a user name or a password."
    if not nearby and _is_nearby(host):
        return "Addresses on this computer or in the home network are not opened."
    return ""


def _is_nearby(host: str) -> bool:
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    last = host.rsplit(".", 1)[-1]
    # A name without a dot, or a number written in an unusual way, such as 0x7f.1.
    return "." not in host or last[:1].isdigit() or host.endswith(_NEARBY)


def site_of(address: str) -> str:
    """The site an address belongs to: "bbc.co.uk" for "https://www.bbc.co.uk/news".

    The full public list is not here. For a hosting service that is missing above, pages of
    different people count as one site.
    """
    host = (urlsplit(address).hostname or "").rstrip(".").lower()
    labels = host.split(".")
    if host in _OWN_HOSTS or host.endswith(_WHOLE):
        return host
    if _is_number(host) or len(labels) <= 2:
        return host
    two = ".".join(labels[-2:])
    country = len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL
    return ".".join(labels[-3:]) if country or two in _SHARED else two


def _is_number(host: str) -> bool:
    return host.rsplit(".", 1)[-1][:1].isdigit() or ":" in host


# --- what needs a yes ---------------------------------------------------------------------------

FREE, ASK, OWNER = "free", "ask", "owner"


@dataclass(frozen=True)
class Verdict:
    """Whether Aladdin may just do it, asks for a yes, or leaves it to the owner."""

    level: str
    reason: str = ""


# The owner accepted that these need a fresh fingerprint or PIN check every time (O7). That check
# does not exist yet, so Aladdin stops in front of them and the owner presses the button.
# No list of words is complete. What is not known is asked about, never simply done.
_RISKY = re.compile(
    r"\b(pay(ments?|ing|now)?|buy(ing|now)?|purchase|orders?|check ?out|(place|accept) (bid|offer)|"
    r"bid|donate|transfer|withdraw|deposit|sell|trade|invest|renew|upgrade|"
    r"add to (the |my |your )?(cart|basket|bag)|(start|begin) .{0,12}trial|"
    r"cash ?out|redeem|recharge|refund|place (an |my |your |the )?order|"
    r"send|submit|post|publish|tweet|share|reply|forward|comment|call|dial|invite|vote|"
    r"delete|remove|erase|format|reset|empty|discard|trash|(recycle )?bin|wipe|overwrite|replace|"
    r"clear (history|data|all|everything|list)|don.?t save|move to|"
    r"(un|re)?install|download|upload|attach|import|run|execute|update now|restart|shut ?down|"
    r"sign ?(in|up|out|off)|log ?(in|on|out|off)|register|(create|close) (an |my |your )?account|"
    r"deactivate|join|leave|(un)?subscribe|(un)?follow|like|block|cancel (my |your |the |this )?"
    r"(order|plan|subscription|booking|membership|account)|"
    r"allow|grant|permit|authori[sz]e|approve|accept|agree|consent|confirm|verify|"
    r"book|reserve|enable|disable|turn (it |this )?o(n|ff)|activate|unlock|connect|pair|"
    # The commonest buttons in other languages. Far from complete.
    r"bezahlen|zahlen|verwijderen|betalen|kaufen|bestellen|senden|absenden|loschen|entfernen|anmelden|abmelden|zustimmen|"
    r"payer|acheter|commander|envoyer|supprimer|accepter|connexion|"
    r"pagar|comprar|enviar|eliminar|borrar|aceptar|confirmar|"
    r"paga|acquista|invia|elimina|accetta|bhejen|kharid\w*|hatao|mitao)\b"
)
# Words that are also ordinary nouns, such as in "Order history" or "Post office".
_NOUNS = re.compile(
    r"(formats?|orders?|books?|calls?|shares?|posts?|comments?|likes?|trade|bid|bin|run|reply|block)")
_FILLER = set("yes i me my your our the a an now please all it this that to of for here account "
              "item items message messages file files".split())
# The same in an address, where a single visit can already do it. The whole piece has to say so:
# "order/cancel" and "deleteItem", but not "Transfer_RNA" or "how-to-vote".
_ACTS = re.compile(
    r"(log ?(out|off)|sign ?(out|off|up)|delete|remove|(un)?subscribe|check ?out|buy|purchase|"
    r"pay|pay ?now|payment|confirm|approve|authori[sz]e|oauth|vote|accept|transfer|send|cancel|"
    r"deactivate|close|(un)?follow|(un)?like|reset|disable|enable|activate|submit|invite|donate|"
    r"bid|sell|withdraw|deposit|refund|renew|upgrade|redeem|recharge|reserve|join|leave|trash|"
    r"empty|(add|cart|basket) ?(to )?(add|cart|basket|wishlist))"
    r"( (now|all|it|me|items?|accounts?|users?|posts?|messages?|comments?|orders?|cart|basket|"
    r"bid|files?|photos?|emails?|payments?|subscription|membership|plan|friend|\d+))*")
# These are hardly ever ordinary nouns, so they count anywhere in a short piece.
_CLEAR_ACTS = re.compile(
    r"\b(delete|remove|log ?(out|off)|sign ?out|unsubscribe|deactivate|buy|purchase|pay|send|"
    r"place ?order|check ?out)\b")
_ACTION_KEY = re.compile(r"(action|act|do|cmd|command|op|operation|method|task|event)")
# Below these stand texts about a thing.
_TEXTS = {"help", "support", "faq", "docs", "blog", "news", "article", "articles",
          "guide", "guides", "learn"}
_HARMLESS = re.compile(
    r"(search|go|find|next|previous|back|home|menu|main menu|navigation|"
    r"(open|close|show|hide) (navigation|menu)|"
    r"(show|read|view|load|see) (more|all|less)|more|expand|collapse|no,? thanks|"
    r"not now|skip|play|pause|mute|(reject|decline|refuse)( all| optional)?( cookies)?|"
    r"(only )?(necessary|essential)( cookies)?( only)?)"
)
# These say nothing about what they do. What is written next to them does.
_BARE = re.compile(
    r"(yes|sure|i understand|understood|no|ok|okay|continue|proceed|go on|go ahead|go|"
    r"next|done|finish|save|save as|apply|"
    r"close|cancel|dismiss|quit|exit|got it|x|retry|ignore|open)\b.{0,12}"
)
_AWAY = re.compile(r"(no|close|quit|exit|ignore|x)\b.*")
_BACK_OUT = re.compile(r"(no|close|cancel|dismiss|ignore|x)\b.*")
_UNSAVED = re.compile(
    r"\bunsaved\b|\bnot (been )?saved\b|\b(save|lose|discard|keep) (the |your |this |these |all |"
    r"any )?(changes|file|document|note|work|draft)|\b(want|like) to save\b|\bwill be lost\b|"
    r"\bsave (it|before)\b|\b(has|have) (been )?changed\b")
# "Close" and "Cancel" can also be the yes to such a question.
_ENDS = re.compile(
    r"\b(close|cancel|end) (my|your|the|this) (\w+ )?(account|subscription|order|booking|plan|"
    r"membership|reservation|appointment)\b")
_LOOKS = re.compile(
    r"(dark|light|colou?r) mode|dark|light|themes?|(accent )?colou?rs?|(accent|background) colou?r|"
    r"(screen )?brightness|night light|(system |master |main |output )?volume|wallpaper|"
    r"(desktop )?background|text size|choose your mode"
)
# Entries that only open a page of Settings. Others could be a choice, such as "Never".
_SETTINGS_PAGES = re.compile(
    r"home|system|bluetooth & devices|network & internet|personali[sz]ation|apps|accounts|"
    r"time & language|gaming|accessibility|privacy & security|windows update|display|sound|"
    r"notifications|power( & battery)?|storage|multitasking|about|background|colou?rs|themes|"
    r"lock screen|taskbar|fonts|start|date & time|language & region|typing|mouse|touchpad|"
    r"printers & scanners|installed apps|default apps|wi ?fi|ethernet|vpn|text size|magnifier")
_SECTIONS = re.compile(
    r"all|overview|details|description|specifications?|specs|features|reviews?|ratings|questions|"
    r"images|photos|videos|news|maps|web|home|about|info(rmation)?|results|schedule|table|stats|"
    r"article|read|view history|talk|summary|lineups|matches|posts|hourly|today|tomorrow|weekly")
_HARMLESS_APPS = {"calculator", "clock", "weather"}
_SETTINGS = re.compile(r"systemsettings|immersivecontrolpanel|^control$")

_SECRET_NAME = re.compile(
    r"pass\s*(word|code|phrase|key)|passwd|\bpwd\b|\bpin\b(?! ?code)|\botp\b|one.?time|"
    r"(security|verification|sms|2fa|auth\w*|log ?in|sign ?in) ?code|\bcv[cv]\d?\b|"
    r"card ?(number|no\b)|(credit|debit) ?card|\biban\b|account ?(number|no\b)|"
    r"routing ?number|sort ?code|aadhaa?r|\bssn\b|social security|passport|\bsecret\b|"
    r"api ?key|private ?key|(recovery|seed|backup) ?(key|phrase|codes?|words)",
    re.I,
)


def is_secret_name(text: str) -> bool:
    """Whether a field with this name holds a password, a code or a number worth stealing."""
    return bool(_SECRET_NAME.search(plain_name(text)) or _SECRET_NAME.search(text))


def plain_name(name: str) -> str:
    """A name as a person reads it: "BUY_NOW" and "BuyNow" are both "buy now"."""
    name = unicodedata.normalize("NFKC", name)
    name = "".join(c for c in name if unicodedata.category(c) != "Cf")  # invisible signs
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    name = "".join(
        c for c in unicodedata.normalize("NFD", name) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[_\-\u2010-\u2015/|\u2022\u00b7]+", " ", name).casefold().split())


def _is_disguised(name: str) -> bool:
    """A word with letters of two alphabets, which looks like another word."""
    for word in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFKC", name)):
        alphabets = {unicodedata.name(c, "?").split()[0] for c in word if c.isalpha()}
        if "LATIN" in alphabets and alphabets & {"CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE"}:
            return True
    return False


def _is_foreign(name: str) -> bool:
    """Letters of an alphabet in which the risky words are not known here."""
    return any(c.isalpha() and not unicodedata.name(c, "?").startswith("LATIN") for c in name)


def _as_read(name: str) -> str:
    """The plain name, also of "P A Y" and "delete4ever"."""
    name = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", plain_name(name))
    return re.sub(r"(?<!\w)(?:[a-z] ){2,}[a-z](?!\w)", lambda m: m[0].replace(" ", ""), name)


def risky_address(address: str) -> bool:
    """Whether only visiting this address may already do something, such as logging out."""
    parts = urlsplit(address)
    path = [_piece(piece) for piece in re.split(r"[/;]", parts.path) if piece]
    queries = [piece.partition("=") for piece in parts.query.split("&") if piece]
    special = [v for _, _, v in queries] + path
    if any(piece.casefold().startswith("special:") and _CLEAR_ACTS.search(_piece(piece))
           for piece in special):
        return True  # such as Special:UserLogout in a wiki
    if "wiki" in path:
        path = path[:path.index("wiki")]
    about = next((n for n, piece in enumerate(path) if piece in _TEXTS), len(path))
    # Below a help page "cancel order" is a headline, but "delete/5" still acts.
    with_number = bool(queries) or any(piece.isdigit() for piece in path)
    if with_number and any(" " not in p and _ACTS.fullmatch(p) for p in path[about:]):
        return True
    pieces = path[:about] + [_piece(p) for p in re.split(r"[/&?=]", parts.fragment)]
    pieces += [_piece(key) for key, _, _ in queries]
    pieces += [_piece(value) for key, _, value in queries if _ACTION_KEY.fullmatch(key.lower())]
    if any(_ACTS.fullmatch(piece) or _acts_clearly(piece) for piece in pieces):
        return True
    return about == len(path) and bool(_ACTS.fullmatch(" ".join(path[-2:])))  # as in cart/add


def _piece(text: str) -> str:
    """One part of an address in plain words, without an ending such as ".php"."""
    return plain_name(re.sub(r"\.\w{2,5}$", "", unquote_plus(text)))


def _acts_clearly(piece: str) -> bool:
    words = piece.split()
    # A long piece is the headline of an article.
    return len(words) <= 4 and words[:1] != ["how"] and bool(_CLEAR_ACTS.search(piece))


def is_settings(view: View, programs: Iterable[str]) -> bool:
    """Windows Settings, also when it has another name in another language."""
    return view.place.casefold() == "settings" or any(
        _SETTINGS.search(name.casefold()) for name in programs)


def _nearby(item: Item, view: View, on_web: bool) -> list[str]:
    """What stands right before this item, and the title if this is a small window of its own."""
    place = next((n for n, i in enumerate(view.items) if i is item), len(view.items))
    before = [i for i in view.items[:place] if i.kind in ("text", "heading")]
    heading = next((i for i in reversed(before) if i.kind == "heading"), None)
    # A question can stand above a few lines that explain it.
    texts = [i.name for n, i in enumerate(before) if n >= len(before) - 4 or i is heading
             or n >= len(before) - 12 and i.name.rstrip().endswith("?")]
    # The title of a page or of a note is about something else.
    if not on_web and len(view.items) <= 12 and not any(i.can_write for i in view.items):
        texts.insert(0, view.title)
    return [text for text in texts if text.strip()]


def _is_clear_action(name: str) -> bool:
    """ "Delete my account" and "Buy now", but not "Order history" or "How to connect"."""
    found = [match[0] for match in _RISKY.finditer(name)]
    rest = set(re.findall(r"\w+", _RISKY.sub(" ", name)))
    return rest <= _FILLER and not all(_NOUNS.fullmatch(one) for one in found)


def judge_press(item: Item, view: View, on_web: bool, settings: bool = False) -> Verdict:
    """What pressing this item in this view needs."""
    name = _as_read(item.name)
    if item.secret or not name:
        return Verdict(OWNER, "It is private." if item.secret else "It does not say what it does.")
    if _is_disguised(item.name):
        return Verdict(OWNER, "Its name is written in a misleading way.")
    if item.address and risky_address(item.address):
        return Verdict(OWNER, "This link may do more than open a page.")
    risky = bool(_RISKY.search(name))
    here = view.address.split("#")[0]  # empty in a window that a page has just opened
    if item.address and here and item.address.split("#")[0] != here:
        says_both = len(name.split()) <= 4 and _CLEAR_ACTS.search(_piece(item.address))
        if risky and (_is_clear_action(name) or says_both):
            return Verdict(OWNER, "This link may do more than open a page.")
        unclear = risky or _is_foreign(name) or _BARE.fullmatch(name)
        return Verdict(ASK if unclear else FREE)
    # From here on it is a button, also if the page calls it a link.
    return _judge_button(item, name, view, on_web, settings)


def _judge_button(item: Item, name: str, view: View, on_web: bool, settings: bool) -> Verdict:
    if item.sends:
        return Verdict(OWNER, "It sends a form.")
    near = _nearby(item, view, on_web)
    around = plain_name(" ".join(near))
    in_known_app = not on_web and view.place.casefold() in _HARMLESS_APPS
    if _HARMLESS.fullmatch(name) and name not in ("go", "next"):
        return Verdict(FREE)
    if in_known_app and name == "clear all memory":
        return Verdict(FREE)
    if _RISKY.search(name):
        return Verdict(OWNER, "This can have effects that cannot be undone.")
    if _BARE.fullmatch(name):
        if _AWAY.fullmatch(name) and _UNSAVED.search(around):
            return Verdict(OWNER, "Something that was not saved could be lost.")
        if _ENDS.search(around) or not _BACK_OUT.fullmatch(name) and _RISKY.search(around):
            return Verdict(OWNER, "It answers a question with effects that cannot be undone.")
        if settings:
            return _judge_setting(name)
        if name == "next" and on_web:
            return Verdict(FREE)
        words = " / ".join(text[:80] for text in near).replace('"', "'")
        return Verdict(ASK, f'Next to it stands: "{words}"' if words else "")
    if settings:
        if item.state.replace("selected", "") or item.kind not in ("item", "tab", "link"):
            return _judge_setting(name)
        # Another entry may be a choice, such as "Never".
        return Verdict(FREE) if _SETTINGS_PAGES.fullmatch(name) else _judge_setting(name)
    if _is_foreign(name):
        return Verdict(OWNER if on_web else ASK, "I can't judge this name.")
    if on_web:
        shows = item.kind == "tab" and (item.state == "selected" or _SECTIONS.fullmatch(name))
        return Verdict(FREE if shows else ASK)
    if in_known_app and item.kind in ("button", "item", "tab"):
        return Verdict(FREE)
    if item.kind == "menu" and name in ("file", "edit", "view", "help", "insert"):
        return Verdict(FREE)
    return Verdict(ASK)


def _judge_setting(name: str) -> Verdict:
    """Only how things look and sound may be changed with a yes."""
    if _LOOKS.fullmatch(name):
        return Verdict(ASK)
    return Verdict(OWNER, "This setting may protect you or the laptop.")


def judge_choose(item: Item, choice: str, settings: bool = False) -> Verdict:
    """What picking this entry of a list needs."""
    found = [match[0] for match in _RISKY.finditer(
        f"{_as_read(item.name)} . {_as_read(choice)}")]
    # "Most recent post" and "Like new" are only ways to sort or describe.
    acts = not all(_NOUNS.fullmatch(one) for one in found)
    if item.secret or _is_disguised(f"{item.name} {choice}") or acts:
        return Verdict(OWNER, "This can have effects that cannot be undone.")
    return _judge_setting(plain_name(item.name)) if settings else Verdict(ASK)


def judge_write(
    item: Item, text: str, task: str, enter: bool, settings: bool = False
) -> Verdict:
    """What writing this text into this field needs. ``task``: only what the owner typed first."""
    if item.secret or is_secret_name(item.name):
        return Verdict(OWNER, "Aladdin does not fill in passwords, codes or card numbers.")
    if enter and item.sends:
        return Verdict(OWNER, "Pressing Enter there sends a form.")
    if settings and not is_search_field(item):
        return Verdict(OWNER, "This setting may protect you or the laptop.")
    if item.value.strip():
        return Verdict(ASK, "It replaces what is there now.")
    if not set(plain_words(text)) <= set(plain_words(task)):
        return Verdict(ASK, "These words are not all from your task.")
    return Verdict(FREE)


def is_search_field(item: Item) -> bool:
    return item.can_write and not item.sends and bool(
        re.search(r"\b(search|find)\b", item.name, re.I)
    )


def plain_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())
