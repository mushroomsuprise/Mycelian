# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Features that remember an overlay by its name, and how they follow a rename.

Connectors, alerts tied to an overlay, polls and predictions. Scenes and Spore Studio templates
follow in ``spore_studio``; what an overlay's own files hold is in ``overlay_names.py``.
"""

from __future__ import annotations

import logging
from typing import Callable, Dict, List, Mapping, Tuple

logger = logging.getLogger(__name__)

# The app looks these up under their own name: their settings, and the events it sends them.
FIXED_OVERLAYS = frozenset({
    "activity_feed", "ads_dock", "alerts", "chat", "factorio", "ff7", "queue_dock", "source_controls", "stream_health",
})


def has_fixed_name(name: str) -> bool:
    """True for an overlay that stops working under another name."""
    return str(name or "").strip().lower() in FIXED_OVERLAYS


def _connectors(old: str, new: str, events: Mapping[str, str]) -> bool:
    from .connector_manager import get_manager

    return get_manager().rename_overlay(old, new, events)


def _alerts(old: str, new: str, _events: Mapping[str, str]) -> bool:
    from .alert_template_ties import rename_ties

    return rename_ties(old, new)


def _polls(old: str, new: str, _events: Mapping[str, str]) -> bool:
    from .poll_manager import get_poll_manager

    return get_poll_manager().rename_template(old, new)


def _predictions(old: str, new: str, _events: Mapping[str, str]) -> bool:
    from .prediction_manager import get_prediction_manager

    return get_prediction_manager().rename_template(old, new)


_USERS: Tuple[Tuple[str, Callable[[str, str, Mapping[str, str]], bool]], ...] = (
    ("Connectors", _connectors), ("Alerts", _alerts), ("Polls", _polls), ("Predictions", _predictions),
)


def rename(old: str, new: str, events: Dict[str, str]) -> List[str]:
    """Point every feature at the new name. ``events`` is ``{old event: new event}``.

    Returns the features that couldn't follow. Reads and writes the database: not for the UI loop.
    """
    failed = []
    for label, follow in _USERS:
        try:
            done = follow(old, new, events)
        except Exception:
            logger.warning("%s could not follow the rename of %s", label, old, exc_info=True)
            done = False
        if not done:
            failed.append(label)
    return failed
