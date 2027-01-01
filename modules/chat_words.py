# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The words chat uses most, and who gets mentioned and answered.

Messages are never stored. Words are only added up per day, without who said them. Commands, links,
names, emotes and the most common words of some languages are left out. The user can switch the
counting of words off on the Statistics page.
"""

from __future__ import annotations

import logging
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import emote_stats, statistics_store as store
from .viewer_directory import top_viewers, without_platforms, without_viewers

logger = logging.getLogger(__name__)

TABLES = (
    "CREATE TABLE IF NOT EXISTS chat_words (day TEXT NOT NULL, platform TEXT NOT NULL, word TEXT NOT NULL, uses INTEGER NOT NULL, "
    "PRIMARY KEY (day, platform, word)) WITHOUT ROWID",
    # Somebody was mentioned with @ or answered with a reply. "viewer" is that person.
    "CREATE TABLE IF NOT EXISTS chat_ties (timestamp REAL NOT NULL, viewer INTEGER NOT NULL, platform TEXT NOT NULL, kind TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_chat_ties ON chat_ties(kind, timestamp, viewer, platform)",
)

SHORTEST, LONGEST = 3, 24
RARE_AFTER_DAYS = 60  # words used once on a day are dropped after this long, so the table stays small
_LINK = re.compile(r"\S*(?:://|www\.)\S*|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|tv|gg|io|me|co|be|ly|app|dev|nl|de|fr|uk)\b\S*", re.IGNORECASE)
_MENTION = re.compile(r"@(\w{2,40})")
_WORD = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*")

# Words that say nothing about a channel: the most frequent ones of several languages.
COMMON: Set[str] = set("""
the and that have for not with you this but his from they say her she will one all would there their what out about who get which
when make can like time just him know take into your some could them see other than then now look only come its over also back after
use how our work well way even new want because any these give most are was were been has had did does doing done being is it's i'm
don't can't that's you're i've didn't doesn't isn't wasn't he's she's we're they're there's what's let's won't i'll you'll got too very
why where here yes yeah yep nope okay more much many still again really gonna wanna thats dont cant youre didnt ive ill lets off got
may should might must those every own same such through before while down under between both few

der die das und ist nicht ich sie mit ein eine den dem des auch auf aus bei bin bist dann dass denn dir doch durch einen einem einer
für hab habe haben hat hier ihm ihr immer ist ja kann kein keine mal man mehr mich mir muss nach nein noch nur oder schon sehr sein
sich sind soll über uns vom von vor war warum was weil wenn wer wie wir wird wurde zum zur aber als alle also

het een van dat niet zijn met voor hij aan maar ook dan zou wel naar heb hebben heeft deze die dit wat als bij nog uit kan wordt
geen meer werd jij wij zij ons haar mijn jouw moet gaat gewoon echt waar hoe waarom omdat

les des une est pas que qui dans pour sur avec plus par mais ils elle vous nous tout son ses cette ces sont être avoir fait comme
bien aussi moi toi lui leur ont était c'est j'ai t'as n'est mon ton quoi donc très

que los las una por con para como más pero sus está este esta todo muy bien son ser tiene hay porque cuando también yo tú qué sin
sobre hasta desde eso ese esa fue era

não uma com por mais como mas foi ele ela você isso esse essa tem seu sua muito quando também só pelo pela até são está

che non per una sono con del della come più anche questo questa hai è ho gli nel
""".split())


def words(text: str, platform: str, catalog: Any) -> List[str]:
    """The words of a message that count."""
    text = text.strip()
    if text.startswith("!"):
        return []
    text = _MENTION.sub(" ", _LINK.sub(" ", text))
    found = []
    for token in text.split():
        if catalog.find(token, platform) is not None:
            continue
        for word in _WORD.findall(token):
            word = word.lower().replace("\u2019", "'")
            if SHORTEST <= len(word) <= LONGEST and word not in COMMON and len(set(word)) > 1:
                found.append(word)
    return found


def counting_words() -> bool:
    from . import dataobjects

    return bool(getattr(dataobjects.state_manager.get_app_settings(), "statistics_chat_words", True))


def count(manager: Any, messages: Iterable[Any]) -> None:
    catalog, with_words, own = emote_stats.get_catalog(), counting_words(), _own_keys(manager)
    used: Counter = Counter()
    ties: List[Tuple[float, int, str, str]] = []
    for m in messages:
        _marked, plain = emote_stats.split_marked(m.platform, m.text, m.fragments)
        if with_words and not m.text.lstrip().startswith("!"):
            day = datetime.fromtimestamp(m.when).date().isoformat()
            used.update((day, m.platform, word) for word in words(plain, m.platform, catalog))
        ties += [(m.when, key, m.platform, kind) for key, kind in _ties(manager, m) if key != m.viewer and key not in own]
    if not used and not ties:
        return

    def save(conn: Any) -> None:
        conn.executemany("INSERT INTO chat_words (day, platform, word, uses) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (day, platform, word) DO UPDATE SET uses = uses + excluded.uses", [(*k, n) for k, n in used.items()])
        conn.executemany("INSERT INTO chat_ties (timestamp, viewer, platform, kind) VALUES (?, ?, ?, ?)", ties)

    store.write(manager, save)


def _ties(manager: Any, message: Any) -> Set[Tuple[int, str]]:
    """(viewer key, kind) of everybody a message mentions or answers, each once. Only viewers that are known."""
    people, found = manager.viewers, set()
    user_id, name = message.reply_to
    answered = (people.by_id(message.platform, user_id) if user_id else None) or (people.find(name) if name else None)
    if answered is not None:
        found.add((answered.key, "reply"))
    by_id = [str(f.get("user_id") or "") for f in message.fragments if f.get("type") == "mention"]
    if any(by_id):
        mentioned = [people.by_id(message.platform, i) for i in by_id if i]
    else:
        mentioned = [people.find(n) for n in set(_MENTION.findall(message.text))]
    # A reply on Twitch starts with the name of who it answers: that isn't a mention of its own.
    found |= {(v.key, "mention") for v in mentioned if v is not None and v is not answered}
    return found


def _own_keys(manager: Any) -> Set[int]:
    """The streamer: nearly every mention is about them."""
    found = set()
    try:
        from . import chatbot_lookups
        from .kick_service import get_kick_service

        for platform, user_id in (("twitch", chatbot_lookups.broadcaster_id()), ("kick", get_kick_service().settings.broadcaster_user_id)):
            viewer = manager.viewers.by_id(platform, user_id) if user_id else None
            if viewer is not None:
                found.add(viewer.key)
    except Exception:
        logger.debug("The channel's own accounts are not known", exc_info=True)
    return found


def tidy(manager: Any) -> None:
    """Drop words that were used once on a day long ago."""
    before = (date.today() - timedelta(days=RARE_AFTER_DAYS)).isoformat()
    store.write(manager, lambda conn: conn.execute("DELETE FROM chat_words WHERE uses = 1 AND day < ?", (before,)))


def forget(manager: Any) -> None:
    """Delete every counted word."""
    store.write(manager, lambda conn: conn.execute("DELETE FROM chat_words"))


# ----- reading ------------------------------------------------------------------------------


def top_words(manager: Any, rng: Any, limit: int, without: Sequence[str] = ()) -> List[Tuple[str, int]]:
    clause, params = without_platforms(without)
    rows = store.read(manager, f"SELECT word, SUM(uses) FROM chat_words WHERE day >= ? AND day <= ?{clause} GROUP BY word "
                      "ORDER BY 2 DESC, 1 LIMIT ?", (rng.start.date().isoformat(), rng.end.date().isoformat(), *params, limit))
    return [(str(w), int(n)) for w, n in rows]


def top_ties(manager: Any, rng: Any, kind: str, limit: int, without: Sequence[str] = (), hidden: Sequence[str] = ()) -> List[Dict[str, Any]]:
    """Who was mentioned ("mention") or answered ("reply") most."""
    clause, params = without_platforms(without)
    keep, excluded = without_viewers(manager.viewers, hidden)
    inner = f"SELECT viewer, COUNT(*) AS value FROM chat_ties WHERE kind = ? AND timestamp >= ? AND timestamp <= ?{clause} GROUP BY viewer"
    rows = store.read(manager, f"SELECT username, value FROM {top_viewers(inner)} WHERE {keep} ORDER BY value DESC, username LIMIT ?",
                      (kind, rng.start_ts, rng.end_ts, *params, *excluded, limit))
    return [{"username": name, "value": int(n)} for name, n in rows]


_tidied = float("-inf")


def tidy_daily(manager: Any) -> Optional[float]:
    global _tidied
    if time.monotonic() - _tidied > 86400:
        _tidied = time.monotonic()
        tidy(manager)
    return None
