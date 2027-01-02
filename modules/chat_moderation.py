# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Chat moderation filters: links, caps, spam and banned words (Twitch, Kick and YouTube chat).

Off until turned on in Chatbot → Moderation. Every message from someone who isn't exempt is
checked before it reaches the chat overlay; a message a filter catches is kept off the overlay
and Twitch is asked to delete it, time the chatter out or ban them (the filter's action). With
**Warn first**, someone's first catch within 10 minutes only deletes the message and warns.

Kick and YouTube messages go through the same filters (the event bus's gate): a caught one stays
off the overlay, runs no commands and doesn't count anywhere. That is all on Kick, where nothing
is deleted and nobody is warned. On YouTube the filter's action and the warning happen only with
``youtube_actions`` on; it is off by default, so filters set up for Twitch never start to ban
people on YouTube by themselves.

* **Links**: any web address except allowed sites. Mods can ``!permit name`` to let one person
  post links for a short time.
* **Caps**: messages of at least *min length* letters that are mostly capitals.
* **Spam**: the same message repeated, too many emotes, too many symbols, or very long messages.
* **Banned words**: one word or phrase per line; ``*`` matches any letters (``bad*``).

The broadcaster and moderators are never filtered; VIPs and subscribers (on YouTube: members)
can be exempted.
Moderation runs as the broadcaster account (its sign-in already allows deleting messages and
banning). Settings are saved under ``Chatbot/Moderation``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from .broadcast import chat_of, say_in_chat
from .coerce import dataclass_from, truncated_int_or as _int
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

DB_PATH = "Chatbot/Moderation"
ACTIONS = ("delete", "timeout", "ban", "warn")
FILTERS = ("links", "caps", "spam", "words")
FILTER_LABELS = {"links": "Links", "caps": "Caps", "spam": "Spam", "words": "Banned words"}
WARN_WINDOW_S = 600
RECENT_LIMIT = 50

_URL_RE = re.compile(
    r"(?:https?://|www\.)\S+|\b(?:[a-z0-9-]+\.)+(?:com|net|org|tv|gg|io|ly|me|co|uk|de|ru|xyz|info|live|app|link|"
    r"shop|store|site|online|click|top|stream|be|us|ca|au|fr|es|it|nl|pl|br|jp|cn|in|so|to|fm|am|cc|ws|biz|"
    r"gl|sh|dev)\b(?:/\S*)?",
    re.IGNORECASE,
)
_SCHEME_RE = re.compile(r"^https?://", re.IGNORECASE)


@dataclass
class FilterSettings:
    enabled: bool = False
    action: str = "delete"          # delete | timeout | ban | warn
    timeout_seconds: int = 60
    message: str = ""               # chat warning; {user} = their name. Empty = silent


@dataclass
class LinkSettings(FilterSettings):
    message: str = "{user}, please ask before posting links."
    allowed: str = "clips.twitch.tv, twitch.tv, youtube.com, youtu.be"
    permit_command: str = "permit"
    permit_seconds: int = 60


@dataclass
class CapsSettings(FilterSettings):
    message: str = "{user}, please ease up on the caps."
    min_letters: int = 15
    max_percent: int = 70


@dataclass
class SpamSettings(FilterSettings):
    message: str = "{user}, please don't spam."
    repeat_count: int = 3           # the same message this many times ...
    repeat_window_s: int = 30       # ... within this many seconds (0 = off)
    max_emotes: int = 15            # 0 = off
    max_symbols_percent: int = 60   # 0 = off (only for messages of 10+ characters)
    max_length: int = 400           # 0 = off


@dataclass
class WordSettings(FilterSettings):
    action: str = "timeout"
    timeout_seconds: int = 600
    message: str = ""
    words: str = ""                 # one per line; * matches any letters


@dataclass
class ModerationSettings:
    enabled: bool = False
    warn_first: bool = True
    exempt_vips: bool = True
    exempt_subs: bool = False
    youtube_actions: bool = False   # delete, time out, ban and warn on YouTube too
    links: LinkSettings = field(default_factory=LinkSettings)
    caps: CapsSettings = field(default_factory=CapsSettings)
    spam: SpamSettings = field(default_factory=SpamSettings)
    words: WordSettings = field(default_factory=WordSettings)


def _sub(cls: Any, raw: Any) -> Any:
    obj = dataclass_from(cls, raw)
    if obj.action not in ACTIONS:
        obj.action = "delete"
    return obj


def settings_from_dict(raw: Any) -> ModerationSettings:
    s = ModerationSettings()
    if not isinstance(raw, dict):
        return s
    for key in ("enabled", "warn_first", "exempt_vips", "exempt_subs", "youtube_actions"):
        if key in raw:
            setattr(s, key, bool(raw[key]))
    s.links = _sub(LinkSettings, raw.get("links"))
    s.caps = _sub(CapsSettings, raw.get("caps"))
    s.spam = _sub(SpamSettings, raw.get("spam"))
    s.words = _sub(WordSettings, raw.get("words"))
    return s


def _host_allowed(host: str, allowed: List[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == a or host.endswith("." + a) for a in allowed)


def find_links(text: str) -> List[str]:
    return [m.group(0) for m in _URL_RE.finditer(text or "")]


def _split_host(link: str) -> Tuple[str, str]:
    """(site a browser would open, text that only sticks to the link and isn't part of it)."""
    rest = _SCHEME_RE.sub("", link)
    authority = re.split(r"[/\\?#]", rest, maxsplit=1)[0]  # browsers read a backslash as a slash
    # Everything before an @ is a user name: https://twitch.tv@evil.example opens evil.example.
    site = authority.rsplit("@", 1)[-1]
    host = re.match(r"[^\s,;:!|*'\"()<>\[\]{}]*", site).group(0)
    after = re.sub(r"^:\d+", "", site[len(host):])
    host = host.lower().rstrip(".")
    return host.removeprefix("www."), after + rest[len(authority):] if after else ""


def _allowed_sites(allowed_csv: str) -> List[str]:
    """Site names from the setting, which people also fill with whole links."""
    sites = (_split_host(a.lstrip("*."))[0] for a in re.split(r"[,\s]+", allowed_csv or ""))
    return [s for s in sites if s]


def disallowed_links(text: str, allowed_csv: str) -> List[str]:
    allowed = _allowed_sites(allowed_csv)
    out = []
    todo = find_links(text)
    while todo:
        link = todo.pop(0)
        host, stuck = _split_host(link)
        if not _host_allowed(host, allowed):
            out.append(link)
        elif stuck:
            todo[:0] = find_links(stuck)
    return out


def caps_percent(text: str) -> Tuple[int, int]:
    """(letters, percent of them that are capitals)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0, 0
    upper = sum(1 for c in letters if c.isupper())
    return len(letters), round(upper * 100 / len(letters))


def word_patterns(words_text: str) -> List[re.Pattern]:
    pats = []
    for line in str(words_text or "").splitlines():
        word = line.strip()
        if not word.strip("* "):
            continue  # only * would match every message
        body = r"\w*".join(re.escape(part) for part in word.split("*"))
        pats.append(re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE))
    return pats


def _emote_count(message_data: Dict[str, Any]) -> int:
    frags = message_data.get("fragments")
    if isinstance(frags, list):
        return sum(1 for f in frags if isinstance(f, dict) and (f.get("emote") or f.get("type") == "emote"))
    emotes = str(message_data.get("emotes") or "")
    return sum(len(part.split(":", 1)[1].split(",")) for part in emotes.split("/") if ":" in part)


def _symbol_percent(text: str) -> int:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0
    return round(sum(1 for c in chars if not c.isalnum()) * 100 / len(chars))


def _chatbot_user_id() -> str:
    import sys

    chatbot = sys.modules.get("modules.chatbot")
    api = getattr(chatbot, "chatbot_api", None) if chatbot else None
    return str(getattr(api, "user_id", "") or "")


def _viewer(message_data: Dict[str, Any], name: Any = None) -> str:
    """Who wrote a message, by name and chat: the same name on two platforms is two people."""
    if name is None:
        name = message_data.get("user_login") or message_data.get("username")
    login = str(name or "").strip().lstrip("@").lower()
    platform = chat_of(message_data)
    return login if platform == "twitch" else f"{platform}:{login}"


@dataclass
class Verdict:
    filter: str
    action: str
    timeout_seconds: int
    reason: str
    reply: str
    warned_only: bool = False


class ChatModeration(StoredState):
    stored_name = "Chat moderation"
    stored_paths = (DB_PATH,)

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._lock = HubSafeRLock()
        self._clock = clock
        self.settings = ModerationSettings()
        self._permits: Dict[str, float] = {}                 # login -> expires
        self._history: Dict[str, Deque[Tuple[float, str]]] = {}  # user -> recent (time, folded text)
        self._warned: Dict[Tuple[str, str], float] = {}      # (user, filter) -> time
        self.recent: Deque[Dict[str, Any]] = deque(maxlen=RECENT_LIMIT)
        self._compiled_words: Tuple[str, List[re.Pattern]] = ("", [])
        self._tasks: Set["asyncio.Task[Any]"] = set()  # actions on their way to Twitch

    # -- storage -----------------------------------------------------------------

    def load(self) -> None:
        self._read_stored()

    def _apply_stored(self, raw: Any) -> None:
        self.settings = settings_from_dict(raw)

    def save(self, settings: ModerationSettings) -> bool:
        if not self._may_save():
            return False
        with self._lock:
            self.settings = settings_from_dict(asdict(settings))
        try:
            from . import database_manager

            return bool(database_manager.set_data(DB_PATH, asdict(self.settings)))
        except Exception:
            logger.error("Could not save moderation settings", exc_info=True)
            return False

    # -- checking ------------------------------------------------------------------

    def _exempt(self, message_data: Dict[str, Any]) -> bool:
        from .chatbot_core import user_permission_level

        user_id = str(message_data.get("user_id") or message_data.get("userid") or "")
        if user_id and chat_of(message_data) == "twitch" and user_id == _chatbot_user_id():
            return True  # the bot's own messages (links from commands and so on)
        level = user_permission_level(message_data)
        s = self.settings
        return (level in ("broadcaster", "moderator") or (level == "vip" and s.exempt_vips)
                or (level == "subscriber" and s.exempt_subs))

    def _words(self) -> List[re.Pattern]:
        text = self.settings.words.words
        if self._compiled_words[0] != text:
            self._compiled_words = (text, word_patterns(text))
        return self._compiled_words[1]

    def _handle_permit(self, message_data: Dict[str, Any], text: str) -> str:
        """``!permit name`` from a mod: lets that person post links in this chat for a while.

        Returns the answer for chat, or "" when the message isn't that.
        """
        from .chatbot_core import user_permission_level

        cmd = "!" + (self.settings.links.permit_command or "permit").strip().lstrip("!").lower()
        parts = text.split()
        if not parts or parts[0].lower() != cmd or len(parts) < 2:
            return ""
        if user_permission_level(message_data) not in ("broadcaster", "moderator"):
            return ""
        secs = max(5, _int(self.settings.links.permit_seconds, 60))
        # YouTube names can have spaces: everything typed after the command is tried as a name too.
        for name in {parts[1], " ".join(parts[1:])}:
            self._permits[_viewer(message_data, name)] = self._clock() + secs
        return f"{parts[1].lstrip('@')} can post a link in the next {secs} seconds."

    def check(self, message_data: Dict[str, Any], *, hide_only: bool = False) -> Optional[Verdict]:
        """The filter a message breaks (and what to do), or None. Never deletes or bans anything.

        *hide_only*: a message from the other channel of a shared chat. It is kept off the overlay, but
        its writer gets no warning and can't use !permit here.
        """
        self.load()
        s = self.settings
        if not s.enabled:
            return None
        text = str(message_data.get("message") or "")
        if not text.strip():
            return None
        platform = chat_of(message_data)
        permitted = ""
        if not hide_only:
            with self._lock:
                permitted = self._handle_permit(message_data, text.strip())
        if permitted:
            self._say(permitted, platform)  # not under the lock: Twitch's loop may be waiting for it
            return None
        with self._lock:
            if self._exempt(message_data):
                return None
            user = _viewer(message_data)
            now = self._clock()
            hit = self._first_hit(user, text, message_data, now)
            if hit is None:
                return None
            name, reason = hit
            f = getattr(s, name)
            verdict = Verdict(name, f.action, max(1, _int(f.timeout_seconds, 60)), reason,
                              str(f.message or "").replace("{user}", str(message_data.get("username") or user.partition(":")[2] or user)))
            if s.warn_first and not hide_only and f.action in ("timeout", "ban"):
                key = (user, name)
                last = self._warned.get(key)
                if last is None or now - last > WARN_WINDOW_S:
                    self._warned[key] = now
                    verdict.action, verdict.warned_only = "delete", True
            acts = platform == "twitch" or (platform == "youtube" and s.youtube_actions)
            self.recent.appendleft({"at": now, "user": message_data.get("username") or user, "filter": name,
                                    "action": verdict.action if acts else "hide", "reason": reason,
                                    "message": text[:200], "platform": platform})
            return verdict

    def _first_hit(self, user: str, text: str, message_data: Dict[str, Any], now: float) -> Optional[Tuple[str, str]]:
        s = self.settings
        if s.words.enabled:
            for pat in self._words():
                if pat.search(text):
                    return "words", "banned word"
        if s.links.enabled and disallowed_links(text, s.links.allowed):
            if self._permits.get(user, 0) >= now:
                self._permits.pop(user, None)  # one link per permit
            else:
                return "links", "link"
        if s.caps.enabled:
            letters, pct = caps_percent(text)
            if letters >= max(1, _int(s.caps.min_letters, 15)) and pct >= _int(s.caps.max_percent, 70):
                return "caps", f"{pct}% capitals"
        if s.spam.enabled:
            sp = s.spam
            if sp.max_length and len(text) > _int(sp.max_length):
                return "spam", "very long message"
            if sp.max_emotes and _emote_count(message_data) > _int(sp.max_emotes):
                return "spam", "too many emotes"
            if sp.max_symbols_percent and len(text.strip()) >= 10 and _symbol_percent(text) >= _int(sp.max_symbols_percent):
                return "spam", "too many symbols"
            if sp.repeat_count and sp.repeat_window_s:
                folded = " ".join(text.casefold().split())
                if len(self._history) > 1000:
                    self._history = {u: h for u, h in self._history.items()
                                     if h and now - h[-1][0] <= _int(sp.repeat_window_s)}
                hist = self._history.setdefault(user, deque(maxlen=20))
                while hist and now - hist[0][0] > _int(sp.repeat_window_s):
                    hist.popleft()
                hist.append((now, folded))
                if sum(1 for _t, m in hist if m == folded) >= max(2, _int(sp.repeat_count, 3)):
                    return "spam", "repeated message"
        return None

    # -- acting --------------------------------------------------------------------

    def _say(self, text: str, platform: str = "twitch") -> None:
        say_in_chat(text, "Moderation", None if platform == "twitch" else (platform,))

    def act_on_youtube(self, verdict: Verdict, message_data: Dict[str, Any]) -> None:
        """Do on YouTube what the filter says, when that is turned on. Returns at once: a lane does it."""
        if not self.settings.youtube_actions:
            return
        from .events.lanes import get_lane

        data = dict(message_data)
        get_lane("youtube-moderation").submit(lambda: self._enforce_on_youtube(verdict, data))

    def _enforce_on_youtube(self, verdict: Verdict, message_data: Dict[str, Any]) -> bool:
        ok = True
        if verdict.action != "warn":
            try:
                from . import youtube

                ok = bool(youtube.moderate_chat(
                    verdict.action, message_id=str(message_data.get("id") or message_data.get("twmsgid") or ""),
                    user_id=str(message_data.get("user_id") or message_data.get("userid") or ""),
                    seconds=verdict.timeout_seconds if verdict.action == "timeout" else 0))
            except Exception as exc:
                ok = False
                logger.warning("YouTube moderation action %s failed: %s", verdict.action, exc)
        if verdict.reply:
            self._say(verdict.reply + (" (warning)" if verdict.warned_only else ""), "youtube")
        return ok

    async def enforce(self, verdict: Verdict, message_data: Dict[str, Any]) -> bool:
        """Delete / time out / ban on Twitch, then post the warning. True when Twitch agreed."""
        from . import chatbot_lookups as cl

        ok = True
        bid = cl.broadcaster_id()
        user_id = str(message_data.get("user_id") or message_data.get("userid") or "")
        msg_id = str(message_data.get("id") or message_data.get("twmsgid") or "")
        try:
            if verdict.action in ("delete", "warn") or verdict.warned_only:
                if msg_id and verdict.action != "warn":
                    await cl.helix_request("DELETE", f"{cl.HELIX}/moderation/chat",
                                           {"broadcaster_id": bid, "moderator_id": bid, "message_id": msg_id})
            elif verdict.action in ("timeout", "ban") and user_id:
                body: Dict[str, Any] = {"user_id": user_id, "reason": f"Mycelian chat filter: {verdict.reason}"[:500]}
                if verdict.action == "timeout":
                    body["duration"] = max(1, min(1209600, int(verdict.timeout_seconds)))
                await cl.helix_request("POST", f"{cl.HELIX}/moderation/bans",
                                       {"broadcaster_id": bid, "moderator_id": bid}, json_data={"data": body})
        except Exception as exc:
            ok = False
            logger.warning("Moderation action %s failed: %s", verdict.action, exc)
        reply = verdict.reply
        if verdict.warned_only and reply:
            reply += " (warning)"
        await asyncio.to_thread(self._say, reply)
        return ok

    def handle(self, message_data: Dict[str, Any]) -> Optional[Verdict]:
        """Check a message and, when a filter catches it, schedule the Twitch action.

        Call from the Twitch chat handler (on its event loop). Returns the verdict so the caller
        can keep the message off the overlay.
        """
        try:
            verdict = self.check(message_data)
        except Exception:
            logger.error("Moderation check failed", exc_info=True)
            return None
        if verdict is None:
            return None
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self.enforce(verdict, dict(message_data)))
            # The loop only keeps a weak reference: without this one the action could vanish half-way.
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except RuntimeError:
            logger.debug("No running loop for moderation; action skipped")
        return verdict


_instance: Optional[ChatModeration] = None
_instance_lock = HubSafeLock()


def get_moderation() -> ChatModeration:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = ChatModeration()
        return _instance
