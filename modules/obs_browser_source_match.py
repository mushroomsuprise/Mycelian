#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Match OBS browser sources to Mycelian overlay template routes (pure helpers)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import ParseResult, unquote, urlparse

_LOCAL_HOSTS = frozenset(
    {
        "127.0.0.1",
        "localhost",
        "::1",
        "0.0.0.0",
    }
)

# Overlay-server paths that are never a template browser source.
_RESERVED_OVERLAY_PATH_PREFIXES = (
    "/api",
    "/assets",
    "/static",
    "/socket.io",
)


def normalize_overlay_path(path: str) -> str:
    """Strip trailing slash / ``.html``; ensure leading slash; empty → ``/``."""
    p = (path or "").strip() or "/"
    if not p.startswith("/"):
        p = "/" + p
    while len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    lower = p.lower()
    if lower.endswith(".html"):
        p = p[: -len(".html")]
    elif lower.endswith(".htm"):
        p = p[: -len(".htm")]
    while len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    return p or "/"


def _browser_url_port(parsed: ParseResult) -> Optional[int]:
    if parsed.port is not None:
        return int(parsed.port)
    scheme = (parsed.scheme or "").lower()
    if scheme == "https":
        return 443
    if scheme == "http" or not scheme:
        return 80
    return None


def browser_urls_same_template(left: Any, right: Any) -> bool:
    """True when two browser-source URLs are the same template.

    Compares path and port. ``localhost`` and ``127.0.0.1`` count as the same
    host. Query strings and source names are ignored.
    """
    parsed_left = parse_browser_source_url(left)
    parsed_right = parse_browser_source_url(right)
    if parsed_left is None or parsed_right is None:
        return False
    left_path = normalize_overlay_path(unquote(parsed_left.path or "/")).lower()
    right_path = normalize_overlay_path(unquote(parsed_right.path or "/")).lower()
    if left_path != right_path:
        return False
    if _browser_url_port(parsed_left) != _browser_url_port(parsed_right):
        return False
    host_left = (parsed_left.hostname or "").strip().lower()
    host_right = (parsed_right.hostname or "").strip().lower()
    if not host_left or not host_right:
        return False
    if host_left == host_right:
        return True
    return is_local_overlay_host(host_left) and is_local_overlay_host(host_right)


def scene_has_template_url(urls: Any, template_url: Any) -> bool:
    """True when any URL in *urls* is the same template as *template_url*."""
    for url in urls or []:
        if browser_urls_same_template(url, template_url):
            return True
    return False


def is_local_overlay_host(host: str) -> bool:
    h = (host or "").strip().lower().strip("[]")
    return h in _LOCAL_HOSTS


def parse_browser_source_url(url: Any) -> Optional[ParseResult]:
    """Parse an OBS browser-source URL.

    OBS often stores overlay URLs without a scheme (``127.0.0.1:5000/ff7``).
    Those are treated as ``http://``.
    """
    raw = str(url or "").strip()
    if not raw:
        return None
    try:
        parsed = urlparse(raw)
    except Exception:
        return None
    # "localhost:5000/ff7" parses with scheme "localhost" and path "5000/ff7".
    host_as_scheme = (
        bool(parsed.scheme) and not parsed.netloc and "://" not in raw and parsed.path[:1].isdigit()
    )
    if not parsed.scheme or host_as_scheme:
        hostport = raw.split("/", 1)[0]
        if ":" in hostport:
            try:
                parsed = urlparse("http://" + raw)
            except Exception:
                return None
    return parsed


def browser_url_matches_route(
    url: Any,
    route: str,
    *,
    overlay_port: Optional[int] = None,
    require_port: bool = True,
) -> bool:
    """
    True when *url* is a browser-source URL for ``/{route}``.

    Query/hash ignored. ``.html`` / ``.htm`` suffixes are stripped. Path compare
    is case-insensitive. When *overlay_port* is set and *require_port* is True,
    the URL port must match (default HTTP 80 / HTTPS 443 when omitted).
    Schemeless OBS URLs such as ``127.0.0.1:5000/ff7`` are treated as http.
    """
    if not route or not str(route).strip():
        return False
    parsed = parse_browser_source_url(url)
    if parsed is None:
        return False
    if parsed.scheme and parsed.scheme.lower() not in ("http", "https"):
        return False

    expected = normalize_overlay_path("/" + str(route).strip().strip("/"))
    actual = normalize_overlay_path(parsed.path or "/")
    if actual.lower() != expected.lower():
        return False

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False

    if require_port and overlay_port is not None:
        try:
            want = int(overlay_port)
        except (TypeError, ValueError):
            return False
        port = parsed.port
        if port is None:
            port = 443 if (parsed.scheme or "").lower() == "https" else 80
        if int(port) != want:
            return False

    return True


def overlay_path_is_reserved(path: str) -> bool:
    """True for overlay-server paths that are never a template route."""
    normalized = normalize_overlay_path(path).lower()
    for prefix in _RESERVED_OVERLAY_PATH_PREFIXES:
        if normalized == prefix or normalized.startswith(prefix + "/"):
            return True
    return False


def is_mycelian_overlay_url(
    url: Any,
    overlay_port: Optional[int],
    template_routes: Any,
) -> bool:
    """
    True when *url* is a Mycelian template browser source.

    Requires a local overlay host, the overlay port, and a path that matches
    one of *template_routes*. ``/api``, ``/assets``, ``/static``, and
    ``/socket.io`` never match, even on the overlay port. Schemeless OBS
    URLs such as ``127.0.0.1:5000/ff7`` are treated as http.
    """
    routes = [
        str(route).strip()
        for route in (template_routes or [])
        if str(route).strip()
    ]
    if not routes:
        return False
    parsed = parse_browser_source_url(url)
    if parsed is None:
        return False
    scheme = (parsed.scheme or "").lower()
    if scheme and scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if not is_local_overlay_host(host):
        return False
    if overlay_path_is_reserved(parsed.path or "/"):
        return False
    if overlay_port is None:
        return False
    for route in routes:
        if browser_url_matches_route(
            url,
            route,
            overlay_port=overlay_port,
            require_port=True,
        ):
            return True
    return False


def overlay_template_route_from_path(path: str) -> Optional[str]:
    """Return the template route encoded in an overlay path, or ``None``."""
    try:
        path = unquote(str(path or ""))
    except Exception:
        path = str(path or "")
    if overlay_path_is_reserved(path):
        return None
    normalized = normalize_overlay_path(path)
    if normalized == "/":
        return None
    return normalized.lstrip("/")


def overlay_template_route_from_url(
    url: Any,
    overlay_port: Optional[int],
    template_routes: Any,
) -> Optional[str]:
    """Return the matching template route for a Mycelian overlay URL."""
    if not is_mycelian_overlay_url(url, overlay_port, template_routes):
        return None
    parsed = parse_browser_source_url(url)
    if parsed is None:
        return None
    return overlay_template_route_from_path(parsed.path or "/")


def coerce_browser_wh(
    settings: Dict[str, Any],
    defaults: Optional[Dict[str, Any]] = None,
) -> Optional[Tuple[int, int]]:
    """Merge *settings* over *defaults* and return ``(width, height)`` if usable."""
    merged: Dict[str, Any] = {}
    if isinstance(defaults, dict):
        merged.update(defaults)
    if isinstance(settings, dict):
        merged.update(settings)
    try:
        w = int(float(merged.get("width")))
        h = int(float(merged.get("height")))
    except (TypeError, ValueError, OverflowError):
        return None
    if w <= 0 or h <= 0:
        return None
    return w, h


def pick_browser_source_size(
    matches: List[Dict[str, Any]],
    *,
    program_source_names: Optional[set] = None,
) -> Optional[Dict[str, Any]]:
    """
    Choose one match from ``[{source_name, width, height}, ...]``.

    - Same W×H across all → first
    - Else prefer a source on the current program scene
    - Else ``None`` (ambiguous)
    """
    if not matches:
        return None
    sizes = {(int(m["width"]), int(m["height"])) for m in matches}
    if len(sizes) == 1:
        return matches[0]
    if program_source_names:
        on_program = [
            m
            for m in matches
            if str(m.get("source_name") or "") in program_source_names
        ]
        if on_program:
            prog_sizes = {(int(m["width"]), int(m["height"])) for m in on_program}
            if len(prog_sizes) == 1:
                return on_program[0]
            if len(on_program) == 1:
                return on_program[0]
    return None


def is_browser_input_kind(kind: Any) -> bool:
    """True for OBS browser source input kinds (versioned or not)."""
    s = str(kind or "").strip().lower()
    if not s:
        return False
    return s == "browser_source" or s.startswith("browser_source")
