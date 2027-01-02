# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Which database paths are folders and which are documents.

The local file and MongoDB keep one row per path and only find a path that was written exactly.
Firebase keeps one tree, in which a folder (``BotData``) and a document (``AppSettings``) look the
same. :func:`split_node` cuts a Firebase tree into the paths the app reads, so copying it to
another database loses nothing.

A new path with a slash in it needs its folder in ``FOLDERS``; a new one without a slash belongs in
``DOCUMENTS``. ``tests/modules/test_database_paths.py`` checks that for every path in the code.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, Tuple

# Paths that only hold other paths. Each child is a document, unless it is a folder itself.
FOLDERS = frozenset({
    "Alerts", "Alerts/AlertStorage", "Alerts/Settings", "App", "Archipelago", "Backup", "Bingo", "BotData",
    "Chatbot", "Chatbot/MiniGames", "Chatbot/QA", "Chatbot/SongRequests", "Connectors", "GameHooks", "HeartRate",
    "Kick", "LiveSplit", "NowPlaying", "OverlayLooks", "PSNGameData", "PSNGameData/games", "RetroAchievements",
    "SmartLights", "Soundboard", "Spotify", "Streams", "Twitch", "VTubeStudio",
})

# Documents at the top. Anything else at the top was stored by an overlay.
DOCUMENTS = frozenset({
    "ActivityFeedView", "AppSettings", "ChatbotData", "DatabaseSettings", "DiscordData", "DonationIntegrations",
    "OBSData", "PSNSettings", "SpotifyData", "SteamSettings", "TwitchData", "YouTubeData",
    "chatbot_custom_variables", "connectors", "connectors_layout", "statistics",
})


def _children(node: Any) -> Iterator[Tuple[str, Any]]:
    if isinstance(node, dict):
        yield from ((str(key), value) for key, value in node.items())
    else:  # Firebase returns a list when the keys are 0, 1, 2…
        yield from ((str(i), value) for i, value in enumerate(node) if value is not None)


def split_node(path: str, node: Any) -> Dict[str, Any]:
    """The documents in *node*, the Firebase tree at *path*: ``{path: document}``."""
    if path in FOLDERS and isinstance(node, (dict, list)):
        rows: Dict[str, Any] = {}
        for key, child in _children(node):
            rows.update(split_node(f"{path}/{key}", child))
        return rows
    rows = {path: node}
    if "/" not in path and path not in DOCUMENTS and isinstance(node, dict):
        # An overlay picks its own paths, so this can be a document or a folder: keep both.
        rows.update((f"{path}/{key}", child) for key, child in _children(node) if isinstance(child, (dict, list)))
    return rows
