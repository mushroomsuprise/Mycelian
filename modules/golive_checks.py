# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The go-live checklist: what to look at before starting a stream.

:func:`run_checks` asks the services, OBS and Twitch and returns one :class:`Check` per line.
It blocks (network and OBS requests), so call it on a worker thread. Each check is
independent: one that fails is left out instead of hiding the others.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import unquote

logger = logging.getLogger(__name__)

OK, WARN, PROBLEM = "ok", "warn", "problem"
LOW_DISK_GB = 10

SERVICES = {
    "twitch": "Twitch", "obs": "OBS", "youtube": "YouTube", "spotify": "Spotify", "discord": "Discord",
    "streamlabs": "Streamlabs", "streamelements": "StreamElements",
}


@dataclass
class Check:
    key: str
    title: str
    status: str
    text: str
    # What the button does: "settings:<tab>", "unmute:<input>", "refresh", "resume", "unmute_alerts".
    fix: str = ""
    fix_label: str = ""


# ----- the checks -------------------------------------------------------------------------


def _obs() -> Optional[Dict[str, Any]]:
    """OBS's answer, or None when it isn't connected or didn't answer."""
    from .obs_service import obs_service

    if not obs_service.is_connected():
        return None
    try:
        res = obs_service.enqueue_obs_request("__go_live__", {}).result(timeout=10.0)
    except Exception:
        logger.debug("go-live: OBS did not answer", exc_info=True)
        return None
    return res[2] if isinstance(res, tuple) and len(res) > 2 and res[0] and isinstance(res[2], dict) else None


def check_services() -> List[Check]:
    from .connection_status_tracker import get_connection_status, service_configured
    from .notification_engine import footer_status_tier

    down: List[Check] = []
    up: List[str] = []
    for key, name in SERVICES.items():
        # Twitch and OBS always count: a stream without them is rarely on purpose.
        if key not in ("twitch", "obs") and not service_configured(key):
            continue
        status = get_connection_status(key)
        tier = footer_status_tier(key, status)
        if tier == "success":
            up.append(name)
            continue
        level = PROBLEM if key == "twitch" and tier != "info" else WARN
        down.append(Check(f"service:{key}", name, level, status, f"settings:{name}", "Open settings"))
    kick = _kick_check()
    if kick is not None:
        if kick.status == OK:
            up.append("Kick")
        else:
            down.append(kick)
    for name, service in _local_programs():
        if service.status == "connected":
            up.append(name)
        elif service.status != "off":
            down.append(Check(f"service:{name}", name, WARN, service.status_detail or "Not connected", f"settings:{name}", "Open settings"))
    if up:
        down.append(Check("services", "Services", OK, ", ".join(up) + " connected"))
    return down


def _local_programs() -> List[Tuple[str, Any]]:
    """Programs on this computer that Mycelian connects to ("off" when the user doesn't use one)."""
    from .livesplit_service import get_livesplit_service
    from .vtube_studio_service import get_vtube_studio_service

    return [("VTube Studio", get_vtube_studio_service()), ("LiveSplit", get_livesplit_service())]


def _kick_check() -> Optional[Check]:
    from .kick_service import get_kick_service

    snap = get_kick_service().snapshot()
    if snap.get("status") == "off":
        return None
    if snap.get("status") == "connected":
        return Check("service:kick", "Kick", OK, "Connected")
    return Check("service:kick", "Kick", WARN, str(snap.get("detail") or snap.get("status")), "settings:Kick",
                 "Open settings")


def check_title() -> List[Check]:
    from . import chatbot_lookups, stream_presets
    from .connection_status_tracker import service_configured

    if not service_configured("twitch"):
        return []
    try:
        now = chatbot_lookups.run_blocking(stream_presets.current, 12.0)
    except Exception as exc:
        logger.debug("go-live: title not read", exc_info=True)
        return [Check("title", "Title and category", WARN, getattr(exc, "message", "") or "Twitch didn't answer")]
    missing = [label for label, key in (("title", "title"), ("category", "category")) if not now[key]]
    text = " · ".join(v for v in (now["title"], now["category"]) if v)
    if missing:
        return [Check("title", "Title and category", WARN,
                      f"No {' or '.join(missing)} set" + (f" ({text})" if text else ""), "settings:Stream Profiles",
                      "Title presets")]
    return [Check("title", "Title and category", OK, text)]


def scene_routes(urls: List[str]) -> List[str]:
    """Routes of *urls* that Mycelian's overlay server serves."""
    from . import web_engine
    from .obs_browser_source_match import is_local_overlay_host, normalize_overlay_path, parse_browser_source_url

    engine = web_engine.web_engine_instance
    if engine is None:
        return []
    known = {r.lower() for r in engine.overlay_source_routes()}
    out: List[str] = []
    for url in urls:
        parsed = parse_browser_source_url(url)
        try:
            if parsed is None or parsed.port != int(engine.port) or not is_local_overlay_host(parsed.hostname or ""):
                continue
        except ValueError:  # a port that isn't a number
            continue
        route = normalize_overlay_path(unquote(parsed.path or "/")).strip("/").lower()
        if route in known and route not in out:
            out.append(route)
    return out


def check_overlays(obs: Dict[str, Any]) -> List[Check]:
    from . import web_engine

    engine = web_engine.web_engine_instance
    if engine is None:
        return [Check("overlays", "Overlays", PROBLEM, "Mycelian's overlay server isn't running")]
    routes = scene_routes(obs.get("urls") or [])
    scene = obs.get("scene") or "the current scene"
    if not routes:
        return [Check("overlays", "Overlays", WARN, f"“{scene}” shows no Mycelian overlay")]
    status = engine.overlay_status()
    closed = [r for r in routes if not (status.get(r) or {}).get("open")]
    if closed:
        return [Check("overlays", "Overlays", WARN, f"Not loaded in “{scene}”: {', '.join(closed)}", "refresh",
                      "Refresh them")]
    return [Check("overlays", "Overlays", OK, f"“{scene}”: {', '.join(routes)}")]


def check_mic(obs: Dict[str, Any]) -> List[Check]:
    mics = obs.get("mics") or []
    muted = [m["name"] for m in mics if m["muted"]]
    live = [m["name"] for m in mics if not m["muted"]]
    if not mics:
        return [Check("mic", "Microphone", WARN, "OBS has no microphone source")]
    if not live:
        return [Check("mic", "Microphone", PROBLEM, f"Muted in OBS: {', '.join(muted)}", f"unmute:{muted[0]}",
                      f"Unmute {muted[0]}" if len(muted) > 1 else "Unmute")]
    return [Check("mic", "Microphone", OK, f"On: {', '.join(live)}" + (f". Muted: {', '.join(muted)}" if muted else ""))]


def check_disk(obs: Dict[str, Any]) -> List[Check]:
    """Free space on the drive OBS records to, as OBS reports it (also from another computer)."""
    try:
        gb = float(obs.get("free_mb")) / 1024
    except (TypeError, ValueError):
        return []
    low = gb < LOW_DISK_GB
    return [Check("disk", "Recording space", WARN if low else OK,
                  f"{gb:.1f} GB free" + (", which is little if you record" if low else ""))]


def check_alerts() -> List[Check]:
    from . import quick_actions

    if quick_actions.alerts_paused():
        return [Check("alerts", "Alerts", WARN, "Paused: nothing will play", "resume", "Resume")]
    if quick_actions.alerts_muted():
        return [Check("alerts", "Alerts", WARN, "Alert sounds are muted", "unmute_alerts", "Unmute")]
    return [Check("alerts", "Alerts", OK, "On")]


def run_checks() -> List[Check]:
    """Every check, problems first."""
    obs = _obs()
    steps: List[Callable[[], List[Check]]] = [check_services, check_title]
    if obs is not None:
        steps += [lambda: check_overlays(obs), lambda: check_mic(obs), lambda: check_disk(obs)]
    steps.append(check_alerts)
    found: List[Check] = []
    for step in steps:
        try:
            found += step()
        except Exception:
            logger.warning("A go-live check failed", exc_info=True)
    order = {PROBLEM: 0, WARN: 1, OK: 2}
    return sorted(found, key=lambda c: order[c.status])


# ----- fixes ------------------------------------------------------------------------------


def apply_fix(fix: str) -> bool:
    """Do a fix that needs no window (blocking)."""
    kind, _, arg = fix.partition(":")
    if kind == "unmute":
        from .obs_service import obs_service

        res = obs_service.enqueue_obs_request("set_input_mute", {"input_name": arg, "muted": False}).result(timeout=8.0)
        return bool(isinstance(res, tuple) and res and res[0])
    if kind == "refresh":
        from . import web_engine
        from .obs_service import obs_service

        engine = web_engine.web_engine_instance
        if engine is None:
            return False
        res = obs_service.enqueue_refresh_mycelian_browser_sources(
            engine.port, engine.overlay_source_routes(), status=engine.overlay_status).result(timeout=20.0)
        return bool(isinstance(res, tuple) and res and res[0])
    from . import quick_actions

    if kind == "resume":
        return quick_actions.run("resume_alerts")[0]
    if kind == "unmute_alerts":
        return not quick_actions.alerts_muted() or quick_actions.run("toggle_mute")[0]
    return False


async def send_test_alert() -> bool:
    """Queue the Follow alert as a test: it isn't counted or announced."""
    from .connector_actions import ActionType, create_action

    action = create_action(ActionType.TRIGGER_ALERT, "test_alert", "Test alert", alert_type="follow",
                           alert_data={"username": "Mycelian test"})
    action.is_test = True
    return bool(await action.execute({}, {"username": "Mycelian test", "message": ""}))
