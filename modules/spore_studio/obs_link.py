#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The last step of a Spore Studio guide: getting the overlay (or scene) into OBS.

``status`` says whether OBS is reachable and already shows the page; ``add`` puts it in an
OBS scene. Both block, so the web engine runs them off its hub. Without OBS WebSocket the
guide shows the address to paste instead, and ``open`` still turns true by itself once an
OBS browser source loads the page.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

logger = logging.getLogger(__name__)

DEFAULT_SIZE = (1920, 1080)


class ObsLinkError(ValueError):
    """The request can't work (unknown page, no scene); the text is for the user."""


def _obs() -> Any:
    from ..obs_service import obs_service

    return obs_service


def _target(engine: Any, name: Any) -> Tuple[str, str, Tuple[int, int]]:
    """``(route, source name, (width, height))`` of a template or scene the overlay server has."""
    wanted = str(name or "").strip()
    routes = {str(route).lower(): str(route) for route in engine.overlay_source_routes()}
    route = routes.get(wanted.lower())
    if not wanted or route is None:
        raise ObsLinkError("Save it first. Mycelian has no overlay with this name yet.")
    from .containers import container_route_exists, load_container
    from .template_parser_back import design_size

    if container_route_exists(route):
        model = load_container(route) or {}
        size = (int(model.get("width") or 0), int(model.get("height") or 0))
        return route, str(model.get("name") or route), size if min(size) > 0 else DEFAULT_SIZE
    return route, route, design_size(route) or DEFAULT_SIZE


def _url(engine: Any, route: str) -> str:
    return f"http://{engine._local_connect_host()}:{engine.port}/{quote(route)}"


def _scenes_showing(url: str) -> List[str]:
    """OBS scenes that already have a browser source for this page."""
    from ..obs_browser_source_match import scene_has_template_url

    ok, scan = _obs().list_scene_browser_urls_blocking(timeout_s=8.0)
    if not ok:
        return []
    return [str(scene) for scene, urls in (scan.get("urls_by_scene") or {}).items()
            if scene_has_template_url(urls, url)]


def status(engine: Any, name: Any, scan: bool = True) -> Dict[str, Any]:
    """How far the page is from being on stream. ``scan=False`` skips the questions to OBS."""
    route, source, (width, height) = _target(engine, name)
    obs = _obs()
    url = _url(engine, route)
    connected = bool(obs.is_connected())
    snap = obs.get_connector_snapshot() if connected else {}
    if connected and scan and not snap.get("scene_names"):
        obs.refresh_snapshot_blocking(8.0)
        snap = obs.get_connector_snapshot()
    page = engine.overlay_status().get(route.lower()) or {}
    return {
        "route": route,
        "source": source,
        "url": url,
        "width": width,
        "height": height,
        "enabled": bool(obs.is_enabled()),
        "connected": connected,
        "scenes": [str(s) for s in (snap.get("scene_names") or []) if str(s).strip()],
        "current": str(snap.get("current_program_scene_name") or ""),
        "in_scenes": _scenes_showing(url) if connected and scan else [],
        "open": int(page.get("open") or 0) > 0,
    }


def add(engine: Any, name: Any, scene: Any) -> Dict[str, Any]:
    """Add the page to an OBS scene as a browser source. ``{ok, message, already}``."""
    route, source, (width, height) = _target(engine, name)
    scene_name = str(scene or "").strip()
    if not scene_name:
        raise ObsLinkError("Pick an OBS scene first.")
    obs = _obs()
    if not obs.is_connected():
        raise ObsLinkError("OBS isn't connected. Open OBS, then try again.")
    url = _url(engine, route)
    if scene_name in _scenes_showing(url):
        return {"ok": True, "already": True, "message": f"“{scene_name}” already shows it."}
    ok, message = obs.create_browser_source_blocking(
        scene_name=scene_name, input_name=source, url=url, width=width, height=height)
    return {"ok": bool(ok), "already": False,
            "message": str(message or ("Added to OBS." if ok else "OBS didn't add the source."))}


def handle(engine: Any, method: str, payload: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], int]:
    """The ``/api/spore-studio/obs-link`` route: ``(body, HTTP status)``."""
    data = payload if isinstance(payload, dict) else {}
    try:
        if method == "POST":
            return add(engine, data.get("name"), data.get("scene")), 200
        return status(engine, data.get("name"), scan=str(data.get("scan") or "1") != "0"), 200
    except ObsLinkError as exc:
        return {"error": str(exc)}, 400
    except Exception as exc:
        logger.error("Spore Studio OBS link failed: %s", exc, exc_info=True)
        return {"error": "OBS didn't answer. Try again in a moment."}, 500
