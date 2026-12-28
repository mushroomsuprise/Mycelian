# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Whether the Twitch sign-in may use a feature that needs its own permission (scope).

Shared by Twitch polls, predictions and creator goals. Those permissions are optional: without
one, its feature stays off and everything else keeps working.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

logger = logging.getLogger(__name__)


def scope_status(scope: str, feature: str, on_unvalidated: Optional[Callable[[], None]] = None) -> str:
    """"ok", "missing" (sign in again), "offline" (Twitch not connected) or "unknown" (not validated yet).

    *feature* names the feature in the log. *on_unvalidated* runs when Twitch hasn't told us the
    token's permissions yet (not when the check itself failed).
    """
    try:
        from . import twitch
        from .twitch_token_auth import token_scopes

        api = twitch.get_twitch_api()
        if api is None or not getattr(api, "is_connected", False) or not getattr(api, "auth_token", ""):
            return "offline"
        granted = token_scopes(api.auth_token)
    except Exception:
        logger.debug("Twitch %s scope check failed", feature, exc_info=True)
        return "unknown"
    if granted is None:
        if on_unvalidated is not None:
            on_unvalidated()
        return "unknown"
    return "ok" if scope in granted else "missing"


def partner_readiness(status: str, check_scopes: Callable[[], None]) -> str:
    """*status* from ``scope_status``, plus "not_eligible" when the channel isn't a partner or affiliate.

    An "unknown" status runs *check_scopes*, so asking again shortly gives the answer.
    """
    if status == "unknown":
        check_scopes()
        return status
    if status != "ok":
        return status
    try:
        from . import twitch

        user = getattr(twitch.get_twitch_api(), "user", None)
        kind = getattr(user, "broadcaster_type", None)
    except Exception:
        kind = None
    if kind is not None and str(getattr(kind, "value", kind) or "").strip() == "":
        return "not_eligible"
    return "ok"


def ask_to_sign_in_again(message: str, title: str, feature: str) -> None:
    """Tell the user a feature needs a new sign-in (at most once per session). Never raises."""
    try:
        from .notification_engine import nav_actions_settings, notify

        notify(
            message,
            type="warning",
            source="twitch",
            title=title,
            hint="Open Settings → Twitch and click Connect, then approve Mycelian in your browser.",
            actions=nav_actions_settings("Twitch"),
            dedupe_key=f"twitch:{feature}_scope_missing",
            dedupe_cooldown_sec=6 * 3600.0,
        )
    except Exception:
        logger.debug("Could not show the Twitch %s sign-in notice", feature, exc_info=True)


def partner_error_text(exc: BaseException, feature: str, sign_in_text: str) -> str:
    """A readable reason why Twitch refused to run a *feature* ("poll", "prediction")."""
    text = str(exc) or type(exc).__name__
    lowered = text.lower()
    if "partner" in lowered or "affiliate" in lowered:
        return f"Twitch only lets partners and affiliates run {feature}s."
    if "active" in lowered and feature in lowered:
        return f"A {feature} is already running on your Twitch channel. End it there first."
    if "401" in lowered or "scope" in lowered:
        return sign_in_text
    return f"Twitch said: {text}"
