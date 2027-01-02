# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""One set of field names for the alerts overlays get.

Overlays hear about an alert twice: ``instant_alert`` when it arrives and ``next_alert`` when its
turn in the alert queue comes. Each service builds these in its own way, so a tip arrives as
``donation_amount`` and a resub's months as ``resub_month`` or ``cumulative_months``. Overlay rules
offer one list of fields (``spore_studio/event_registry.py``); :func:`with_common_names` fills in
those names from what the alert has. It only adds: every name that was there keeps its value.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

# What the services call a kind -> the name the overlay editor uses (the same list as
# ALERT_ALIASES in assets/default_assets/spore_studio/spore_feed_core.js).
_KIND_ALIASES: Dict[str, str] = {
    "cheer": "bit", "bits": "bit", "bits_use": "bit", "points": "point", "channel_points": "point",
    "hype_train_start": "hype_train", "hype_train_progress": "hype_train", "hype_train_end": "hype_train",
    "hype_train_level": "hype_train", "tip": "donation", "subscription": "sub", "gift_sub": "giftsub",
    "giftsubs": "giftsub", "follower": "follow",
}

# kind -> ((common name, names it may have arrived under), ...). Only for the alert's own kind: a
# queued alert carries the fields of every kind, and a follow has no amount.
_COMMON_NAMES: Dict[str, Tuple[Tuple[str, Tuple[str, ...]], ...]] = {
    "resub": (("cumulative_months", ("resub_month", "months")),),
    "giftsub": (("gift_qty", ("quantity", "amount")), ("quantity", ("gift_qty",))),
    "bit": (("amt_cheered", ("amount", "bits")), ("quantity", ("amt_cheered",))),
    "donation": (("amount", ("donation_amount",)),),
    "raid": (("raider_count", ("viewers",)), ("quantity", ("raider_count",))),
    "hype_train": (
        ("level", ("hype_train_level",)),
        ("total", ("hype_train_total", "total_contributions")),
        ("username", ("conductor_name",)),
    ),
}


def alert_kind(payload: Any) -> str:
    """The editor's name for an alert's kind (``bit`` for a Twitch ``cheer``); "" without one."""
    if not isinstance(payload, dict):
        return ""
    raw = str(payload.get("alert_type") or payload.get("alerttype") or payload.get("type") or "").strip().lower()
    return _KIND_ALIASES.get(raw, raw)


def with_common_names(payload: Any) -> Any:
    """A copy of *payload* that also has the field names overlay rules offer.

    ``alert_type`` repeats the alert's own ``type`` word for word ("cheer", "hype_train_start"):
    overlays read either of the two, and tell a train's stages apart by it.
    """
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    if not out.get("alert_type"):
        raw = out.get("alerttype") or out.get("type")
        if raw:
            out["alert_type"] = raw
    kind = alert_kind(out)
    for name, sources in _COMMON_NAMES.get(kind, ()):
        if out.get(name) not in (None, "", 0):
            continue
        value = next((out[s] for s in sources if out.get(s) not in (None, "", 0)), None)
        if value is None and name not in out:
            value = next((out[s] for s in sources if s in out), None)  # the 0 the alert really has
        if value is not None:
            out[name] = value
    if kind == "sub":
        out.setdefault("is_prime", False)
    return out
