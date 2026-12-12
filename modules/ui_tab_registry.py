# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The one list of the app window's tabs: labels, icons and order.

Main tabs, Settings sub-tabs and Chatbot sub-tabs used to be spelled out separately
in the window shell, the tab-visibility helpers, the slide-order helpers and the
Settings builder. Adding or renaming a tab now means editing this file only; the
builders stay where they are and are looked up by label.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Tuple


@dataclass(frozen=True)
class TabSpec:
    label: str
    icon: str = ""
    # A service key (twitch, obs, …) uses that service's brand mark as the icon.
    service: str = ""

    def tab_icon(self) -> str:
        """The icon string to pass to ``ui.tab``."""
        if self.service:
            from .uiwindows.service_brand_icons import service_tab_icon

            return service_tab_icon(self.service)
        return self.icon


MAIN_TABS: Tuple[TabSpec, ...] = (
    TabSpec("Activity Feed", "dynamic_feed"),
    TabSpec("Alerts", "notifications_active"),
    TabSpec("Source Settings", "tune"),
    TabSpec("Source Controls", "smart_button"),
    TabSpec("Connectors", "hub"),
    TabSpec("Chatbot", "smart_toy"),
    TabSpec("Spore Studio", "brush"),
    TabSpec("Games Tracker", "sports_esports"),
    TabSpec("Settings", "settings"),
)

SETTINGS_TABS: Tuple[TabSpec, ...] = (
    TabSpec("Twitch", service="twitch"),
    TabSpec("OBS", service="obs"),
    TabSpec("PSN", service="psn"),
    TabSpec("Steam", service="steam"),
    TabSpec("Spotify", service="spotify"),
    TabSpec("YouTube", service="youtube"),
    TabSpec("Kick", service="kick"),
    TabSpec("Streamlabs", service="streamlabs"),
    TabSpec("StreamElements", service="streamelements"),
    TabSpec("Discord", service="discord"),
    TabSpec("Heart Rate", "favorite"),
    TabSpec("Archipelago", "public"),
    TabSpec("Game Hooks", "memory"),
    TabSpec("Games Tracker", "emoji_events"),
    TabSpec("Database", "storage"),
    TabSpec("Statistics", "analytics"),
    TabSpec("Theme", "palette"),
    TabSpec("App Settings", "tune"),
    TabSpec("About", "info"),
)

CHATBOT_TABS: Tuple[TabSpec, ...] = (
    TabSpec("Commands", "terminal"),
    TabSpec("Events", "celebration"),
    TabSpec("Quotes", "format_quote"),
    TabSpec("Greetings", "waving_hand"),
    TabSpec("Giveaways", "redeem"),
    TabSpec("Polls", "poll"),
    TabSpec("Predictions", "insights"),
    TabSpec("Q&A", "forum"),
    TabSpec("Games", "sports_esports"),
    TabSpec("Songs", "queue_music"),
    TabSpec("Queue", "groups"),
    TabSpec("Moderation", "shield"),
    TabSpec("Ads", "campaign"),
)


def labels(specs: Iterable[TabSpec]) -> List[str]:
    return [spec.label for spec in specs]


MAIN_TAB_LABELS: List[str] = labels(MAIN_TABS)
SETTINGS_TAB_LABELS: List[str] = labels(SETTINGS_TABS)
CHATBOT_TAB_LABELS: List[str] = labels(CHATBOT_TABS)
