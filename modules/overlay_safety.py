# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
What an overlay page may do with the app's saved data, and a repair for old chat overlays.

Overlay pages show text that viewers write and can come from other people, so a page that
was tricked into running foreign code must not reach the app's own settings. Overlays keep
their counters and state under their own names (``<template>/counters``, ``BitBoss/state``);
everything the app itself saves is off limits for them.
"""

import re
from typing import Any

# First part of every path the app saves, lower case. tests/modules/test_overlay_safety.py
# compares this with the code, so a new saved path can't be forgotten here.
APP_DATA_ROOTS = frozenset({
    "activityfeedview", "alerts", "app", "appsettings", "archipelago", "backup", "bingo", "botdata",
    "chatbot", "chatbot_custom_variables", "chatbotdata", "connectors", "connectors_layout",
    "databasesettings", "discorddata", "donationintegrations", "gamehooks", "heartrate", "kick",
    "livesplit", "nowplaying", "obsdata", "overlaylooks", "psngamedata", "psnsettings",
    "retroachievements", "smartlights", "soundboard", "spotify", "spotifydata", "statistics",
    "steamsettings", "streams", "twitch", "twitchdata", "vtubestudio", "youtubedata",
})


def overlay_may_save(path: Any) -> bool:
    """False for the app's own data, the whole database, and anything that isn't a path."""
    if not isinstance(path, str):
        return False
    parts = [part.strip() for part in re.split(r"[/\\]+", path) if part.strip()]
    if not parts:
        return False  # the root: an online database would replace everything
    # A template may carry the name of an app feature (archipelago, spotify); its counters are its own.
    if len(parts) == 2 and parts[1] == "counters":
        return True
    return parts[0].casefold() not in APP_DATA_ROOTS


# Chat and alert overlays up to 1.14.8 looked for their own emote pictures in the finished text
# and let a tag typed by a viewer through. Copies that users made with Duplicate still do.
_TRUSTS_TYPED_TAG = re.compile(
    r"(?P<var>part|previousWord)\.startsWith\('<img'\) && "
    r"(?P=var)\.(?:includes\('emote-img'\)|indexOf\('emote-img'\) !== -1)(?=\) ?\{)"
)
_OWN_TAG = (
    r""" && !/on[a-z]+\s*=/i.test(part.replace("""
    r"""/ onerror="(?:handleEmoteImageError\(this\)|this\.style\.display='none';)"/, ''))"""
)


def repair_typed_tags(html: str) -> str:
    """Served copies of the old chat and alert overlays treat a viewer's tag as text."""
    if "startsWith('<img')" not in html:
        return html
    # A word is always what the viewer typed; a part can be a picture the overlay made.
    return _TRUSTS_TYPED_TAG.sub(
        lambda m: "false" if m["var"] == "previousWord" else m[0] + _OWN_TAG, html)
