#!/usr/bin/env python3
"""
MIT License

Copyright (c) 2024-2026 Mycelian

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import asyncio
import contextlib
import copy
import dataclasses  # Added for converting PSNData to dict
import errno
import faulthandler
import functools
import glob
import hashlib
import ipaddress
import json
import logging
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import OrderedDict, deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set, Tuple
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from . import alertutils, chat_session, database_manager, event_simulator, fast_json, statistics_manager
from .dataobjects import state_manager  # To access live PSN data
from .hub_safe_lock import HubSafeLock
from .hype_train_state import HypeTrainState
from .path_utils import (
    get_assets_path,
    get_data_path,
    get_static_path,
    get_template_path,
)
from .psn_data import PSNData  # For type hinting if needed, and default object
from .streamdeck_plugin_utils import enqueue_streamdeck_connector_event
from .streamdeck_template_dispatch import (
    coerce_streamdeck_action_data as _coerce_streamdeck_action_data,
)
from .streamdeck_template_dispatch import (
    merged_streamdeck_options_payload as _merged_streamdeck_options_payload,
)
from .streamdeck_template_dispatch import (
    action_was_removed,
    plan_streamdeck_template_action_emit,
)
from .streamdeck_template_dispatch import (
    resolve_streamdeck_options_action as _resolve_streamdeck_options_action_fn,
)
from .template_config_parser import (
    get_shared_parser,
    resolve_dynamic_control_values_from_elements,
)
from .template_log import (
    TemplateLogRateLimiter,
    inject_template_logger,
    process_template_log,
)
from .overlay_safety import overlay_may_save, repair_typed_tags
from .overlay_sync import OverlaySyncMixin, inject_overlay_revision
from .theme_manager import generate_css_variables, get_theme_manager

logger = logging.getLogger(__name__)


def _inject_served_overlay_scripts(html: str) -> str:
    """Ensure overlay recovery, alert-queue handshake, and logger scripts on served HTML."""
    from .spore_studio.overlay_recovery_inject import inject_overlay_recovery

    return inject_template_logger(inject_overlay_recovery(repair_typed_tags(html)))


# OBS docks (not overlays, which stay transparent and unthemed) are served with the
# current theme so their first paint is themed; their theme_update handler then
# replaces this same <style id="mycelian-theme-vars"> live.
_THEMED_DOCK_TEMPLATES = frozenset({"source_controls", "activity_feed", "stream_health", "queue_dock", "ads_dock"})


def _inject_spore_animation_css(html: str) -> str:
    """The overlay's animation classes and block styles, so the editor draws and plays the same."""
    from .spore_studio.behavior_blocks import ANIMATION_CSS
    from .spore_studio.block_style import BLOCK_STYLE_CSS

    tag = '<style id="spore-anim-css">' + ANIMATION_CSS + "\n" + BLOCK_STYLE_CSS + "</style>"
    return html.replace("</head>", tag + "</head>", 1) if "</head>" in html else html


def _inject_theme_vars(html: str) -> str:
    """Add the current theme's CSS variables and ``data-theme-type`` to a page."""
    try:
        theme = get_theme_manager().get_theme()
    except Exception:
        logger.debug("Theme lookup for page inject failed", exc_info=True)
        return html
    if not theme:
        return html
    theme_css = generate_css_variables(theme)
    theme_type = theme.theme_type or "dark"
    theme_block = f'<style id="mycelian-theme-vars">{theme_css}</style>'
    if 'id="mycelian-theme-vars"' not in html:
        if "</head>" in html:
            html = html.replace("</head>", f"    {theme_block}\n</head>", 1)
        else:
            html = theme_block + html
    if 'data-theme-type="' not in html:
        html = html.replace("<html", f'<html data-theme-type="{theme_type}"', 1)
    return html


def _theme_dock_html(template: str, html: str) -> str:
    """Theme the served HTML of an OBS dock page; other templates pass through."""
    if template in _THEMED_DOCK_TEMPLATES and isinstance(html, str):
        return _inject_theme_vars(html)
    return html


def _embed_cache_variant() -> tuple:
    """Part of the served-HTML cache key: what the page's address changes.

    A page inside a container gets the mute/volume script, a plain OBS source
    doesn't, so the two (and each volume) must not share one cached copy. Overlays
    can also read their address (``request.args``), so other values count too.
    """
    try:
        if request is None:
            return ()
        own = ("mycelian_embed", "mycelian_volume", "mycelian_muted")
        rest = tuple(sorted((k, v) for k, v in request.args.to_dict().items() if k not in own))
        if request.args.get("mycelian_embed") != "1":
            return rest
        return (
            "embed",
            request.args.get("mycelian_volume", "100"),
            request.args.get("mycelian_muted", "0"),
            *rest,
        )
    except Exception:
        return ()


def _finalize_served_overlay_html(html: str, revs: Optional[Tuple[str, str]] = None) -> str:
    """Inject overlay scripts, and mute/volume when the page is inside a container.

    *revs* is the page's HTML and settings revision; None leaves it out (drafts, previews).
    """
    html = inject_overlay_revision(_inject_served_overlay_scripts(html), revs)
    try:
        if request is not None and (request.args.get("mycelian_pretend") == "1" or request.args.get("__preview_token")):
            # The overlays inside a container's preview only pretend too.
            html = html.replace("?mycelian_embed=1&amp;", "?mycelian_embed=1&amp;mycelian_pretend=1&amp;")
        if request is None or request.args.get("mycelian_embed") != "1":
            return html
        from .spore_studio.containers import inject_embed_audio

        muted = request.args.get("mycelian_muted") == "1"
        try:
            volume = float(request.args.get("mycelian_volume", "100"))
        except (TypeError, ValueError):
            volume = 100.0
        html = inject_embed_audio(html, volume=volume, muted=muted)
    except Exception:
        logger.debug("Container embed audio inject skipped", exc_info=True)
    return html

# Flask / SocketIO / gevent are loaded in _ensure_server_deps() when WebEngine
# is constructed. Importing them here would contend with NiceGUI on the GIL.
Flask = None
g = None
make_response = None
render_template = None
render_template_string = None
request = None
send_from_directory = None
SocketIO = None
emit = None

_server_deps_lock = HubSafeLock()


def _ensure_server_deps() -> None:
    """Import Flask, Flask-SocketIO, and the gevent Engine.IO driver once.

    The explicit gevent driver import keeps PyInstaller bundling it
    (see hiddenimports in build.py). It must not run at module import.
    """
    global Flask, g, make_response, render_template, render_template_string
    global request, send_from_directory, SocketIO, emit
    if SocketIO is not None:
        return
    with _server_deps_lock:
        if SocketIO is not None:
            return
        from engineio.async_drivers import gevent  # noqa: F401
        from engineio.payload import Payload
        from flask import (
            Flask as flask_Flask,
            g as flask_g,
            make_response as flask_make_response,
            render_template as flask_render_template,
            render_template_string as flask_render_template_string,
            request as flask_request,
            send_from_directory as flask_send_from_directory,
        )
        from flask_socketio import SocketIO as flask_SocketIO
        from flask_socketio import emit as flask_emit

        # Default is 16; OBS browser-source reconnect bursts can exceed that
        # in one polling POST.
        Payload.max_decode_packets = 128
        Flask = flask_Flask
        g = flask_g
        make_response = flask_make_response
        render_template = flask_render_template
        render_template_string = flask_render_template_string
        request = flask_request
        send_from_directory = flask_send_from_directory
        emit = flask_emit
        SocketIO = flask_SocketIO


def _overlay_app_class() -> Any:
    """Flask with Jinja's sandbox.

    Overlay pages are Jinja templates and people share them, so a page may only read the values it
    is given: the sandbox stops template code from reaching Python itself.
    """
    from flask.templating import Environment
    from jinja2.sandbox import SandboxedEnvironment

    from .spore_studio.text_format import format_text

    class OverlayEnvironment(SandboxedEnvironment, Environment):
        pass

    class OverlayApp(Flask):
        jinja_environment = OverlayEnvironment

        def create_jinja_environment(self) -> Any:
            env = super().create_jinja_environment()
            # Flask's own objects have methods that read and run files (config.from_pyfile).
            for name in ("config", "request", "session", "g", "get_flashed_messages"):
                env.globals.pop(name, None)
            env.filters["spore_text"] = format_text
            return env

        def update_template_context(self, context: Dict[str, Any]) -> None:
            # Instead of Flask's request, session and g: just the values from the page's address.
            context.setdefault("request", {"args": request.args.to_dict()} if request else {"args": {}})

    return OverlayApp


class _LazyTwitch:
    """Load twitchAPI EventSub stack on first overlay proxy call."""

    def __init__(self):
        object.__setattr__(self, "_mod", None)

    def _load(self):
        mod = object.__getattribute__(self, "_mod")
        if mod is None:
            from . import twitch as twitch_module

            object.__setattr__(self, "_mod", twitch_module)
            mod = twitch_module
        return mod

    def __getattr__(self, name):
        return getattr(self._load(), name)

    def __setattr__(self, name, value):
        setattr(self._load(), name, value)


twitch = _LazyTwitch()

# How long overlays get to connect again after the server (re)started, before alerts go on without them.
_OVERLAY_RETURN_SEC = 6.0
# Windows refuses a port another program took for itself, or that Hyper-V reserved, with "access denied".
_WIN_EACCES = 10013
# Windows WSAEADDRINUSE (not always exposed as errno.EADDRINUSE on all builds).
_WIN_EADDRINUSE = 10048
_FOREIGN_PORT_WAIT_POLL_SEC = 5.0
_FOREIGN_PORT_RECOVERY_SEC = 15.0


def _is_addr_in_use(exc: BaseException) -> bool:
    """True for bind failures: macOS errno 48, Linux 98, Windows 10048, EADDRINUSE text."""
    if isinstance(exc, OSError):
        if exc.errno in (errno.EADDRINUSE, _WIN_EADDRINUSE):
            return True
        if _WIN_EACCES in (exc.errno, getattr(exc, "winerror", None)):
            return True
        if getattr(exc, "winerror", None) == _WIN_EADDRINUSE:
            return True
    msg = str(exc).upper()
    return (
        "10048" in msg
        or "EADDRINUSE" in msg
        or "ADDRESS ALREADY IN USE" in msg
        or "[ERRNO 48]" in msg
        or "ERRNO 48" in msg
    )


def _process_cmdline(pid: int) -> str:
    """Best-effort command line for *pid* (empty string if unavailable)."""
    try:
        if sys.platform == "win32":
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            return (out.stdout or "").strip()
        if sys.platform == "darwin":
            out = subprocess.run(
                ["ps", "-p", str(pid), "-o", "command="],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            return (out.stdout or "").strip()
        # Linux and other POSIX
        proc_cmdline = Path(f"/proc/{pid}/cmdline")
        if proc_cmdline.is_file():
            raw = proc_cmdline.read_bytes().replace(b"\x00", b" ").decode(
                "utf-8", errors="replace"
            )
            return raw.strip()
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "args="],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        return (out.stdout or "").strip()
    except Exception:
        return ""


def _cmdline_looks_like_mycelian(cmdline: str) -> bool:
    """True when *cmdline* is clearly this app (not Control Center / AirPlay)."""
    if not cmdline:
        return False
    lower = cmdline.lower()
    # Explicit denials for known macOS system holders of port 5000.
    if "controlce" in lower or "control center" in lower:
        return False
    if "airplay" in lower:
        return False
    return "mycelian" in lower or (
        "main.py" in lower and ("python" in lower or "uv " in lower or "uv.exe" in lower)
    )


def _finish_dynamic_control_action(
    action_info: Dict[str, Any], element: Dict[str, Any], actions_list: List[Dict[str, Any]]
) -> None:
    """Name the control in a Stream Deck dynamic-control action.

    The overlay keeps one listener per ``<template>_<action>`` and picks the control named by
    ``control_id``, so two controls on one action each act with their own settings. The first
    control keeps the plain ``action_key`` (saved keys stay valid); later ones get the id.
    """
    control_id = str(element.get("id") or "").strip()
    if not control_id:
        return
    data = action_info.get("default_data")
    if not isinstance(data, dict):
        data = {}
    action_info["default_data"] = dict(data, control_id=control_id)
    taken = {a.get("action_key") for a in actions_list}
    if action_info.get("action_key") in taken:
        action_info["action_key"] = f"{action_info['action_key']}__{control_id}"


def _dynamic_counter_control_default_data(element: Dict[str, Any]) -> Dict[str, Any]:
    """Default socket payload for counter_control dynamic controls (connectors / Stream Deck)."""
    target_id = element.get("target_counter_id")
    if target_id:
        try:
            step = max(1, int(element.get("step", 1)))
        except (TypeError, ValueError):
            step = 1
        return {
            "target_counter_id": target_id,
            "operation": "increment",
            "delta": {"kind": "fixed", "value": step},
        }
    action_name = str(element.get("action") or "")
    if action_name in ("increment", "counter_increment") or action_name.endswith(
        "_increment"
    ):
        return {"action": "increment"}
    if action_name in ("decrement", "counter_decrement") or action_name.endswith(
        "_decrement"
    ):
        return {"action": "decrement"}
    if action_name in ("reset", "counter_reset") or action_name.endswith("_reset"):
        return {"action": "reset"}
    return {}


# Explicit MIME types for media under /assets — OS mimetypes may miss extensions
# (e.g. .wav on Windows), yielding application/octet-stream and breaking <audio>
# in strict embedded browsers (OBS Browser Source / CEF).
_ASSET_MEDIA_MIMETYPES = {
    ".wav": "audio/wav",
    ".wave": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}


def _mimetype_for_asset_filename(filename: str) -> Optional[str]:
    ext = os.path.splitext(filename)[1].lower()
    return _ASSET_MEDIA_MIMETYPES.get(ext)


def _send_asset(folder: str, filename: str) -> Any:
    mimetype = _mimetype_for_asset_filename(filename)
    if not filename.lower().endswith(".svg"):
        return send_from_directory(folder, filename, mimetype=mimetype) if mimetype else send_from_directory(folder, filename)
    # A picture never needs scripts, but opened as a page (Embed block) it could run them.
    reply = make_response(send_from_directory(folder, filename, mimetype="image/svg+xml"))
    reply.headers["Content-Security-Policy"] = "script-src 'none'; object-src 'none'; sandbox"
    return reply


_LOCALHOST_REMOTE_ADDRS = frozenset(
    {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
)
# Template stems may include spaces and hyphens (copied filenames). The
# registered-handler catalog remains the authorization check.
_RELAY_EVENT_NAME_RE = re.compile(r"^[A-Za-z0-9_ -]+$")
_TC_NO_COALESCE_MARKERS = (
    "increment",
    "decrement",
    "add_",
    "subtract_",
    "_adjust",
    "counter",
)


def _is_localhost_remote_addr(addr: Optional[str]) -> bool:
    return (addr or "").strip().lower() in _LOCALHOST_REMOTE_ADDRS


# Routes only Mycelian's own pages call, from this computer or another one in the home network.
# Browsers send cross-site form/fetch POSTs even when CORS blocks the reply, so these check which
# page the request came from.
_EDITOR_PREFIXES = ("/api/spore-studio/", "/api/template-preview-settings/")
# Any overlay may read these; only Mycelian's own pages may change something.
_OWN_PAGE_WRITE_PREFIXES = ("/api/game-tracker/",)
# Endings that only exist inside a home network, so a website can't have such a name.
_HOME_NETWORK_SUFFIXES = (".local", ".lan", ".home", ".localdomain", ".internal", ".home.arpa", ".fritz.box")


def socket_origin_allowed(origin: Optional[str], environ: Any = None) -> bool:
    """Whether a page of *origin* may connect to the overlay server's Socket.IO.

    A browser lets any website connect to a server on this computer, and such a connection
    looks local. So only pages from this computer or the home network may: overlays, docks and
    the app window. OBS gives a browser source with a local file the origin ``http://absolute``.
    Programs that aren't browsers send no origin.
    """
    text = str(origin or "").strip().lower()
    if not text or text.startswith("file:"):
        return True
    try:
        host = urlparse(text).hostname or ""
    except ValueError:
        return False
    if not host:
        return False  # "null": a sandboxed frame on any website sends this
    try:
        ipaddress.ip_address(host)
        return is_local_client_addr(host)
    except ValueError:
        pass
    return _is_home_network_name(host)


def _is_home_network_name(host: str) -> bool:
    """Whether *host* (a name or address, a port is fine) is this computer or one in the home network.

    A website can point its own name at this computer, so a name has to be one no website can have.
    """
    from .phone_remote import host_ok

    if host_ok(host):
        return True
    name = str(host or "").strip().lower().partition(":")[0].strip(".")
    return bool(name) and ("." not in name or name.endswith(_HOME_NETWORK_SUFFIXES))


def spore_studio_point_rewards() -> Dict[str, Any]:
    """The channel's point rewards, for the Hype Cup editor's reward picker.

    ``{"status": "ok" | "not_connected" | "not_unlocked" | "error", "rewards": [{id, title, cost}]}``;
    ``rewards`` is empty unless the status is ``ok``.
    """
    try:
        from . import twitch

        result = twitch.fetch_channel_point_rewards()
    except Exception as exc:  # the Twitch module may not be ready yet
        logger.error("Point rewards for Spore Studio failed: %s", exc)
        return {"status": "error", "rewards": []}
    status = str(result.get("status") or "error")
    rewards = []
    for r in result.get("rewards") or []:
        if isinstance(r, dict) and r.get("id"):
            rewards.append({"id": str(r["id"]), "title": str(r.get("title") or ""), "cost": _int_or(r.get("cost"), 0)})
    rewards.sort(key=lambda r: (r["cost"], r["title"].lower()))
    return {"status": status, "rewards": rewards}


def _no_such_overlay(template_name: Any) -> Tuple[Dict[str, Any], int]:
    return {"success": False, "error": "not_found",
            "message": f"The overlay “{template_name}” is no longer there. Pick another one for this button."}, 404


def _no_such_streamdeck_key(template_name: Any, action_name: Any) -> Tuple[Dict[str, Any], int]:
    return {"success": False, "error": "not_found",
            "message": f"The overlay “{template_name}” no longer has the Stream Deck key “{action_name}”. "
                       "Pick another action for this button."}, 404


def _json_object(force: bool = False) -> Dict[str, Any]:
    """The JSON object a request carries; empty for none, broken JSON or another kind of value."""
    body = request.get_json(silent=True, force=force)
    return body if isinstance(body, dict) else {}


def _int_or(value: Any, default: int) -> int:
    """A whole number from request input, or the default when it isn't one."""
    try:
        number = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default
    return number if number > 0 else default


def _is_cross_site_request(origin: Optional[str], fetch_site: Optional[str], host: Optional[str]) -> bool:
    """True when a browser request comes from another site than this server.

    Requests without Origin / Sec-Fetch-Site (Python callers, tools) are not cross-site.
    """
    site = (fetch_site or "").strip().lower()
    if site and site not in ("same-origin", "none"):
        return True
    origin = (origin or "").strip()
    if not origin:
        return False
    if origin.lower() == "null":
        return True
    try:
        from urllib.parse import urlsplit

        origin_host = (urlsplit(origin).netloc or "").lower()
    except ValueError:
        return True
    return origin_host != (host or "").strip().lower()


# TCP peers allowed to load overlay routes. Public internet addresses are not
# in this list. 100.64.0.0/10 is shared address space (Tailscale, CGNAT), not
# a globally routable range.
_LOCAL_CLIENT_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)
_FORBIDDEN_BODY = b"Forbidden"


def is_local_client_addr(addr: Optional[str]) -> bool:
    """True when *addr* is loopback or another non-public local-network address.

    *addr* is the TCP peer (``REMOTE_ADDR``), never a forwarded header.
    Brackets and an IPv6 zone id are stripped, and IPv4-mapped IPv6 is
    unwrapped. Empty or unparseable values are rejected.
    """
    raw = (addr or "").strip()
    if not raw:
        return False
    if raw.startswith("[") and "]" in raw:
        raw = raw[1 : raw.index("]")]
    if "%" in raw:
        raw = raw.split("%", 1)[0].strip()
    try:
        parsed = ipaddress.ip_address(raw)
    except ValueError:
        return False
    mapped = getattr(parsed, "ipv4_mapped", None)
    if mapped is not None:
        parsed = mapped
    for network in _LOCAL_CLIENT_NETWORKS:
        if parsed.version == network.version and parsed in network:
            return True
    return False


class LocalOnlyMiddleware:
    """Reject overlay requests whose TCP peer is not a local-network address."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        addr = environ.get("REMOTE_ADDR") or ""
        if is_local_client_addr(addr):
            return self.app(environ, start_response)
        path = environ.get("PATH_INFO") or ""
        logger.warning(
            "Rejected non-local client %s %s",
            addr or "unknown",
            path,
        )
        start_response(
            "403 Forbidden",
            [
                ("Content-Type", "text/plain; charset=utf-8"),
                ("Content-Length", str(len(_FORBIDDEN_BODY))),
            ],
        )
        return [_FORBIDDEN_BODY]


def _reject_non_localhost_socket() -> bool:
    """Return True if the current Socket.IO client is not localhost (caller should abort)."""
    if _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
        return False
    logger.warning(
        "Rejected mutating Socket.IO event from %s",
        getattr(request, "remote_addr", None),
    )
    return True


def _reject_save_from_other_computer() -> bool:
    """The same for what an overlay saves or sends to others; the user is told why it can't."""
    if not _reject_non_localhost_socket():
        return False
    from . import refused_saves

    refused_saves.refused(request.headers.get("Referer") or "", str(getattr(request, "remote_addr", "") or ""))
    return True


def _dev_debug_endpoints_enabled() -> bool:
    return bool(os.environ.get("MYCELIAN_DEV") or not getattr(sys, "frozen", False))


def _is_twitch_helix_url(url: str) -> bool:
    try:
        parsed = urlparse(str(url).strip())
    except Exception:
        return False
    return (
        parsed.scheme.lower() == "https"
        and (parsed.hostname or "").lower() == "api.twitch.tv"
    )


_ASSETS_RESOLVE_CACHE: Dict[str, Any] = {"root": None, "real": None, "files": {}}
_SAFE_EMIT_QUEUE_MAX = 4000


def _resolved_assets_file(filename: str) -> Optional[str]:
    """Return realpath of *filename* under the assets root, or None if unsafe/missing."""
    if not filename or "\x00" in str(filename):
        return None
    root = get_assets_path()
    cache = _ASSETS_RESOLVE_CACHE
    if cache["root"] != root:
        cache["root"] = root
        cache["real"] = os.path.realpath(root)
        cache["files"] = {}
    assets_root = cache["real"]
    files = cache["files"]
    cached_path = files.get(filename)
    if cached_path and os.path.isfile(cached_path):
        return cached_path
    full_path = os.path.realpath(os.path.join(assets_root, filename))
    try:
        if os.path.commonpath([assets_root, full_path]) != assets_root:
            return None
    except ValueError:
        return None
    if os.path.isfile(full_path):
        if len(files) > 512:
            files.clear()
        files[filename] = full_path
        return full_path
    files.pop(filename, None)
    return None


def _template_control_should_coalesce(event_name: str, event_data: Any) -> bool:
    """Coalesce text/slider SET events only; keep increment/decrement/buttons in order."""
    name = (event_name or "").lower()
    if any(marker in name for marker in _TC_NO_COALESCE_MARKERS):
        return False
    if isinstance(event_data, dict):
        if "control_id" in event_data:
            return False  # several buttons share one event; each press counts
        action = str(event_data.get("action") or "").lower()
        if action in ("increment", "decrement"):
            return False
        if "text" in event_data or "value" in event_data:
            return True
    return False


# Mock data pools shared with :mod:`spore_studio.preview_mocks` for manual
# preview toolbar emits (Custom Sources + Spore Studio).
_DEMO_USERNAMES = (
    "PixelPanda",
    "NeonNova",
    "TacoTuesday",
    "ShinyHaxor",
    "QwertyKnight",
    "MidnightMango",
    "EmberFox",
    "GlitchWizard",
    "VelvetVortex",
    "OptimusByte",
    "RetroRogue",
    "CelestialCat",
    "BlueberryBoss",
    "QuantumQuokka",
    "ZenithZen",
    "FrostyFlame",
    "LunarLynx",
    "RubyRanger",
    "SableSpark",
    "TwilightTitan",
)
_DEMO_CHAT_MESSAGES = (
    "GG!",
    "Let's gooo!",
    "That was insane!",
    "Pog moment!",
    "How did you do that?!",
    "First time catching the stream, loving the vibes",
    "Hello chat o/",
    "Are we doing the next quest?",
    "I just subscribed!",
    "Been here since the start, keep it up :)",
    "What's the build?",
    "MVP play right there",
    "Sub goal when?",
    "BibleThump that was close",
    "Big W energy",
    "Take a snack break <3",
    "Lurking but watching",
    "rofl",
    "monkaW",
    "PogChamp content",
)
_DEMO_GAME_TITLES = (
    "Final Fantasy VII Rebirth",
    "Elden Ring",
    "Hades II",
    "Stardew Valley",
    "Minecraft",
    "Just Chatting",
    "Sekiro: Shadows Die Twice",
    "Baldur's Gate 3",
    "Counter-Strike 2",
    "Apex Legends",
)
_DEMO_CHAT_COLORS = (
    "#FF4500",
    "#1E90FF",
    "#00CED1",
    "#FF69B4",
    "#9ACD32",
    "#FFA500",
    "#9370DB",
    "#FFD700",
    "#20C997",
    "#FF6B6B",
)
# Alert presets used by manual preview mock emits. Each entry is the body
# of an ``alerts_play_alert`` / ``next_alert``-style payload.
# ``username``, ``timestamp`` and a default ``duration`` are filled in per-cycle.
_DEMO_ALERT_PRESETS = (
    {"alert_type": "sub", "tier": "1000"},
    {"alert_type": "bit", "amt_cheered": 200, "message": "Awesome stream!"},
    {"alert_type": "raid", "raider_count": 25},
    {
        "alert_type": "donation",
        "amount": 5.0,
        "currency": "USD",
        "message": "Keep it up <3",
    },
    {"alert_type": "follow"},
    {"alert_type": "giftsub", "gift_qty": 3, "tier": "1000"},
    {
        "alert_type": "resub",
        "tier": "1000",
        "cumulative_months": 7,
        "message": "7 months strong!",
    },
    {
        "alert_type": "point",
        "alert_name": "Hydrate Reminder",
        "message": "Time to drink water!",
    },
)

# Snippet appended to a template's HTML response when served in preview mode
# (i.e. with ``__preview_token``). Provides preview chrome background, sound
# mute, ``loadTemplateConfig`` refresh hooks, and socket registration.
# Visibility must follow the template's normal config/data logic so preview
# matches OBS — do not force-show toggled-off panels.
#
# Real OBS overlays never receive this snippet (no preview token, no
# cookie, no injection).
MYCELIAN_PREVIEW_HELPER_HTML = """
<style id="__mycelian_preview_helper_css">
/* Custom Sources preview: cross-origin iframes cannot composite parent
   backgrounds through transparent template regions (browser paints white).
   Match the host app chrome instead of leaving html canvas white. */
html {
  background-color: var(--mycelian-preview-chrome-bg, #1a1d24) !important;
}
body {
  background: transparent !important;
}
</style>
<script id="__mycelian_preview_helper_js">
(function () {
  if (window.__mycelianPreviewHelperReady) { return; }
  window.__mycelianPreviewHelperReady = true;
  (function applyPreviewChrome() {
    function setChromeBg(bg) {
      if (!bg || typeof bg !== "string") { return; }
      var t = bg.trim();
      if (!t) { return; }
      document.documentElement.style.setProperty("--mycelian-preview-chrome-bg", t);
      document.documentElement.style.backgroundColor = t;
    }
    var qs = window.location.search || "";
    var m = /(?:\\?|&)__preview_chrome_bg=([^&]+)/.exec(qs);
    if (m) {
      try { setChromeBg(decodeURIComponent(m[1].replace(/\\+/g, " "))); } catch (e) {}
    }
    window.addEventListener("message", function (ev) {
      var d = ev && ev.data;
      if (d && d.type === "mycelian_preview_chrome" && d.bg) {
        setChromeBg(d.bg);
      }
    });
  })();
  window.__mycelianPreviewSettings = window.__mycelianPreviewSettings || {
    enable_preview_sounds: true,
    show_mock_toolbar: true
  };
  (function patchPreviewAudio() {
    if (window.__mycelianPreviewAudioPatched) { return; }
    window.__mycelianPreviewAudioPatched = true;
    var origPlay = HTMLAudioElement.prototype.play;
    HTMLAudioElement.prototype.play = function () {
      var s = window.__mycelianPreviewSettings;
      if (s && s.enable_preview_sounds === false) {
        return Promise.resolve(undefined);
      }
      return origPlay.apply(this, arguments);
    };
  })();
  var __mycelianTemplateLoadTemplateConfig =
    typeof loadTemplateConfig === "function" ? loadTemplateConfig : null;
  function mycelianSyncStylesFromPreviewHtml(html) {
    var parsed = new DOMParser().parseFromString(html, "text/html");
    var head = document.head;
    if (!head) { return; }
    var keep = { __mycelian_preview_helper_css: true };
    head.querySelectorAll("style").forEach(function (node) {
      var id = node.id || "";
      if (keep[id]) { return; }
      if (id.indexOf("mycelian-") === 0 && id.indexOf("-preview-dynamic") !== -1) { return; }
      node.parentNode.removeChild(node);
    });
    parsed.head.querySelectorAll("style").forEach(function (node) {
      var id = node.id || "";
      if (id === "__mycelian_preview_helper_css") { return; }
      head.appendChild(document.importNode(node, true));
    });
  }
  async function mycelianGenericLoadTemplateConfig() {
    var qs = window.location.search || "";
    if (qs.indexOf("__preview_token=") === -1) { return; }
    var cbIdx = qs.indexOf("&_cb=");
    var baseQs = cbIdx >= 0 ? qs.substring(0, cbIdx) : qs;
    var url = window.location.pathname + baseQs + "&_cb=" + Date.now();
    try {
      var resp = await fetch(url, { credentials: "same-origin" });
      if (!resp.ok) {
        console.warn("Generic preview config refresh failed:", resp.status);
        return;
      }
      mycelianSyncStylesFromPreviewHtml(await resp.text());
    } catch (err) {
      console.warn("Generic preview config refresh failed:", err);
    }
  }
  window.loadTemplateConfig = async function () {
    if (__mycelianTemplateLoadTemplateConfig) {
      return __mycelianTemplateLoadTemplateConfig.apply(this, arguments);
    }
    return mycelianGenericLoadTemplateConfig();
  };
  function attachPreviewSocketHooks() {
    var n = 0;
    var id = setInterval(function () {
      n++;
      var sock = typeof socket !== "undefined" ? socket : null;
      if (!sock || typeof sock.on !== "function") {
        if (n > 120) { clearInterval(id); }
        return;
      }
      clearInterval(id);
      if (sock.__mycelianPreviewHooks) { return; }
      sock.__mycelianPreviewHooks = true;
      sock.on("mycelian_preview_config_refresh", function () {
        if (typeof window.loadTemplateConfig === "function") {
          window.loadTemplateConfig();
        }
      });
      sock.on("mycelian_preview_settings", function (data) {
        window.__mycelianPreviewSettings = data || {};
      });
      // The server links this socket to the preview token only when the socket
      // says so (never from the shared cookie); again after each reconnect.
      function registerPreviewSocket() {
        try {
          var qs = window.location.search || "";
          var tokMatch = /(?:\\?|&)__preview_token=([^&]+)/.exec(qs);
          if (tokMatch) {
            sock.emit("mycelian_preview_register", {
              token: decodeURIComponent(tokMatch[1]),
            });
          }
        } catch (regErr) {}
      }
      registerPreviewSocket();
      sock.on("connect", registerPreviewSocket);
      try {
        sock.emit("mycelian_preview_client_ready");
      } catch (err) {}
    }, 50);
  }
  attachPreviewSocketHooks();
})();
</script>
"""


ALERT_PLAYING = False
ALERTS_PAUSED = False
ALERTS_MUTED = False

_SAFE_EMIT_PRIORITY_EVENTS = frozenset(
    {
        "next_alert",
        "instant_alert",
        "activity_feed_alert",
        "activity_feed_row",
        "alerts_skip_alert",
        # Category/title changes are rare but overlays have no other way to learn
        # about them, so they must not be dropped by a saturated emit queue.
        "twitch_data_update",
        # Games Tracker unlocks/completions are one-off moments overlays react to.
        "game_tracker_event",
    }
)

# Full-state snapshots: only the newest pending one is worth delivering, so a
# newer emit replaces the queued payload (same event + room) instead of queueing
# again. On a healthy hub at most one is ever pending, so nothing changes; with
# no drain, the 4 Hz game-hook tick can no longer fill the queue.
_SAFE_EMIT_LATEST_WINS_EVENTS = frozenset({"game_hook_payload", "game_tracker_update"})

# What a producer does when its safe_emit queue is full (see _SafeEmitQueue.put).
_EMIT_FULL_WAIT = "wait"
_EMIT_FULL_OVERFLOW = "overflow"
_EMIT_FULL_DROP_OLDEST = "drop_oldest"
_SAFE_EMIT_PUT_WAIT_SLICE_SEC = 1.0
# The drain ticks at least once a second while alive; a full queue whose drain
# has not ticked for this long is treated as undeliverable (the old put timeout).
_SAFE_EMIT_DRAIN_STALL_SEC = 30.0


class _SafeEmitQueue:
    """FIFO for cross-thread emits waiting on the gevent drain (TH-01 / WE-21).

    One deque for every producer, so delivery order is call order. ``maxsize``
    is backpressure for producers that may block; an event-loop thread may
    append past it instead (it must never stall). Latest-wins events keep one
    slot per key: the queued entry stays where it is and its payload is
    replaced by the newest one.
    """

    def __init__(self, maxsize: int) -> None:
        self.maxsize = maxsize
        self._items: Deque[Tuple[tuple, Optional[tuple]]] = deque()
        self._latest: Dict[tuple, tuple] = {}
        # A plain lock on purpose: it is held for a few list operations only, never across a wait or a
        # read. A HubSafeLock would let another greenlet in between and change the delivery order.
        self._not_full = threading.Condition(threading.Lock())

    def qsize(self) -> int:
        return len(self._items)

    def _pop_locked(self) -> tuple:
        item, key = self._items.popleft()
        if key is not None:
            item = self._latest.pop(key, item)
        return item

    def put(self, item: tuple, *, key: Optional[tuple] = None, on_full) -> Optional[tuple]:
        """Enqueue ``item``. ``on_full()`` picks wait / overflow / drop_oldest.

        Returns the item dropped to make room, if any.
        """
        with self._not_full:
            while True:
                if key is not None and key in self._latest:
                    self._latest[key] = item
                    return None
                if len(self._items) < self.maxsize:
                    break
                mode = on_full()
                if mode == _EMIT_FULL_WAIT:
                    self._not_full.wait(_SAFE_EMIT_PUT_WAIT_SLICE_SEC)
                    continue
                if mode == _EMIT_FULL_DROP_OLDEST:
                    dropped = self._pop_locked()
                    self._append_locked(item, key)
                    return dropped
                break  # overflow: append past maxsize
            self._append_locked(item, key)
            return None

    def _append_locked(self, item: tuple, key: Optional[tuple]) -> None:
        if key is not None:
            self._latest[key] = item
        self._items.append((item, key))

    def get_nowait(self) -> tuple:
        with self._not_full:
            if not self._items:
                raise queue.Empty
            item = self._pop_locked()
            self._not_full.notify()
            return item


def _notify_alert_processor(*, playing: Optional[bool] = None) -> None:
    """Wake the alert-queue thread (enqueue / pause / alert_complete)."""
    try:
        from .alert_processor import notify_alert_playing, wake_alert_queue

        if playing is None:
            wake_alert_queue()
        else:
            notify_alert_playing(playing)
    except Exception:
        pass


def set_alert_playing(value: bool) -> None:
    """Set ALERT_PLAYING and wake the alert processor."""
    global ALERT_PLAYING
    ALERT_PLAYING = bool(value)
    _notify_alert_processor(playing=ALERT_PLAYING)
    try:
        from .uiwindows.activity_feed import sync_pause_breath

        sync_pause_breath(ALERT_PLAYING)
    except Exception:
        pass
    broadcast_alert_queue_state()


def set_alerts_paused(value: bool) -> None:
    """Set ALERTS_PAUSED and wake the alert processor."""
    global ALERTS_PAUSED
    ALERTS_PAUSED = bool(value)
    _notify_alert_processor()
    _sync_pause_button_state()
    broadcast_alert_queue_state()


def set_alerts_muted(value: bool) -> None:
    """Set ALERTS_MUTED and tell overlays, the Activity Feed and the queue state."""
    global ALERTS_MUTED
    ALERTS_MUTED = bool(value)
    engine = web_engine_instance
    if engine is not None:
        try:
            engine.safe_emit("mute_status_update", {"muted": ALERTS_MUTED})
        except Exception:
            logger.debug("mute_status_update emit failed", exc_info=True)
    _sync_mute_button_state()
    broadcast_alert_queue_state()


def _sync_pause_button_state() -> None:
    """Sync NiceGUI activity feed pause button with ALERTS_PAUSED."""
    def _run() -> None:
        try:
            from modules.uiwindows.activity_feed import sync_pause_button_state

            sync_pause_button_state()
        except Exception as e:
            logger.debug("Could not sync pause button state: %s", e)

    try:
        from .ui_timer import run_on_ui_loop

        run_on_ui_loop(_run)
    except Exception:
        _run()


def _sync_mute_button_state() -> None:
    """Sync NiceGUI activity feed mute button with ALERTS_MUTED."""
    def _run() -> None:
        try:
            from modules.uiwindows.activity_feed import sync_mute_button_state

            sync_mute_button_state()
        except Exception as e:
            logger.debug("Could not sync mute button state: %s", e)

    try:
        from .ui_timer import run_on_ui_loop

        run_on_ui_loop(_run)
    except Exception:
        _run()


# Monotonic id for the current queued alert; only matching client alert_complete advances the queue.
_alert_queue_seq_lock = HubSafeLock()
_alert_queue_seq = 0
EXPECTED_ALERT_COMPLETE_SEQ: int | None = None


def assign_next_alert_queue_seq() -> int:
    """Reserve the next queue_seq for process_alert; clients must echo this in alert_complete."""
    global _alert_queue_seq, EXPECTED_ALERT_COMPLETE_SEQ
    with _alert_queue_seq_lock:
        _alert_queue_seq += 1
        EXPECTED_ALERT_COMPLETE_SEQ = _alert_queue_seq
        return _alert_queue_seq


def begin_alert_playback_session(
    seq: int,
    holders: list[str],
    duration_sec: float,
    delay_between_sec: float,
):
    """Start the holder handshake for this queue_seq."""
    from .alert_playback_session import begin_session

    global EXPECTED_ALERT_COMPLETE_SEQ
    EXPECTED_ALERT_COMPLETE_SEQ = int(seq)
    return begin_session(seq, holders, duration_sec, delay_between_sec)


def abort_alert_playback(reason: str = "abort") -> None:
    """Force-finish the current handshake and release the alert queue."""
    from .alert_playback_session import abort_session

    global EXPECTED_ALERT_COMPLETE_SEQ
    abort_session(reason)
    EXPECTED_ALERT_COMPLETE_SEQ = None
    set_alert_playing(False)


def _apply_playback_session_finished(newly_finished: bool) -> None:
    if not newly_finished:
        return
    global EXPECTED_ALERT_COMPLETE_SEQ
    EXPECTED_ALERT_COMPLETE_SEQ = None
    set_alert_playing(False)


# ---------------------------------------------------------------------------
# Alert queue state (Activity Feed strip / timers / Up next) and skip.
# ---------------------------------------------------------------------------

ALERT_QUEUE_STATE_EVENT = "alert_queue_state"
_queue_state_lock = HubSafeLock()
_queue_state_revision = 0
_queue_state_last_sig: Any = None
_queue_state_ticket = 0  # numbers each reading of the state, so an older one is never sent last
_queue_state_sent_ticket = 0

# An id-less skip this soon after a skip is a double press (or a second open
# copy of a Spore skip control), not a request to skip the next alert too.
SKIP_DOUBLE_PRESS_GUARD_SEC = 0.35
# Open copies of an overlay report the same result at about the same time.
OUTPUT_REPEAT_SEC = 3.0
OUTPUT_SPIN_SEC = 900.0
# Copies that ask for a wheel's winner within this time get the same one.
WHEEL_SHARE_SEC = 2.0
_skip_lock = HubSafeLock()
_last_skip_at = 0.0


def _queue_entry(alert: Any) -> Dict[str, Any]:
    entry = {
        "alert_id": str(getattr(alert, "alert_id", "") or ""),
        "type": str(getattr(alert, "alert_type", "") or ""),
        "username": str(getattr(alert, "username", "") or ""),
    }
    if getattr(alert, "is_replay", False):
        entry["is_replay"] = True
    return entry


def _playing_entry() -> Optional[Dict[str, Any]]:
    """The playing alert, or None once its handshake finished (skip / complete)."""
    if not ALERT_PLAYING:
        return None
    try:
        from .alert_processor import current_alert_info
        from .alert_playback_session import get_session
    except Exception:
        return None
    info = current_alert_info()
    if not info:
        return None
    session = get_session()
    if session is None or session.seq != info.get("queue_seq") or session.finished:
        return None
    entry = {
        "alert_id": info.get("alert_id") or "",
        "type": info.get("type") or "",
        "username": info.get("username") or "",
        "started_at_ms": info.get("started_at_ms"),
        "duration_ms": info.get("duration_ms"),
        "queue_seq": info.get("queue_seq"),
    }
    if info.get("is_replay"):
        entry["is_replay"] = True
    return entry


def _alert_queue_state_body() -> Dict[str, Any]:
    try:
        from .alert_processor import play_order_snapshot

        queued = [_queue_entry(a) for a in play_order_snapshot()]
    except Exception:
        queued = []
    return {
        "paused": bool(ALERTS_PAUSED),
        "muted": bool(ALERTS_MUTED),
        "playing": _playing_entry(),
        "queue": queued,
    }


def get_alert_queue_state() -> Dict[str, Any]:
    """Snapshot of the alert queue for the Activity Feed (app tab and dock).

    {"paused", "muted", "playing": None | {"alert_id", "type", "username",
    "started_at_ms", "duration_ms" (None if unknown), "queue_seq"[, "is_replay"]},
    "queue": [{"alert_id", "type", "username"[, "is_replay"]}, ...] (play order),
    "server_now_ms", "revision"}
    """
    body = _alert_queue_state_body()
    with _queue_state_lock:
        revision = _queue_state_revision
    body["server_now_ms"] = int(time.time() * 1000)
    body["revision"] = revision
    return body


def broadcast_alert_queue_state(force: bool = False) -> Optional[Dict[str, Any]]:
    """Emit "alert_queue_state" when the state changed (or always with force).

    Safe from any thread. Returns the payload that was sent, else None.
    """
    global _queue_state_revision, _queue_state_last_sig, _queue_state_ticket, _queue_state_sent_ticket
    tray = sys.modules.get("modules.tray_controller")
    if tray is not None:
        try:
            tray.sync_alert_state()  # tick Pause / Mute in the tray menu
        except Exception:
            pass
    try:
        while True:
            with _queue_state_lock:
                _queue_state_ticket += 1
                ticket = _queue_state_ticket
            body = _alert_queue_state_body()
            sig = repr(body)
            with _queue_state_lock:
                outdated = ticket < _queue_state_sent_ticket
                if not outdated:
                    _queue_state_sent_ticket = ticket
                    if not force and sig == _queue_state_last_sig:
                        return None
                    if sig != _queue_state_last_sig:
                        _queue_state_revision += 1
                    _queue_state_last_sig = sig
                    body["revision"] = _queue_state_revision
                    break
            if not force:
                return None  # another thread read the state after us and already sent it
        body["server_now_ms"] = int(time.time() * 1000)
        engine = web_engine_instance
        if engine is not None:
            engine.safe_emit(ALERT_QUEUE_STATE_EVENT, body)
        return body
    except Exception as exc:
        logger.debug("alert_queue_state broadcast failed: %s", exc)
        return None


def emit_alert_skip(queue_seq: Optional[int], alert_id: Any = None, source: str = "") -> bool:
    """Tell overlays to stop the alert with this queue_seq right now."""
    engine = web_engine_instance
    if engine is None:
        return False
    payload: Dict[str, Any] = {"source": str(source or "")}
    if queue_seq is not None:
        payload["queue_seq"] = int(queue_seq)
    if alert_id:
        payload["alert_id"] = str(alert_id)
    try:
        return bool(engine.safe_emit("alerts_skip_alert", payload))
    except Exception as exc:
        logger.debug("alerts_skip_alert emit failed: %s", exc)
        return False


def skip_current_alert(alert_id: Optional[str] = None, source: str = "") -> Dict[str, Any]:
    """Skip the playing alert, or drop a queued one. Every skip entry point uses this.

    alert_id None / "" / "current": the playing alert. An id that is queued is
    removed (never plays). Any other id is stale: no-op ``not_playing``, so a late
    or repeated press never ends the next alert.

    Returns {"ok": bool, "skipped_alert_id": str | None, "reason": str}; reason is
    "skipped" | "removed_from_queue" | "not_playing" | "double_press".
    """
    global _last_skip_at
    from .alert_playback_session import get_session
    from . import alert_processor

    aid = str(alert_id or "").strip()
    if aid.lower() in ("current", "none", "null"):
        aid = ""
    with _skip_lock:
        info = alert_processor.current_alert_info()
        session = get_session()
        live = (
            info is not None
            and session is not None
            and session.seq == info.get("queue_seq")
            and not session.finished
        )
        if aid and (not live or info.get("alert_id") != aid):
            removed = alert_processor.remove_queued_alert_by_id(aid)
            if removed is not None:
                logger.info("Skip (%s): removed queued alert %s", source or "?", aid)
                return {"ok": True, "skipped_alert_id": aid, "reason": "removed_from_queue"}
            return {"ok": False, "skipped_alert_id": None, "reason": "not_playing"}
        if not live:
            return {"ok": False, "skipped_alert_id": None, "reason": "not_playing"}
        now = time.monotonic()
        if not aid and now - _last_skip_at < SKIP_DOUBLE_PRESS_GUARD_SEC:
            return {"ok": False, "skipped_alert_id": None, "reason": "double_press"}
        seq = info.get("queue_seq")
        skipped_id = info.get("alert_id") or None
        if not session.force_finish("skip"):
            return {"ok": False, "skipped_alert_id": None, "reason": "not_playing"}
        _last_skip_at = now
    logger.info("Skip (%s): alert %s seq=%s", source or "?", skipped_id, seq)
    emit_alert_skip(seq, skipped_id, source)
    _apply_playback_session_finished(True)
    return {"ok": True, "skipped_alert_id": skipped_id, "reason": "skipped"}


def skip_alert_from_payload(data: Any, source: str = "") -> Dict[str, Any]:
    """skip_current_alert for a socket/HTTP payload ({alert_id} | {queue_seq} | {})."""
    alert_id = None
    if isinstance(data, dict):
        alert_id = data.get("alert_id") or None
        if data.get("type") == "current":
            alert_id = None
        seq = data.get("queue_seq")
        if alert_id is None and seq not in (None, ""):
            try:
                from .alert_processor import current_alert_info

                info = current_alert_info()
                if not info or info.get("queue_seq") != int(seq):
                    return {"ok": False, "skipped_alert_id": None, "reason": "not_playing"}
                alert_id = info.get("alert_id") or None
            except (TypeError, ValueError):
                return {"ok": False, "skipped_alert_id": None, "reason": "not_playing"}
    result = skip_current_alert(alert_id, source=source)
    result = dict(result)
    result["success"] = bool(result.get("ok"))
    return result


_ALERT_SKIP_ACTION_NAMES = frozenset({"skip_alert", "skip", "skip alert"})


def is_alert_skip_template_action(
    template_name: Any, action_name: Any = "", event_name: Any = ""
) -> bool:
    """True for Stream Deck / connector actions that mean "skip the alert"."""
    tn = str(template_name or "").strip().strip("/").lower()
    an = str(action_name or "").strip().lower()
    ev = str(event_name or "").strip().lower()
    if ev in ("alerts_skip_alert", "skip_alert") or an == "skip_alert":
        # "skip_alert" is the global skip control (alerts template, Spore skip
        # controls); it always means the playing alert.
        return True
    return tn == "alerts" and an in _ALERT_SKIP_ACTION_NAMES


# Global flag to track Web Engine status
web_engine_running = False

# Global instance for access by other modules
web_engine_instance = None

# One custom-browser-dock wake per Mycelian process (docks are not OBS inputs).
_obs_dock_reload_done_this_process = False
_obs_dock_reload_lock = HubSafeLock()


def _obs_dock_reload_already_done() -> bool:
    with _obs_dock_reload_lock:
        return _obs_dock_reload_done_this_process


def _claim_obs_dock_reload_this_process() -> bool:
    """Return True if this caller won the one-shot OBS dock-wake gate."""
    global _obs_dock_reload_done_this_process
    with _obs_dock_reload_lock:
        if _obs_dock_reload_done_this_process:
            return False
        _obs_dock_reload_done_this_process = True
        return True


def _reset_obs_dock_reload_gate_for_tests() -> None:
    global _obs_dock_reload_done_this_process
    with _obs_dock_reload_lock:
        _obs_dock_reload_done_this_process = False

# Health state labels (worst-wins priority when computing get_health()["state"])
WEBENGINE_STATE_CRASHED = "Crashed"
WEBENGINE_STATE_STALLED = "Stalled"
WEBENGINE_STATE_OVERLOADED = "Overloaded"
WEBENGINE_STATE_RESTARTING = "Restarting"
WEBENGINE_STATE_STARTING = "Starting"
WEBENGINE_STATE_RUNNING = "Running"
WEBENGINE_STATE_STOPPED = "Stopped"

# Temporary terminal debug during bottleneck calibration (MYCELIAN_BOTTLENECK_DEBUG=1).
_BOTTLENECK_DEBUG_PRINT = False


def _bottleneck_debug_enabled() -> bool:
    if os.environ.get("MYCELIAN_BOTTLENECK_DEBUG", "").lower() in ("1", "true", "yes"):
        return True
    return _BOTTLENECK_DEBUG_PRINT


def _bottleneck_print(msg: str) -> None:
    if _bottleneck_debug_enabled():
        print(f"[BOTTLENECK] {msg}", flush=True)


def _percentile_value(samples: List[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * pct)))
    return float(ordered[idx])


def _count_recent_timestamps(bucket: Deque[float], window_sec: float) -> int:
    cutoff = time.time() - window_sec
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    return len(bucket)


def get_webengine_health() -> Dict[str, Any]:
    """Return overlay server health for footer / diagnostics."""
    inst = web_engine_instance
    if inst is None:
        from .shutdown import is_shutdown_in_progress

        state = (
            WEBENGINE_STATE_STOPPED
            if is_shutdown_in_progress()
            else WEBENGINE_STATE_CRASHED
        )
        return {
            "state": state,
            "connected_clients": 0,
            "is_running": False,
            "thread_alive": False,
            "last_error": None,
            "restart_attempts": 0,
            "overload": False,
            "overload_reasons": [],
            "overload_metrics": {},
            "bottlenecked": False,
            "bottleneck_reasons": [],
            "bottleneck_metrics": {},
            "detail": "",
        }
    return inst.get_health()


def evaluate_bottleneck(
    metrics: Dict[str, Any],
    *,
    is_running: bool = False,
    template_control_emit_worker_started: bool = False,
    hub_tick_drift_ms: float = 3000.0,
    http_p95_ms: float = 750.0,
    tc_oldest_age_ms: float = 500.0,
    tc_queue_depth_hard: int = 40,
    tw_oldest_age_ms: float = 15000.0,
    tw_queue_depth_hard: int = 8,
    slow_request_count: int = 5,
    http_p95_soft_ms: float = 400.0,
    tc_queue_depth_soft: int = 15,
    net_connects_30s: int = 10,
) -> Dict[str, Any]:
    """Evaluate overlay-hub bottleneck flags from collected metrics.

    Twitch Helix proxy wait time only trips when both age and queue depth are
    high — a short burst on the serial API worker is not overlay overload.
    """
    m = metrics or {}
    hard_reasons: List[str] = []
    soft_hits: List[str] = []

    heartbeat_stale = float(m.get("heartbeat_stale_sec") or 0.0)
    hub_drift = float(m.get("hub_tick_drift_ms") or 0.0)
    http_p95 = float(m.get("http_p95_ms") or 0.0)
    slow_recent = int(m.get("slow_requests_recent") or 0)
    tc_age = float(m.get("template_control_oldest_age_ms") or 0.0)
    tc_depth = int(m.get("template_control_queue_depth") or 0)
    tw_age = float(m.get("twitch_api_oldest_age_ms") or 0.0)
    tw_depth = int(m.get("twitch_api_queue_depth") or 0)
    tc_drops = int(m.get("template_control_drops_60s") or 0)
    tw_drops = int(m.get("twitch_api_drops_60s") or 0)
    net_connects = int(m.get("net_connects_30s") or 0)
    emit_errors = int(m.get("socket_emit_errors_60s") or 0)
    worker_alive = bool(m.get("template_control_worker_alive"))

    if heartbeat_stale > 45.0:
        hard_reasons.append(f"heartbeat_stale_sec={heartbeat_stale:.0f}")
    if hub_drift > hub_tick_drift_ms:
        hard_reasons.append(f"hub_tick_drift_ms={hub_drift:.0f}")
    if http_p95 > http_p95_ms:
        hard_reasons.append(f"http_p95_ms={http_p95:.0f}")
    if slow_recent >= slow_request_count:
        hard_reasons.append(f"slow_requests={slow_recent}/{slow_request_count}")
    if tc_age > tc_oldest_age_ms:
        hard_reasons.append(f"template_control_oldest_age_ms={tc_age:.0f}")
    if tc_depth >= tc_queue_depth_hard:
        hard_reasons.append(
            f"template_control_queue_depth={tc_depth}/{tc_queue_depth_hard}"
        )
    if tw_age > tw_oldest_age_ms and tw_depth >= tw_queue_depth_hard:
        hard_reasons.append(
            f"twitch_api_oldest_age_ms={tw_age:.0f}/"
            f"depth={tw_depth}/{tw_queue_depth_hard}"
        )
    if tc_drops > 0:
        hard_reasons.append(f"template_control_drops_60s={tc_drops}")
    if tw_drops > 0:
        hard_reasons.append(f"twitch_api_drops_60s={tw_drops}")
    if is_running and not worker_alive and template_control_emit_worker_started:
        hard_reasons.append("template_control_worker_alive=false")

    if http_p95 > http_p95_soft_ms:
        soft_hits.append(f"http_p95_ms={http_p95:.0f}")
    if tc_depth >= tc_queue_depth_soft:
        soft_hits.append(f"template_control_queue_depth={tc_depth}")
    if net_connects > net_connects_30s:
        soft_hits.append(f"net_connects_30s={net_connects}")
    if emit_errors > 0:
        soft_hits.append(f"socket_emit_errors_60s={emit_errors}")

    reasons = list(hard_reasons)
    if len(soft_hits) >= 2:
        reasons.extend(soft_hits)

    bottlenecked = bool(hard_reasons) or len(soft_hits) >= 2
    return {
        "bottlenecked": bottlenecked,
        "reasons": reasons,
        "hard_reasons": hard_reasons,
        "soft_hits": soft_hits,
    }


_RUN_GENERATION_LOCK = HubSafeLock()


class WebEngine(OverlaySyncMixin):
    # Bumped by every run(). Each run gets a fresh gevent hub on a new thread;
    # loops and the run's finally only touch shared state for their own run, so
    # a frozen hub that unblocks after a restart cannot clobber the new one.
    _run_generation = 0

    # --- Health / bottleneck thresholds --------------------------------------
    _FREEZE_HEALTH_SEC = 60.0
    _STARTING_GRACE_SEC = 15.0
    _QUEUE_MAX_SIZE = 50
    _OVERLOAD_SLOW_REQUEST_COUNT = 5
    _OVERLOAD_SLOW_REQUEST_WINDOW_SEC = 60.0
    _HEALTH_OVERLOAD_LOG_COOLDOWN_SEC = 30.0
    _ALL_TEMPLATE_CONFIGS_RATE_LOG_COOLDOWN_SEC = 10.0
    _SLOW_REQUEST_SEC = 0.5
    _ALL_TEMPLATE_CONFIGS_RATE_LIMIT = 4  # requests per IP per 3s window
    _ALL_TEMPLATE_CONFIGS_RATE_WINDOW_SEC = 3.0
    _ALL_TEMPLATE_CONFIGS_CACHE_TTL = 120.0
    # Within this window a cached body is served as-is (the old 3 s TTL); after
    # it, a body is reused only if no template JSON changed on disk (WE-28).
    _TEMPLATE_CONFIGS_VERIFY_SEC = 3.0
    # /api/template-configs embeds live runtime DB values, which have no
    # change signal of their own: keep its original 3 s freshness.
    _DYNAMIC_CONTROLS_CACHE_TTL = 3.0
    _TEMPLATE_QUEUE_METADATA_CACHE_TTL = 30.0
    _RESTART_THREAD_JOIN_SEC = 15.0 if sys.platform == "win32" else 10.0
    _HTTP_LATENCY_WINDOW_SEC = 60.0
    _HTTP_LATENCY_MAX_SAMPLES = 128
    _HTTP_SLOW_ROUTE_PRINT_MS = 200.0
    # Hard bottleneck trips (any one -> Overloaded)
    _BN_HUB_TICK_DRIFT_MS = 3000.0
    _BN_HTTP_P95_MS = 750.0
    _BN_TC_OLDEST_AGE_MS = 500.0
    _BN_TC_QUEUE_DEPTH_HARD = 40
    # Helix proxy is a serial worker, not the overlay hub. Age alone at 2–4s
    # with a handful of queued requests is a normal burst, not overload.
    _BN_TW_OLDEST_AGE_MS = 15000.0
    _BN_TW_QUEUE_DEPTH_HARD = 8
    # Soft bottleneck trips (two at once -> Overloaded)
    _BN_HTTP_P95_SOFT_MS = 400.0
    _BN_TC_QUEUE_DEPTH_SOFT = 15
    _BN_NET_CONNECTS_30S = 10
    _BN_COUNTER_WINDOW_SEC = 60.0
    _BN_OVERLOAD_HOLD_SEC = 15.0
    _BN_OVERLOAD_CLEAR_SEC = 10.0
    _HEARTBEAT_EXPECTED_INTERVAL_SEC = 10.0
    _STARTUP_CLIENT_SYNC_SETTLE_SEC = 4.0
    _STARTUP_CLIENT_SYNC_OBS_WAIT_SEC = 45.0
    _STARTUP_CLIENT_SYNC_POLL_SEC = 1.0

    def __init__(self, template_dir="templates", host="0.0.0.0", port=5000):
        """
        Initialize the WebEngine server

        Args:
            template_dir (str): Directory containing HTML templates
            host (str): Host IP to run the server on
            port (int): Port number to run the server on
        """
        logger.debug("Initializing WebEngine with host=%s, port=%s", host, port)
        _ensure_server_deps()
        # Use path utils to get correct template directory for exe
        self.template_dir = (
            get_template_path() if template_dir == "templates" else template_dir
        )
        self.host = host
        self.port = port

        # Keep track of registered template routes for dynamic management
        self._registered_template_routes = set()
        self._route_counter = 0  # Counter for unique endpoint names

        # Thread lock for authentication synchronization
        self._auth_lock = HubSafeLock()

        # Custom Sources iframe preview: token -> {template, overrides, ts}
        self._preview_sessions_lock = HubSafeLock()
        self._preview_sessions: Dict[str, Dict[str, Any]] = {}
        # Bumped on every preview-session change; part of the config cache keys.
        self._preview_sessions_rev = 0
        self._container_drafts: Dict[str, str] = {}
        # Custom Sources preview demo loops: sid -> stop flag (legacy —
        # the auto-demo loop has been removed in favour of manual mock
        # buttons in the Spore Studio preview dialog. Kept around so
        # disconnect handlers don't crash on a missing attribute.)
        self._preview_demo_stop: Dict[str, bool] = {}
        # Spore Studio preview iframe: token -> sid (lets the manual
        # mock-event endpoint resolve which client to emit to). Inverse
        # mapping (sid -> token) is maintained so disconnect cleanup is
        # O(1) without scanning the dict.
        self._preview_iframe_sids: Dict[str, Set[str]] = {}
        self._preview_iframe_tokens: Dict[str, str] = {}
        # Pages opened with mycelian_pretend=1, see _is_preview_page
        self._pretend_sids: Set[str] = set()
        # (control event, op) -> (page, when), see _is_second_copy_press
        self._control_presses: Dict[tuple, Tuple[str, float]] = {}
        # (template, event, block, spin) -> {pretend: (page, when)}, see _is_repeated_output
        self._recent_outputs: Dict[tuple, Dict[bool, Tuple[str, float]]] = {}
        # The latest wheel winners, oldest first, see _pick_wheel
        self._wheel_picks: List[Dict[str, Any]] = []
        # (template, control id) -> on, for Stream Deck presses on toggles that aren't saved
        self._toggle_states: Dict[Tuple[str, str], bool] = {}
        # template_name -> {mtime, cfg} for Stream Deck hot-path config resolution
        self._streamdeck_config_cache: Dict[str, Dict[str, Any]] = {}
        self._template_log_rate_limiter = TemplateLogRateLimiter()
        self._hype_train = HypeTrainState()

        # Log template directory info
        logger.debug("Template directory: %s", template_dir)
        logger.debug("Template directory exists: %s", os.path.exists(template_dir))
        if os.path.exists(template_dir):
            logger.debug(
                "Template directory absolute path: %s", os.path.abspath(template_dir)
            )

        # Initialize Flask app and SocketIO with template reloading enabled
        # static_folder=None: Flask's built-in /static route would shadow serve_static_file_standard
        self.app = _overlay_app_class()(
            __name__, template_folder=self.template_dir, static_folder=None
        )
        # orjson for JSON responses (same sorted keys and conversions, faster) (WE-51)
        fast_json.install_flask_provider(self.app)

        # In every build: overlays change while the app runs (Spore Studio, packs, updates). Without
        # this Jinja serves the first version until a restart. _overlay_html_cache keeps it cheap.
        self.app.config["TEMPLATES_AUTO_RELOAD"] = True
        # Overlay assets: ``no-cache`` plus ETag / Last-Modified in every build,
        # so OBS revalidates with a cheap bodyless 304 and a replaced file
        # (same name) shows up immediately instead of up to a day later (WE-29).
        self.app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
        self.app.jinja_env.auto_reload = True

        # Configure SocketIO with increased limits to prevent "Too many packets in payload" errors
        # This can happen during startup when there are rapid bursts of Socket.IO events
        # Cross-thread template control emits (NiceGUI -> Web Engine gevent loop)
        self._template_control_queue: queue.Queue = queue.Queue(
            maxsize=self._QUEUE_MAX_SIZE
        )
        self._template_control_emit_worker_started = False
        self._template_control_emit_worker_lock = HubSafeLock()
        self._persist_lock = HubSafeLock()

        # Generic outbound emit queue for cross-thread Socket.IO emits (alerts,
        # PSN/YouTube updates, theme broadcasts, ...). Emitting on the gevent
        # stack from a foreign OS thread is not thread-safe (gevent queue puts
        # go through hub.loop.run_callback, which may lose wakeups or corrupt
        # the hub), so foreign threads enqueue here and the gevent drain worker
        # performs the actual emit. Ordered, never coalesced (alerts must not
        # be dropped/merged); only full-state game_hook_payload snapshots keep
        # just their newest pending copy.
        # High ceiling: a full queue waits instead of dropping chat or alerts
        # (bounded: see safe_emit for event-loop threads and a dead drain).
        self._safe_emit_priority_queue = _SafeEmitQueue(_SAFE_EMIT_QUEUE_MAX)
        self._safe_emit_queue = _SafeEmitQueue(_SAFE_EMIT_QUEUE_MAX)
        self._emit_drain_last_tick = 0.0
        self._open_emit_wake_pipe()
        self._persist_absence_cache: Dict[tuple, tuple] = {}
        self._runtime_path_index_cache = None
        self._template_config_generation = 0
        self._overlay_html_cache: Dict[str, tuple] = {}
        # OS thread id of the thread running socketio.run (the gevent hub).
        self._server_thread_ident: Optional[int] = None

        # Socket.IO client tracking (observability / heartbeat)
        self._socket_connected_count = 0
        self._socket_connected_lock = HubSafeLock()
        self._heartbeat_task_started = False
        self._heartbeat_lock = HubSafeLock()
        self._startup_client_sync_started = False
        self._startup_client_sync_lock = HubSafeLock()
        self._startup_overlay_recovery_sent = False
        self._overlay_hello_routes: Dict[str, str] = {}
        self._dock_wake_grace_done = False

        # Watchdog: the gevent heartbeat updates this timestamp; a native thread
        # watches it and dumps all thread stacks if the gevent hub stops ticking
        # (the signature of a freeze where OBS sources / Stream Deck stop).
        self._last_gevent_heartbeat: Optional[float] = None
        self._watchdog_thread: Optional[threading.Thread] = None

        # Short-TTL cache for GET /api/all-template-configs (OBS refresh storms)
        # (key, expires_at, payload, generation, fingerprint, verified_at)
        self._all_template_configs_cache: Optional[tuple] = None
        # Spore Studio preview bodies get their own slot: every editor change makes a new
        # preview key, and sharing one slot made each OBS refresh rebuild every config.
        self._all_template_configs_preview_cache: Optional[tuple] = None
        self._all_template_configs_cache_lock = HubSafeLock()
        self._all_template_configs_slow_log_at = 0.0

        # Bounded Twitch API worker (avoids per-request thread + event loop)
        self._twitch_api_queue: queue.Queue = queue.Queue(maxsize=self._QUEUE_MAX_SIZE)
        self._twitch_api_worker_started = False
        self._twitch_api_worker_lock = HubSafeLock()

        # Spore Studio assets watcher: poll only these template asset folders
        self._assets_watch_templates_lock = HubSafeLock()
        self._assets_watch_templates: set = set()
        # Open Spore Studio editors (socket sid -> template) keep their template watched.
        self._assets_watch_editor_sids: Dict[str, str] = {}

        self.socketio = SocketIO(
            self.app,
            cors_allowed_origins=socket_origin_allowed,
            async_mode="gevent",
            # Socket.IO packets encoded with orjson (game hooks, chat, feed payloads)
            json=fast_json,
            # Configure Engine.IO server to handle more packets and larger payloads
            # These settings are passed through to the underlying Engine.IO server
            max_http_buffer_size=10000000,  # 10MB instead of default 1MB
            ping_timeout=60,
            ping_interval=25,
            # Additional Engine.IO configuration to handle packet bursts
            logger=False,  # Disable engineio debug logging
            engineio_logger=False,
        )
        # Outermost WSGI layer so /socket.io (which SocketIO handles before
        # Flask) is filtered on the TCP peer, not X-Forwarded-For.
        self.app.wsgi_app = LocalOnlyMiddleware(self.app.wsgi_app)

        # Throttle for the per-request maintenance hooks below (safety net for
        # the workers armed at startup in run()); only touched on the server
        # thread, so no lock is needed.
        self._maintenance_hooks_last_run = 0.0

        self._register_request_hooks()
        self._register_phone_remote_routes()
        self._register_asset_and_config_routes()
        self._register_spore_studio_editor_routes()
        self._register_spore_studio_container_routes()
        self._register_spore_studio_data_routes()
        self._register_spore_studio_asset_routes()
        self._register_spore_studio_template_routes()
        self._register_spore_studio_safety_routes()
        self._register_streamdeck_routes()

        # WebSocket-based Stream Deck communication handlers
        self.register_streamdeck_websocket_handlers()

        # Process-wide parser: same mtime-keyed results, one cached tree (WE-33)
        self.template_config_parser = get_shared_parser()

        # Register dynamic routes based on HTML templates
        self.register_routes()
        self._registered_container_routes = set()
        self.register_container_routes()

        # Register a catch-all template route AFTER all explicit routes so
        # templates created at runtime (Spore Studio "Create" or files
        # dropped into ``templates/``) become live without an app restart.
        # Flask 3 forbids ``add_url_rule`` after the first request, but
        # this one-time registration during __init__ is safe; subsequent
        # template creations are served by a single fallback that does
        # the disk lookup at request time.
        self._register_template_fallback_route()

        # WebSocket event handlers
        self.register_socket_events()

        # Thread for running the server
        self.server_thread = None
        self._known_server_threads: List[threading.Thread] = []
        # Server threads that already failed a join: their hub is frozen and a
        # thread can't be killed, so later restarts don't wait on them again.
        self._abandoned_server_threads: List[threading.Thread] = []
        self._cached_listener: Any = None
        self._listener_cache_lock = HubSafeLock()
        self.is_running = False

        # Auto-recovery: a native supervisor thread (started by alert_processor)
        # restarts the server when its thread exits or the gevent hub freezes,
        # so OBS browser sources, Stream Deck, and alerts come back without the
        # user having to restart the whole app.
        self._restart_lock = HubSafeLock()
        self._last_restart_ts = float("-inf")  # monotonic, like the other lifecycle times
        self._restart_attempts = 0
        # When the last restart "succeeded". A server that freezes again soon
        # after a successful restart keeps its attempt count, so a hub that
        # re-freezes every cycle reaches the give-up notice instead of looping.
        self._last_restart_success_ts = 0.0
        self._supervisor_thread: Optional[threading.Thread] = None
        self._restart_giveup_notified = False
        self._restart_in_progress = False
        self._foreign_port_wait_active = False
        self._last_run_error: Optional[str] = None
        self._server_started_at: Optional[float] = None

        # Overload / bottleneck tracking
        self._slow_request_times: Deque[float] = deque(maxlen=64)
        self._overload_lock = HubSafeLock()
        self._all_template_configs_rate: Dict[str, Deque[float]] = {}
        self._all_template_configs_rate_lock = HubSafeLock()
        self._all_template_configs_rate_log_at = 0.0
        self._last_reported_health_state: Optional[str] = None
        self._last_overload_health_log_at = 0.0
        self._bottleneck_since_mono: Optional[float] = None
        self._clear_since_mono: Optional[float] = None
        self._held_overloaded = False
        self._http_latency_samples: Deque[Tuple[float, float]] = deque(
            maxlen=self._HTTP_LATENCY_MAX_SAMPLES
        )
        self._http_latency_lock = HubSafeLock()
        self._tc_enqueue_times: Deque[float] = deque(maxlen=self._QUEUE_MAX_SIZE)
        self._tw_enqueue_times: Deque[float] = deque(maxlen=self._QUEUE_MAX_SIZE)
        self._queue_metrics_lock = HubSafeLock()
        self._emit_delivery_lags_ms: Deque[float] = deque(maxlen=64)
        self._tc_drop_times: Deque[float] = deque(maxlen=64)
        self._tw_drop_times: Deque[float] = deque(maxlen=64)
        self._socket_emit_error_times: Deque[float] = deque(maxlen=64)
        self._socket_connect_times: Deque[float] = deque(maxlen=256)
        self._socket_disconnect_times: Deque[float] = deque(maxlen=256)
        self._last_heartbeat_mono: Optional[float] = None
        self._template_control_worker_alive = False
        # Singleflight build flags, guarded by the matching cache locks.
        # Never wait on these with a native Condition -- see the note above
        # _get_all_template_configs_cached.
        self._all_template_configs_building = False
        self._template_queue_metadata_cache: Optional[Tuple[float, bytes]] = None
        self._template_queue_metadata_cache_lock = HubSafeLock()
        self._template_queue_metadata_building = False
        # Short-TTL cache for GET /api/template-configs (dynamic controls)
        self._dynamic_controls_cache: Optional[Tuple[str, float, bytes]] = None
        self._dynamic_controls_cache_lock = HubSafeLock()
        self._dynamic_controls_building = False

    def _register_request_hooks(self) -> None:
        """Checks and headers for every request."""

        # Add CORS headers to all responses for Stream Deck plugin compatibility
        @self.app.before_request
        def _bottleneck_request_start():
            if request.method == "OPTIONS":
                return None
            now = time.monotonic()
            if now - self._maintenance_hooks_last_run >= 5.0:
                self._maintenance_hooks_last_run = now
                try:
                    self._refresh_cached_listener()
                    self.ensure_web_engine_heartbeat()
                    self.ensure_template_control_emit_worker()
                except Exception as exc:
                    logger.debug("WebEngine background workers hook failed: %s", exc)
            path = request.path or ""
            if path.startswith("/assets/"):
                return None
            g._bottleneck_req_start = time.perf_counter()

        @self.app.before_request
        def _editor_routes_own_pages_only():
            if request.method == "OPTIONS":
                return None
            path = request.path or ""
            reads = request.method in ("GET", "HEAD")
            if not path.startswith(_EDITOR_PREFIXES) and (reads or not path.startswith(_OWN_PAGE_WRITE_PREFIXES)):
                return None
            if not _is_home_network_name(request.host) or _is_cross_site_request(
                request.headers.get("Origin"),
                request.headers.get("Sec-Fetch-Site"),
                request.host,
            ):
                logger.warning(
                    "Blocked %s %s from %s (Origin %s)",
                    request.method, path, request.remote_addr, request.headers.get("Origin") or "-",
                )
                return (
                    {"error": "Only Mycelian's own pages can do that."},
                    403,
                    {"Content-Type": "application/json"},
                )
            return None

        @self.app.before_request
        def _streamdeck_routes_paired_only():
            path = request.path or ""
            from .streamdeck_pairing import HEADER, is_streamdeck_route, request_refusal

            if not is_streamdeck_route(path):
                return None
            if request.method == "OPTIONS":
                # Never approve a browser preflight for these routes.
                return ("", 403)
            refusal = request_refusal(
                request.headers.get("Origin"),
                request.headers.get("Sec-Fetch-Site"),
                request.headers.get(HEADER),
            )
            if refusal is None:
                return None
            status, body = refusal
            if status == 403:
                logger.warning(
                    "Blocked a browser call to %s (Origin %s)", path, request.headers.get("Origin") or "-"
                )
            return (json.dumps(body), status, {"Content-Type": "application/json"})

        @self.app.after_request
        def add_cors_headers(response):
            start = getattr(g, "_bottleneck_req_start", None)
            if start is not None:
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                self._record_http_latency(elapsed_ms, request.path or "")
                if elapsed_ms >= self._HTTP_SLOW_ROUTE_PRINT_MS:
                    _bottleneck_print(
                        f"slow_route path={request.path} elapsed={elapsed_ms:.0f}ms"
                    )
            self._note_overlay_page_response(response)
            if (request.path or "").startswith(("/remote", "/api/streamdeck/")):
                # The phone remote is same-origin only, and the Stream Deck routes are
                # for the plugin's own process: no CORS for either.
                return response
            response.headers["Access-Control-Allow-Origin"] = "*"
            response.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, DELETE, OPTIONS"
            )
            response.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, Authorization"
            )
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("CORS headers added to response")
            return response

        # Handle preflight OPTIONS requests
        @self.app.route("/", defaults={"path": ""}, methods=["OPTIONS"])
        @self.app.route("/<path:path>", methods=["OPTIONS"])
        def handle_options(path):
            return (
                "",
                200,
                {
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type, Authorization",
                },
            )

    def _register_phone_remote_routes(self) -> None:
        """The phone remote page and its API."""

        # ---- Phone remote (opt-in, PIN; see modules/phone_remote.py) ----
        def _remote_json(body: Dict[str, Any], status: int = 200):
            response = make_response(json.dumps(body), status)
            response.headers["Content-Type"] = "application/json"
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response

        def _remote_guard(*, need_session: bool = True):
            """None when the request may continue, else the error response."""
            from .phone_remote import COOKIE, HEADER, get_phone_remote, host_ok

            remote = get_phone_remote()
            if not remote.is_enabled():
                return _remote_json({"ok": False, "reason": "off"}, 404)
            if not host_ok(request.host) or request.headers.get(HEADER) != "1" or _is_cross_site_request(
                request.headers.get("Origin"), request.headers.get("Sec-Fetch-Site"), request.host
            ):
                return _remote_json({"ok": False, "reason": "forbidden"}, 403)
            if need_session and not remote.token_ok(request.cookies.get(COOKIE)):
                return _remote_json({"ok": False, "reason": "signin"}, 401)
            return None

        @self.app.route("/remote")
        def phone_remote_page():
            from .phone_remote import get_phone_remote, host_ok

            if not get_phone_remote().is_enabled():
                return "Not found", 404
            if not host_ok(request.host):
                return "Open the phone remote with this computer's IP address.", 403
            page = get_assets_path("default_assets/phone_remote.html")
            try:
                with open(page, "r", encoding="utf-8") as fh:
                    html_text = fh.read()
            except OSError:
                return "Phone remote page missing", 500
            response = make_response(html_text)
            response.headers["Content-Type"] = "text/html; charset=utf-8"
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            )
            return response

        @self.app.route("/remote/api/login", methods=["POST"])
        def phone_remote_login():
            from .phone_remote import COOKIE, TOKEN_MAX_AGE_S, get_phone_remote

            blocked = _remote_guard(need_session=False)
            if blocked is not None:
                return blocked
            remote = get_phone_remote()
            ip = request.remote_addr or "unknown"
            body = request.get_json(silent=True)
            pin = body.get("pin") if isinstance(body, dict) else None
            ok, value = remote.try_pin(ip, pin)
            if not ok:
                wait = int(remote.locked_for(ip))
                return _remote_json({"ok": False, "reason": value, "retry_after": wait}, 429 if wait else 401)
            response = _remote_json({"ok": True})
            response.set_cookie(COOKIE, value, max_age=TOKEN_MAX_AGE_S, httponly=True, samesite="Strict",
                                path="/remote")
            return response

        @self.app.route("/remote/api/logout", methods=["POST"])
        def phone_remote_logout():
            from .phone_remote import COOKIE

            blocked = _remote_guard(need_session=False)
            if blocked is not None:
                return blocked
            response = _remote_json({"ok": True})
            response.delete_cookie(COOKIE, path="/remote")
            return response

        @self.app.route("/remote/api/state", methods=["GET"])
        def phone_remote_state():
            from .phone_remote import COOKIE, TOKEN_MAX_AGE_S, TOKEN_RENEW_AFTER_S, get_phone_remote

            blocked = _remote_guard()
            if blocked is not None:
                return blocked
            remote = get_phone_remote()
            response = _remote_json({"ok": True, **remote.state()})
            age = remote.token_age(request.cookies.get(COOKIE))
            if age is not None and age > TOKEN_RENEW_AFTER_S:  # keep a phone in use signed in
                response.set_cookie(COOKIE, remote.issue_token(), max_age=TOKEN_MAX_AGE_S, httponly=True,
                                    samesite="Strict", path="/remote")
            return response

        @self.app.route("/remote/api/action", methods=["POST"])
        def phone_remote_action():
            from .phone_remote import get_phone_remote

            blocked = _remote_guard()
            if blocked is not None:
                return blocked
            data = request.get_json(silent=True)
            data = data if isinstance(data, dict) else {}
            remote = get_phone_remote()
            if data.get("connector"):
                ok, message = self._run_off_hub(remote.run_connector, str(data.get("connector")))
            else:
                ok, message = self._run_off_hub(remote.run_action, str(data.get("action") or ""))
            return _remote_json({"ok": ok, "message": message})

    def _register_asset_and_config_routes(self) -> None:
        """Files, template settings, health and other data overlays load."""

        @self.app.route("/replay/<token>")
        def serve_instant_replay(token):
            """A replay saved by Instant replay (only registered files, by random token)."""
            from . import instant_replay

            path = instant_replay.lookup(token)
            if not path:
                return "Replay not found", 404
            return send_from_directory(
                os.path.dirname(path), os.path.basename(path), mimetype=instant_replay.mimetype_for(path)
            )

        # Add custom static file route to handle subdirectories properly
        @self.app.route("/assets/<path:filename>")
        def serve_static_file(filename):
            _static_debug = logger.isEnabledFor(logging.DEBUG)
            if _static_debug:
                logger.debug(
                    "Custom route: Attempting to serve static file: %s", filename
                )
            full_path = _resolved_assets_file(filename)

            try:
                if full_path:
                    directory_path = os.path.dirname(full_path)
                    filename_only = os.path.basename(full_path)
                    return _send_asset(directory_path, filename_only)
                else:
                    logger.warning("Static file not found or outside assets: %s", filename)
                    return f"File not found: {filename}", 404
            except Exception as e:
                logger.error(
                    f"Error serving static file {filename}: {str(e)}", exc_info=True
                )
                return f"Error serving file: {filename}", 500

        # Also add the standard /static/ route with the same functionality for backward compatibility
        @self.app.route("/static/<path:filename>")
        def serve_static_file_standard(filename):
            full_path = _resolved_assets_file(filename)

            try:
                if full_path:
                    directory_path = os.path.dirname(full_path)
                    filename_only = os.path.basename(full_path)
                    return _send_asset(directory_path, filename_only)
                else:
                    logger.warning("Static file not found or outside assets: %s", filename)
                    return f"File not found: {filename}", 404
            except Exception as e:
                logger.error(
                    f"Error serving static file {filename}: {str(e)}", exc_info=True
                )
                return f"Error serving file: {filename}", 500

        # Add debug route to list available static files
        @self.app.route("/debug/static")
        def debug_static():
            if not _dev_debug_endpoints_enabled():
                return {"error": "Not found"}, 404
            assets_path = get_assets_path()
            files_list = []

            if os.path.exists(assets_path):
                for root, dirs, files in os.walk(assets_path):
                    for file in files:
                        rel_path = os.path.relpath(
                            os.path.join(root, file), assets_path
                        )
                        files_list.append(rel_path)

            from .path_utils import get_working_directory

            return {
                "assets_path": assets_path,
                "working_directory": get_working_directory(),
                "files": sorted(files_list),
                "assets_exists": os.path.exists(assets_path),
            }

        # Add route to serve template configurations with dynamic controls
        @self.app.route("/api/template-configs")
        def serve_template_configs():
            """Serve template configurations with dynamic controls as JSON"""
            try:
                preview_tok = request.cookies.get("mycelian_preview_token") or ""
                payload_bytes, _cache_hit = self._get_dynamic_controls_configs_cached(
                    preview_tok
                )
                return payload_bytes, 200, {"Content-Type": "application/json"}

            except Exception as e:
                logger.error(f"Error serving template configs: {str(e)}", exc_info=True)
                return (
                    {"error": "Failed to load template configurations"},
                    500,
                    {"Content-Type": "application/json"},
                )

        # Add route to serve ALL template configurations (raw JSON files)
        @self.app.route("/api/health")
        def web_engine_health():
            """Lightweight liveness probe for restart / port-conflict detection."""
            health = self.get_health()
            # RESTARTING counts as alive: if this handler is answering, the new
            # listener is up; returning 503 here made _do_restart's recovery
            # poll fail forever (restart_in_progress is still set while it
            # polls) and produced false "could not restart" notifications.
            code = (
                200
                if health["state"]
                in (
                    WEBENGINE_STATE_RUNNING,
                    WEBENGINE_STATE_OVERLOADED,
                    WEBENGINE_STATE_STARTING,
                    WEBENGINE_STATE_RESTARTING,
                )
                else 503
            )
            return health, code, {"Content-Type": "application/json"}

        @self.app.route("/api/dock-boot.js")
        def dock_boot_ping():
            """Tiny JS ping used by the OBS dock waiter page (file:// boot)."""
            return (
                "/* mycelian-dock-boot */\n",
                200,
                {
                    "Content-Type": "application/javascript; charset=utf-8",
                    "Cache-Control": "no-store",
                },
            )

        @self.app.route("/api/all-template-configs")
        def serve_all_template_configs():
            """Serve ALL template configurations as raw JSON"""
            preview_tok = request.cookies.get("mycelian_preview_token") or ""
            # Cache hits are nearly free -- serve them before rate limiting so
            # OBS refresh storms (many sources, all 127.0.0.1) don't 429 each
            # other. Only requests that would trigger a rebuild are limited.
            cached_payload = self._peek_all_template_configs_cache(preview_tok)
            if cached_payload is not None:
                return (
                    cached_payload,
                    200,
                    {"Content-Type": "application/json"},
                )
            client_key = (request.remote_addr or "unknown").strip()
            if self._all_template_configs_rate_limited(client_key):
                now = time.time()
                if now >= self._all_template_configs_rate_log_at:
                    self._all_template_configs_rate_log_at = (
                        now + self._ALL_TEMPLATE_CONFIGS_RATE_LOG_COOLDOWN_SEC
                    )
                    logger.warning(
                        "serve_all_template_configs rate_limited client=%s "
                        "(OBS refresh storm)",
                        client_key,
                    )
                return (
                    {"error": "Rate limited; retry shortly"},
                    429,
                    {
                        "Content-Type": "application/json",
                        "Retry-After": str(
                            int(self._ALL_TEMPLATE_CONFIGS_RATE_WINDOW_SEC)
                        ),
                    },
                )
            t0 = time.time()
            try:
                payload_bytes, cache_hit = self._get_all_template_configs_cached(
                    preview_tok
                )
                elapsed = time.time() - t0
                if elapsed > self._SLOW_REQUEST_SEC:
                    self._record_slow_request("all-template-configs", elapsed)
                if (
                    elapsed > self._SLOW_REQUEST_SEC
                    and time.time() >= self._all_template_configs_slow_log_at
                ):
                    self._all_template_configs_slow_log_at = time.time() + 30.0
                    try:
                        template_count = len(json.loads(payload_bytes.decode("utf-8")))
                    except Exception:
                        template_count = -1
                    logger.warning(
                        "serve_all_template_configs slow: %.3fs (%s templates, "
                        "cache_hit=%s cache_key=%r)",
                        elapsed,
                        template_count,
                        cache_hit,
                        preview_tok[:8] if preview_tok else "",
                    )
                return (
                    payload_bytes,
                    200,
                    {"Content-Type": "application/json"},
                )

            except Exception as e:
                logger.error(
                    f"Error serving all template configs: {str(e)}", exc_info=True
                )
                return (
                    {"error": "Failed to load template configurations"},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/template-config/<template_name>")
        def serve_single_template_config(template_name: str):
            """Serve one template's raw JSON (preview hot-reload without loading all configs)."""
            try:
                name = (template_name or "").strip()
                if not name or "/" in name or "\\" in name:
                    return {"error": "Invalid template name"}, 400
                parser = self.template_config_parser
                if not parser.config_file_exists(name):
                    return {"error": "Template configuration not found"}, 404
                preview_tok = request.cookies.get("mycelian_preview_token")
                config = parser.load_config(
                    name, include_dynamic_controls=False, create=False
                )
                self._merge_preview_session_into_config(preview_tok, name, config)
                return config, 200, {"Content-Type": "application/json"}
            except Exception as e:
                logger.error(
                    "Error serving template config for %s: %s",
                    template_name,
                    e,
                    exc_info=True,
                )
                return (
                    {"error": "Failed to load template configuration"},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/factorio-icon/<name>.png")
        def serve_factorio_icon(name: str):
            """Serve a cropped Factorio item/fluid icon from the local install."""
            try:
                from .game_hooks.factorio_icons import cropped_png_bytes

                data = cropped_png_bytes(name or "")
                if not data:
                    return make_response(b"", 404)
                resp = make_response(data)
                resp.headers["Content-Type"] = "image/png"
                resp.headers["Cache-Control"] = "public, max-age=86400"
                return resp
            except Exception as e:
                logger.debug("factorio icon %s: %s", name, e)
                return make_response(b"", 404)

        self._register_game_tracker_routes()

        @self.app.route("/now-playing-art/<key>")
        def serve_now_playing_art(key: str):
            """The picture of the song another player on this computer plays (modules/system_media.py)."""
            from .system_media import get_system_media

            data = get_system_media().art(key)
            resp = make_response(data, 200 if data else 404)
            if data:
                resp.headers["Content-Type"] = "image/jpeg"
                resp.headers["Cache-Control"] = "public, max-age=86400"
            return resp

        @self.app.route("/api/template-queue-metadata")
        def serve_template_queue_metadata():
            """Slim per-template Duration/Queued fields for alerts queue timing."""
            try:
                payload_bytes, cache_hit = self._get_template_queue_metadata_cached()
                return (
                    payload_bytes,
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    "Error serving template queue metadata: %s", e, exc_info=True
                )
                return (
                    {"error": "Failed to load template queue metadata"},
                    500,
                    {"Content-Type": "application/json"},
                )

    def _register_spore_studio_editor_routes(self) -> None:
        """The Spore Studio editor pages and the lists it shows."""

        # ------------------------------------------------------------------
        # Spore Studio — visual template editor endpoints.
        # The editor itself is a static HTML/JS bundle under
        # assets/default_assets/spore_studio/ that runs inside an iframe in
        # the NiceGUI tab. These endpoints are the bridge between that
        # bundle and the Mycelian filesystem.
        # ------------------------------------------------------------------
        @self.app.route("/_spore_studio_editor")
        def serve_spore_studio_editor():
            """Serve the Spore Studio editor shell HTML."""
            editor_path = get_assets_path(
                os.path.join("default_assets", "spore_studio", "editor.html")
            )
            if not os.path.isfile(editor_path):
                return ("Spore Studio editor bundle missing.", 500)
            try:
                with open(editor_path, encoding="utf-8") as f:
                    html = f.read()
                html = _inject_theme_vars(html)
                html = _inject_spore_animation_css(html)
                response = make_response(html)
                response.headers["Content-Type"] = "text/html; charset=utf-8"
                return response
            except Exception as e:
                logger.error("Error serving Spore Studio editor: %s", e)
                return (f"Error serving editor: {e}", 500)

        @self.app.route("/_spore_studio_js_editor")
        def serve_spore_studio_js_popout():
            """Serve the pop-out Advanced JS editor (the editor.html dialog on its own page)."""
            from .spore_studio.js_context import popout_page_html

            editor_path = get_assets_path(
                os.path.join("default_assets", "spore_studio", "editor.html")
            )
            try:
                with open(editor_path, encoding="utf-8") as f:
                    page = popout_page_html(f.read())
            except OSError as e:
                logger.error("Error reading Spore Studio editor for the JS pop-out: %s", e)
                page = None
            if not page:
                return ("Spore Studio editor bundle missing.", 500)
            response = make_response(_inject_theme_vars(page))
            response.headers["Content-Type"] = "text/html; charset=utf-8"
            return response

        @self.app.route("/api/spore-studio/js-popout/open", methods=["POST"])
        def spore_studio_js_popout_open():
            """Open the pop-out Advanced JS editor in the default browser.

            Spore Studio inside the app window is an iframe whose window.open is ignored,
            so the server opens the page (like "Open externally" does).
            """
            from urllib.parse import urlencode

            from .spore_studio.js_context import valid_channel

            if not _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
                return ({"error": "Only this computer can open the editor window."}, 403,
                        {"Content-Type": "application/json"})
            payload = _json_object()
            channel = payload.get("channel")
            template = payload.get("template")
            if not valid_channel(channel) or not isinstance(template, str) or len(template) > 200:
                return ({"error": "channel and template are required"}, 400,
                        {"Content-Type": "application/json"})
            url = (
                f"http://127.0.0.1:{self.port}/_spore_studio_js_editor?"
                + urlencode({"channel": channel, "template": template})
            )
            try:
                import webbrowser

                opened = webbrowser.open(url, new=1)
            except Exception as e:
                logger.warning("Couldn't open the Advanced JS pop-out: %s", e)
                opened = False
            if not opened:
                return ({"error": "No browser could be opened.", "url": url}, 500,
                        {"Content-Type": "application/json"})
            return {"ok": True, "url": url}, 200, {"Content-Type": "application/json"}

        @self.app.route("/api/spore-studio/js-context", methods=["POST"])
        def spore_studio_js_context():
            """Scripts of the compiled draft template, for the Advanced JS checker and reference."""
            try:
                from .spore_studio import save_pipeline as _sp
                from .spore_studio.js_context import template_scripts

                payload = _json_object()
                model = payload.get("model")
                if not isinstance(model, dict):
                    return (
                        {"error": "model is required"},
                        400,
                        {"Content-Type": "application/json"},
                    )
                def _scripts():
                    if model.get("legacy"):
                        html = _sp._load_existing_html(
                            _sp._validate_name(model.get("template_name") or "")
                        ) or ""
                    else:
                        html, _config = self._spore_compile_draft(model)
                    return template_scripts(html, assets_root=get_assets_path())

                # Compiling the draft and reading its scripts runs off the hub.
                scripts = self._run_off_hub(_scripts)
                return (
                    {"scripts": scripts},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                status = 400 if type(e).__name__ == "SporeStudioError" else 500
                if status == 500:
                    logger.error("Spore Studio js-context error: %s", e, exc_info=True)
                return (
                    {"error": str(e)},
                    status,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/events")
        def serve_spore_studio_events():
            """Return the curated event + action registry for the binding picker."""
            try:
                from .spore_studio import event_registry as _ev

                return (
                    _ev.get_event_registry(),
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio events endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/live-info")
        def spore_studio_live_info():
            """Connected accounts, OBS scenes and audio sources, and variables, for the rule window."""
            from . import overlay_numbers

            return self._run_off_hub(overlay_numbers.about)

        @self.app.route("/api/spore-studio/event-samples")
        def serve_spore_studio_event_samples():
            """Return the sample events the rule window tests with (polls, games, lists)."""
            try:
                from .spore_studio import preview_mocks as _pm

                return _pm.event_samples(), 200, {"Content-Type": "application/json"}
            except Exception as e:
                logger.error("Spore Studio event samples endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/data-sources")
        def serve_spore_studio_data_sources():
            """Return curated data sources for counters and data displays."""
            try:
                from .spore_studio import data_source_registry as _ds

                return (
                    _ds.get_data_source_registry(),
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio data-sources endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/data-catalog")
        def serve_spore_studio_data_catalog():
            """Unified Data feed catalog: sources, events, template outputs, targets."""
            try:
                from .spore_studio import data_feed_registry as _df

                return (
                    _df.get_data_catalog(),
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio data-catalog endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/control-actions")
        def serve_spore_studio_control_actions():
            """Return curated dynamic control actions for Source Controls."""
            try:
                from .spore_studio import control_action_registry as _ca

                return (
                    _ca.get_control_action_registry(),
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio control-actions endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/templates")
        def serve_spore_studio_templates():
            """List all templates with a Spore Studio sidecar plus legacy ones."""
            try:
                from .spore_studio import save_pipeline as _sp

                spore, legacy = _sp.list_spore_templates()
                return (
                    {"spore_templates": spore, "legacy_templates": legacy, "edited": _sp.last_edited([*spore, *legacy])},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio templates endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/container-templates")
        def serve_spore_studio_container_templates():
            """List every template that can be placed in a container."""
            try:
                from .spore_studio.containers import list_member_templates

                return (
                    list_member_templates(),
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Container template list error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

    def _register_spore_studio_container_routes(self) -> None:
        """Containers: list, preview, save, delete and duplicate."""

        @self.app.route("/api/spore-studio/containers")
        def serve_spore_studio_containers():
            try:
                from .spore_studio.containers import list_containers

                return (
                    {"containers": list_containers()},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Container list error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/containers/<route>")
        def serve_spore_studio_container(route):
            try:
                from .spore_studio.containers import load_container

                model = load_container(route)
                if model is None:
                    return (
                        {"error": "This scene wasn't found."},
                        404,
                        {"Content-Type": "application/json"},
                    )
                return model, 200, {"Content-Type": "application/json"}
            except Exception as e:
                logger.error("Container load error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/containers/create", methods=["POST"])
        def create_spore_studio_container():
            try:
                from .spore_studio.containers import ContainerError, create_container

                payload = _json_object()
                try:
                    model = create_container(
                        payload.get("name") or "",
                        payload.get("route") or None,
                        width=int(payload.get("width") or 1920),
                        height=int(payload.get("height") or 1080),
                    )
                except (ContainerError, TypeError, ValueError, OverflowError) as exc:
                    return (
                        {"error": str(exc)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                return {"ok": True, "container": model}, 200, {
                    "Content-Type": "application/json"
                }
            except Exception as e:
                logger.error("Container create error: %s", e, exc_info=True)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/containers/preview", methods=["POST"])
        def preview_spore_studio_container():
            """Serve an unsaved container shell. The live route still requires save."""
            try:
                import secrets

                from .spore_studio.containers import ContainerError, render_shell

                payload = _json_object()
                model = payload.get("container")
                if not isinstance(model, dict):
                    return (
                        {"error": "Request body must include a 'container' object."},
                        400,
                        {"Content-Type": "application/json"},
                    )
                try:
                    html = render_shell(model, pretend=True)
                except ContainerError as exc:
                    return (
                        {"error": str(exc)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                token = secrets.token_urlsafe(8)
                if len(self._container_drafts) > 20:
                    self._container_drafts.pop(next(iter(self._container_drafts)))
                self._container_drafts[token] = html
                return (
                    {"ok": True, "url": f"/_spore_container_preview/{token}"},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Container preview error: %s", e, exc_info=True)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/_spore_container_preview/<token>")
        def serve_spore_container_preview(token):
            html = self._container_drafts.get(str(token))
            if not html:
                return ("Preview expired. Click Preview again in Spore Studio \u2192 Scenes.", 404)
            return html, 200, {"Content-Type": "text/html; charset=utf-8"}

        @self.app.route("/api/spore-studio/containers/preview/open", methods=["POST"])
        def open_spore_container_preview():
            """Open a container draft preview in the default browser.

            Spore Studio inside the app window is an iframe whose window.open is ignored.
            Only an existing draft token is accepted, so nothing but this server's own
            /_spore_container_preview/<token> page can be opened.
            """
            if not _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
                return ({"error": "Only this computer can open the preview."}, 403,
                        {"Content-Type": "application/json"})
            payload = _json_object()
            token = payload.get("token")
            if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", token)
                    or token not in self._container_drafts):
                return ({"error": "Preview expired. Click Preview again."}, 400,
                        {"Content-Type": "application/json"})
            url = f"http://127.0.0.1:{self.port}/_spore_container_preview/{token}"
            try:
                import webbrowser

                opened = webbrowser.open(url, new=1)
            except Exception as e:
                logger.warning("Couldn't open the container preview: %s", e)
                opened = False
            if not opened:
                return ({"error": "No browser could be opened.", "url": url}, 500,
                        {"Content-Type": "application/json"})
            return {"ok": True, "url": url}, 200, {"Content-Type": "application/json"}

        @self.app.route("/api/spore-studio/containers/save", methods=["POST"])
        def save_spore_studio_container():
            try:
                from .spore_studio.containers import ContainerChanged, ContainerError, save_container

                payload = _json_object()
                model = payload.get("container")
                if not isinstance(model, dict):
                    return (
                        {"error": "Request body must include a 'container' object."},
                        400,
                        {"Content-Type": "application/json"},
                    )
                try:
                    saved = save_container(
                        model,
                        previous_route=payload.get("previous_route"),
                        base=None if payload.get("force") is True else payload.get("base"),
                    )
                except ContainerChanged as exc:
                    return (
                        {"error": str(exc), "changed": True},
                        409,
                        {"Content-Type": "application/json"},
                    )
                except ContainerError as exc:
                    return (
                        {"error": str(exc)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                self._scene_renamed(payload.get("previous_route"), saved["route"])
                self._scene_saved(payload, saved["route"])
                return {"ok": True, "container": saved}, 200, {
                    "Content-Type": "application/json"
                }
            except Exception as e:
                logger.error("Container save error: %s", e, exc_info=True)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/containers/delete", methods=["POST"])
        def delete_spore_studio_container():
            try:
                from .spore_studio.containers import ContainerError
                from .spore_studio.template_bin import delete_scene

                payload = _json_object()
                try:
                    item = self._run_off_hub(self._spore_write, delete_scene, payload.get("route") or "")
                except ContainerError as exc:
                    return (
                        {"error": str(exc)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                return {"ok": True, "bin": item}, 200, {"Content-Type": "application/json"}
            except Exception as e:
                logger.error("Container delete error: %s", e, exc_info=True)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/containers/duplicate", methods=["POST"])
        def duplicate_spore_studio_container():
            try:
                from .spore_studio.containers import (
                    ContainerError,
                    duplicate_container,
                )

                payload = _json_object()
                try:
                    model = duplicate_container(
                        payload.get("route") or "",
                        payload.get("name") or "",
                        payload.get("new_route") or "",
                    )
                except ContainerError as exc:
                    return (
                        {"error": str(exc)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                return {"ok": True, "container": model}, 200, {
                    "Content-Type": "application/json"
                }
            except Exception as e:
                logger.error("Container duplicate error: %s", e, exc_info=True)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

    def _scene_saved(self, payload: Dict[str, Any], route: str) -> None:
        """The editor's unsaved work on the scene is saved now, also under the address it had before."""
        if payload.get("draft_owner"):
            from .spore_studio import unsaved_work as _uw

            for address in {route, str(payload.get("previous_route") or route)}:
                self._run_off_hub(lambda a=address: _uw.drop(_uw.SCENE, a, owner=str(payload["draft_owner"])))

    def _scene_renamed(self, old: Any, new: str) -> None:
        """Connectors that show or hide a box follow the scene's new address."""
        if not isinstance(old, str) or not old.strip() or old.strip() == new:
            return

        def follow() -> None:
            try:
                from .connector_manager import get_manager

                if get_manager().rename_scene(old.strip(), new):
                    return
            except Exception:
                logger.warning("Connectors could not follow the scene %s", old, exc_info=True)
            from .notification_engine import notify

            notify(
                f"Connectors that show or hide a box still use the old scene /{old.strip()}.",
                type="warning",
                source="spore_studio",
                title=f"Scene is now /{new}, but not everywhere",
                hint="Open those connectors and choose the scene again.",
            )

        # Reads and writes the database.
        threading.Thread(target=follow, name="scene-rename", daemon=True).start()

    def _register_spore_studio_data_routes(self) -> None:
        """Models, live state, preferences and fonts for the editor."""

        @self.app.route("/api/spore-studio/poll-state/<template_name>")
        def serve_spore_studio_poll_state(template_name):
            """Live poll snapshot for the Spore Studio canvas preview."""
            try:
                from .poll_manager import get_poll_manager

                snapshot = get_poll_manager().get_overlay_state(template_name)
                return snapshot, 200, {"Content-Type": "application/json"}
            except Exception as e:
                logger.error("Spore Studio poll state error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/prediction-state/<template_name>")
        def serve_spore_studio_prediction_state(template_name):
            """Live prediction snapshot for the Spore Studio canvas preview."""
            try:
                from .prediction_manager import get_prediction_manager

                snapshot = get_prediction_manager().get_overlay_state(template_name)
                return snapshot, 200, {"Content-Type": "application/json"}
            except Exception as e:
                logger.error("Spore Studio prediction state error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/model/<template_name>")
        def serve_spore_studio_model(template_name):
            """Return the editor model (sidecar or legacy fallback) for a template."""
            try:
                from .spore_studio import template_parser_back as _tpb
                from .spore_studio import template_versions as _tv

                # Read first: a save in between then counts as a change, never as seen.
                loaded = _tv.revision(template_name)
                model = _tpb.parse_existing(template_name)
                if isinstance(model, dict) and not model.get("legacy"):
                    from .spore_studio import preview_mocks as _pm

                    model = dict(model)
                    model["preview_mocks"] = _pm.derive_preview_mocks(model)
                    model["loaded_revision"] = loaded  # the editor keeps it beside the model
                return model, 200, {"Content-Type": "application/json"}
            except FileNotFoundError:  # renamed or deleted meanwhile
                return ({"error": f"There is no overlay named “{template_name}” anymore."}, 404,
                        {"Content-Type": "application/json"})
            except Exception as e:
                logger.error("Spore Studio model endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/ui-prefs", methods=["GET", "POST"])
        def spore_studio_ui_prefs():
            """Persisted editor UI flags (the desktop window drops localStorage)."""
            try:
                from .spore_studio import ui_prefs as _up

                if request.method == "POST":
                    payload = _json_object()
                    prefs = _up.update_prefs(payload)
                else:
                    prefs = _up.load_prefs()
                return (prefs, 200, {"Content-Type": "application/json"})
            except Exception as e:
                logger.error("Spore Studio ui-prefs endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/obs-link", methods=["GET", "POST"])
        def spore_studio_obs_link():
            """Last step of a guide: is this overlay in OBS (GET), put it in a scene (POST)."""
            if not _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
                return ({"error": "forbidden"}, 403, {"Content-Type": "application/json"})
            from .spore_studio import obs_link as _ol

            payload = (request.get_json(silent=True) if request.method == "POST"
                       else request.args.to_dict())
            body, code = self._run_off_hub(_ol.handle, self, request.method, payload)
            return (body, code, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/style-rules")
        def serve_spore_studio_style_rules():
            """Return which element props become CSS, so the canvas matches the overlay."""
            try:
                from .spore_studio import template_codegen as _tc

                return (
                    _tc.editor_style_rules(),
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio style-rules endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/fonts")
        def serve_spore_studio_fonts():
            """Return fonts from assets/default_assets/fonts for the editor picker."""
            try:
                from .spore_studio import fonts_registry as _fr

                return (
                    _fr.get_font_registry(),
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio fonts endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

    def _register_spore_studio_asset_routes(self) -> None:
        """Media files of a template."""

        @self.app.route(
            "/api/spore-studio/assets/<template_name>/upload", methods=["POST"]
        )
        def upload_spore_studio_asset(template_name):
            try:
                from .spore_studio import assets_watcher as _aw

                uploaded = request.files.get("file")
                if uploaded is None or not uploaded.filename:
                    return (
                        {"error": "Choose a file to upload."},
                        400,
                        {"Content-Type": "application/json"},
                    )
                filename, stream = uploaded.filename, uploaded.stream
                snapshot = self._run_off_hub(  # a video can be hundreds of megabytes
                    lambda: _aw.save_uploaded_asset(template_name, filename, stream.read())
                )
                return snapshot, 200, {"Content-Type": "application/json"}
            except ValueError as e:
                return ({"error": str(e)}, 400, {"Content-Type": "application/json"})
            except Exception as e:
                logger.error("Spore Studio asset upload error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route(
            "/api/spore-studio/assets/<template_name>/bring", methods=["POST"]
        )
        def bring_spore_studio_assets(template_name):
            """Blocks pasted from another template: their media comes along."""
            try:
                from .spore_studio import paste_media as _pm

                elements = _json_object().get("elements")
                result = self._run_off_hub(lambda: _pm.bring_to(template_name, elements))
                return result, 200, {"Content-Type": "application/json"}
            except ValueError as e:
                return ({"error": str(e)}, 400, {"Content-Type": "application/json"})
            except Exception as e:
                logger.error("Spore Studio paste media error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route(
            "/api/spore-studio/assets/<template_name>/delete", methods=["POST"]
        )
        def delete_spore_studio_asset(template_name):
            try:
                from .spore_studio import assets_watcher as _aw

                payload = _json_object()
                snapshot = _aw.delete_asset(
                    template_name, str(payload.get("rel_path") or "")
                )
                return snapshot, 200, {"Content-Type": "application/json"}
            except ValueError as e:
                return ({"error": str(e)}, 400, {"Content-Type": "application/json"})
            except Exception as e:
                logger.error("Spore Studio asset delete error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route(
            "/api/spore-studio/assets/<template_name>/reveal", methods=["POST"]
        )
        def reveal_spore_studio_assets(template_name):
            try:
                from .spore_studio import assets_watcher as _aw

                folder = _aw.reveal_assets_folder(template_name)
                return (
                    {"ok": True, "folder": folder},
                    200,
                    {"Content-Type": "application/json"},
                )
            except ValueError as e:
                return ({"error": str(e)}, 400, {"Content-Type": "application/json"})
            except Exception as e:
                logger.error("Spore Studio asset reveal error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

        @self.app.route("/api/spore-studio/assets/<template_name>")
        def serve_spore_studio_assets(template_name):
            """Return the asset tree for a single template (drives the asset browser)."""
            try:
                from .spore_studio import assets_watcher as _aw

                snapshot = _aw.request_snapshot(template_name)
                return snapshot, 200, {"Content-Type": "application/json"}
            except ValueError as e:
                return ({"error": str(e)}, 400, {"Content-Type": "application/json"})
            except Exception as e:
                logger.error("Spore Studio assets endpoint error: %s", e)
                return ({"error": str(e)}, 500, {"Content-Type": "application/json"})

    def _register_spore_studio_template_routes(self) -> None:
        """Save, preview, create, delete and export templates."""

        @self.app.route("/api/spore-studio/follow-rename", methods=["POST"])
        def follow_spore_studio_rename():
            """The layout an editor has open, pointed at a template's new name (nothing is written)."""
            try:
                from .spore_studio import preview_mocks as _pm
                from .spore_studio import template_versions as _tv

                payload = _json_object()
                model, old, new = payload.get("model"), payload.get("old"), payload.get("new")
                if not isinstance(model, dict) or not (isinstance(old, str) and old and isinstance(new, str) and new):
                    return {"error": "model, old and new are required"}, 400, {"Content-Type": "application/json"}
                model.pop("preview_mocks", None)
                followed, loaded = self._run_off_hub(_tv.follow, model, old, new, payload.get("loaded_revision"))
                changed = followed != model
                if not followed.get("legacy"):
                    followed["preview_mocks"] = _pm.derive_preview_mocks(followed)
                return {"ok": True, "model": followed, "changed": changed, "loaded_revision": loaded}, 200, {
                    "Content-Type": "application/json"}
            except Exception as e:
                logger.error("Spore Studio follow rename error: %s", e, exc_info=True)
                return {"error": str(e)}, 500, {"Content-Type": "application/json"}

        @self.app.route("/api/spore-studio/save", methods=["POST"])
        def save_spore_studio_template():
            """Persist an editor model and regenerate HTML + JSON config.

            ``loaded_revision`` is the version the editor started from. When the template on disk is
            another one the answer is 409 with ``conflict``, unless ``overwrite`` is set.
            """
            try:
                from .spore_studio import save_pipeline as _sp
                from .spore_studio import template_versions as _tv

                payload = _json_object()
                model = payload.get("model")
                if not isinstance(model, dict):
                    return (
                        {"error": "Request body must include a 'model' object."},
                        400,
                        {"Content-Type": "application/json"},
                    )
                try:
                    # Codegen, file writes and route refresh: off the hub (WE-16).
                    overwrite = payload.get("overwrite") is True

                    def save() -> Tuple[Dict[str, Any], str]:
                        done = _sp.save_template(model, payload.get("loaded_revision"), overwrite=overwrite)
                        if payload.get("draft_owner"):
                            from .spore_studio import unsaved_work as _uw

                            _uw.drop(_uw.TEMPLATE, str(done.get("template_name") or ""), owner=str(payload["draft_owner"]))
                        return done, _tv.revision(str(done.get("template_name") or ""))

                    saved, loaded = self._run_off_hub(self._spore_write, save)
                except _tv.ChangedElsewhere as ex:
                    return (
                        {"error": str(ex), "conflict": ex.kind, "new_name": ex.new_name},
                        409,
                        {"Content-Type": "application/json"},
                    )
                except _sp.SporeStudioError as ex:
                    cause = ex.__cause__
                    return (
                        {"error": str(ex), "details": f"{type(cause).__name__}: {cause}" if cause else ""},
                        400,
                        {"Content-Type": "application/json"},
                    )
                reload_editor = bool(saved.pop(_sp.RELOAD_EDITOR, False))
                return (
                    {"ok": True, "model": saved, "reload": reload_editor, "loaded_revision": loaded},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio save error: %s", e, exc_info=True)
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/preview/register", methods=["POST"])
        def register_spore_studio_preview():
            """
            Register a preview session for the Spore Studio iframe.

            Ensures ``_preview_sessions[token]`` exists so the template GET handler
            sets ``mycelian_preview_token`` and links the websocket sid for mock
            emits. Preserves unsaved draft HTML from
            ``/api/spore-studio/preview/draft`` when the template name matches
            (:meth:`_register_spore_preview_session_keep_draft`).
            """
            try:
                payload = _json_object()
                token = payload.get("token")
                template = payload.get("template")
                if not token or not template:
                    return (
                        {"error": "token and template are required"},
                        400,
                        {"Content-Type": "application/json"},
                    )
                self._register_spore_preview_session_keep_draft(
                    str(token), str(template)
                )
                self.register_assets_watch_template(str(template))
                return (
                    {"ok": True},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    "Spore Studio preview register error: %s",
                    e,
                    exc_info=True,
                )
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/preview/draft", methods=["POST"])
        def spore_studio_preview_draft():
            """Compile unsaved editor model into the preview session (HTML + JSON)."""
            try:
                from .spore_studio import save_pipeline as _sp

                payload = _json_object()
                token = payload.get("token")
                model = payload.get("model")
                if not token or not isinstance(model, dict):
                    return (
                        {"error": "token and model are required"},
                        400,
                        {"Content-Type": "application/json"},
                    )
                try:
                    draft_html, draft_config = self._run_off_hub(self._spore_compile_draft, model)
                except _sp.SporeStudioError as ex:
                    return (
                        {"error": str(ex)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                template_name = str(model.get("template_name") or "").strip()
                with self._preview_sessions_lock:
                    sess = self._preview_sessions.get(str(token))
                    if (
                        not isinstance(sess, dict)
                        or sess.get("template") != template_name
                    ):
                        return (
                            {
                                "error": (
                                    "Preview session not registered for this "
                                    "template; open preview first."
                                )
                            },
                            400,
                            {"Content-Type": "application/json"},
                        )
                    sess["draft_html"] = draft_html
                    sess["draft_config"] = copy.deepcopy(draft_config)
                    sess["ts"] = time.time()
                    self._bump_preview_sessions_rev()
                return (
                    {"ok": True},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio preview draft error: %s", e, exc_info=True)
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/preview/release", methods=["POST"])
        def release_spore_studio_preview():
            """Drop the preview session created by ``/preview/register``.

            Also sent with ``navigator.sendBeacon`` (text/plain body) when the
            editor page goes away, hence ``force=True``.
            """
            try:
                token = _json_object(force=True).get("token")
                if not token:
                    return (
                        {"ok": True},
                        200,
                        {"Content-Type": "application/json"},
                    )
                tok = str(token)
                with self._preview_sessions_lock:
                    self._preview_sessions.pop(tok, None)
                    for sid in self._preview_iframe_sids.pop(tok, None) or ():
                        if self._preview_iframe_tokens.get(sid) == tok:
                            self._preview_iframe_tokens.pop(sid, None)
                    self._bump_preview_sessions_rev()
                self._sweep_preview_sessions()
                resp = make_response(
                    json.dumps({"ok": True}), 200, {"Content-Type": "application/json"}
                )
                if request.cookies.get("mycelian_preview_token") == tok:
                    # Drafts are merged into config requests that carry this cookie.
                    resp.delete_cookie("mycelian_preview_token", path="/")
                return resp
            except Exception as e:
                logger.error(
                    "Spore Studio preview release error: %s",
                    e,
                    exc_info=True,
                )
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route(
            "/api/template-preview-settings/resolution", methods=["GET", "POST"]
        )
        def template_preview_resolution_api():
            """Get/set per-template preview W×H; GET also tries OBS browser-source match."""
            try:
                from .template_preview_settings import (
                    clear_template_preview_resolution,
                    get_template_preview_resolution,
                    set_template_preview_resolution,
                )

                if request.method == "GET":
                    key = (request.args.get("key") or "").strip()
                    route = (request.args.get("route") or key).strip()
                    design_w = request.args.get("design_width")
                    design_h = request.args.get("design_height")
                    if not key:
                        return (
                            {"error": "key is required"},
                            400,
                            {"Content-Type": "application/json"},
                        )
                    width = height = None
                    source = "estimate"
                    obs_name = ""
                    try:
                        from .obs_service import obs_service

                        port = int(getattr(self, "port", 5000) or 5000)
                        # Waits on the OBS worker (up to 8 s): off the hub.
                        matched = self._run_off_hub(
                            obs_service.lookup_browser_source_size, route or key, port
                        )
                        if isinstance(matched, dict):
                            width = int(matched["width"])
                            height = int(matched["height"])
                            source = "obs"
                            obs_name = str(matched.get("source_name") or "")
                    except Exception as e:
                        logger.debug(
                            "Preview resolution OBS lookup skipped: %s", e
                        )
                    if width is None:
                        stored = get_template_preview_resolution(key)
                        if stored is not None:
                            width, height = stored
                            source = "stored"
                    if width is None:
                        try:
                            width = (
                                int(float(design_w))
                                if design_w not in (None, "")
                                else 800
                            )
                            height = (
                                int(float(design_h))
                                if design_h not in (None, "")
                                else 200
                            )
                        except (TypeError, ValueError, OverflowError):
                            width, height = 800, 200
                        source = "estimate"
                    return (
                        {
                            "ok": True,
                            "key": key,
                            "width": int(width),
                            "height": int(height),
                            "source": source,
                            "obs_source_name": obs_name,
                        },
                        200,
                        {"Content-Type": "application/json"},
                    )

                payload = _json_object()
                key = str(payload.get("key") or "").strip()
                if not key:
                    return (
                        {"error": "key is required"},
                        400,
                        {"Content-Type": "application/json"},
                    )
                if payload.get("clear"):
                    clear_template_preview_resolution(key)
                    return (
                        {"ok": True, "cleared": True},
                        200,
                        {"Content-Type": "application/json"},
                    )
                ok = set_template_preview_resolution(
                    key, payload.get("width"), payload.get("height")
                )
                if not ok:
                    return (
                        {"error": "Invalid width/height"},
                        400,
                        {"Content-Type": "application/json"},
                    )
                stored = get_template_preview_resolution(key)
                return (
                    {
                        "ok": True,
                        "key": key,
                        "width": stored[0] if stored else None,
                        "height": stored[1] if stored else None,
                        "source": "stored",
                    },
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    "template preview resolution API error: %s", e, exc_info=True
                )
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/point-rewards")
        def serve_spore_studio_point_rewards():
            """The channel's point rewards for the Hype Cup's Channel point actions: [{id, title, cost}]."""
            if not _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
                return ({"error": "forbidden"}, 403, {"Content-Type": "application/json"})
            return self._run_off_hub(spore_studio_point_rewards), 200, {"Content-Type": "application/json"}

        @self.app.route("/api/spore-studio/notify", methods=["POST"])
        def proxy_spore_studio_notify():
            """
            Route Spore Studio iframe notifications through
            ``notification_engine.notify`` so they appear in the parent
            NiceGUI window's notification engine instead of being shown
            as bottom-center DOM toasts inside the iframe.

            The editor still keeps its own toast as a fallback for the
            case where this endpoint is unreachable (network blip during
            save, etc.).
            """
            # The overlay server accepts LAN peers; only this computer may raise app notifications.
            if not _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
                return ({"error": "forbidden"}, 403, {"Content-Type": "application/json"})
            try:
                from . import notification_engine as _ne

                payload = _json_object()
                message = payload.get("message")
                title = payload.get("title")
                if not (isinstance(message, str) and message.strip()) and not (isinstance(title, str) and title.strip()):
                    return (
                        {"error": "message is required"},
                        400,
                        {"Content-Type": "application/json"},
                    )

                def _text(key: str, limit: int) -> str:
                    value = payload.get(key)
                    return str(value)[:limit] if isinstance(value, str) else ""

                template = _text("template", 120)
                actions = _ne.nav_spore_template(template) if template else None
                _ne.notify(
                    _text("message", 600),
                    type=_text("type", 20) or "info",
                    source=_text("source", 40) or "spore_studio",
                    title=_text("title", 200) or None,
                    hint=_text("hint", 400) or None,
                    details=_text("details", 4000) or None,
                    dedupe_key=("spore:" + _text("dedupe", 120)) if payload.get("dedupe") else None,
                    actions=actions,
                )
                return (
                    {"ok": True},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    "Spore Studio notify proxy error: %s",
                    e,
                    exc_info=True,
                )
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/template-log", methods=["POST"])
        def receive_template_log():
            """Accept client-side template log events over HTTP."""
            client_key = (request.remote_addr or "unknown").strip()
            payload = request.get_json(silent=True)
            ok, err = process_template_log(
                payload,
                client_key,
                self._template_log_rate_limiter,
            )
            if err == "rate_limited":
                return ("", 429)
            if not ok:
                return (
                    {"error": err or "invalid payload"},
                    400,
                    {"Content-Type": "application/json"},
                )
            return ("", 204)

        @self.app.route("/api/spore-studio/preview/emit", methods=["POST"])
        def emit_spore_studio_preview_mock():
            """
            Emit a mock socket event into the Spore Studio preview iframe
            (``token``). Registry events use curated mock payloads; when the
            JSON body includes ``data`` or ``payload``, that object is emitted
            as-is (for Stream Deck actions and custom events).
            """
            try:
                payload = _json_object()
                token = payload.get("token")
                event_name = payload.get("event")
                if not token or not event_name:
                    return (
                        {"error": "token and event are required"},
                        400,
                        {"Content-Type": "application/json"},
                    )
                custom = payload.get("data")
                if custom is None:
                    custom = payload.get("payload")
                alert_type = payload.get("alert_type")
                ok, err, emitted = self.emit_preview_mock(
                    str(token),
                    str(event_name),
                    custom,
                    alert_type=alert_type,
                    alert=payload.get("alert"),
                )
                if not ok:
                    code = 404 if err and "No preview iframe" in err else 400
                    return (
                        {"error": err or "emit failed"},
                        code,
                        {"Content-Type": "application/json"},
                    )
                return (
                    {"ok": True, "event": emitted or str(event_name)},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    "Spore Studio preview emit error: %s",
                    e,
                    exc_info=True,
                )
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/test-alert", methods=["POST"])
        def spore_studio_test_alert():
            """The alert the rule window's test makes from the user's own details; nothing is sent."""
            from .spore_studio import preview_mocks as _pm

            body = _json_object()
            system = "instant" if body.get("event") == "instant_alert" else "queue"
            return {"payload": _pm.build_custom_alert_payload(system, body.get("alert"))}

        @self.app.route("/api/spore-studio/preview/mocks", methods=["POST"])
        def spore_studio_preview_mocks():
            """Derive preview toolbar actions from an in-memory editor model."""
            try:
                from .spore_studio import preview_mocks as _pm

                payload = _json_object()
                model = payload.get("model")
                if not isinstance(model, dict):
                    return (
                        {"error": "model object is required"},
                        400,
                        {"Content-Type": "application/json"},
                    )
                mocks = _pm.derive_preview_mocks(model)
                return (
                    {"preview_mocks": mocks},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    "Spore Studio preview mocks error: %s",
                    e,
                    exc_info=True,
                )
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/create", methods=["POST"])
        def create_spore_studio_template():
            """Create a fresh template (boilerplate or copy-from)."""
            try:
                from .spore_studio import save_pipeline as _sp

                payload = _json_object()
                try:
                    model = self._run_off_hub(
                        self._spore_write,
                        functools.partial(
                            _sp.create_template,
                            name=str(payload.get("name") or ""),
                            alert_system=str(payload.get("alert_system") or "queue"),
                            copy_from=payload.get("copy_from") or None,
                            design_width=_int_or(payload.get("design_width"), 800),
                            design_height=_int_or(payload.get("design_height"), 200),
                        ),
                    )
                except _sp.SporeStudioError as ex:
                    return (
                        {"error": str(ex)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                return (
                    {"ok": True, "model": model},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio create error: %s", e, exc_info=True)
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/delete", methods=["POST"])
        def delete_spore_studio_template():
            """Move a Spore Studio template (HTML, config, sidecar, assets) to the bin."""
            try:
                from .spore_studio import save_pipeline as _sp
                from .spore_studio import template_bin as _tb

                payload = _json_object()
                try:
                    item = self._run_off_hub(
                        self._spore_write, _tb.delete_template, str(payload.get("name") or "")
                    )
                except _sp.SporeStudioError as ex:
                    return (
                        {"error": str(ex)},
                        400,
                        {"Content-Type": "application/json"},
                    )
                return (
                    {"ok": True, "bin": item},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio delete error: %s", e, exc_info=True)
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/spore-studio/export", methods=["POST"])
        def export_spore_studio_template():
            """Save the template's ``.mycelian`` bundle in Downloads (``template_exporter``).

            The app shows the result with "Show in folder". This computer only: the bundle
            carries the template's Source Settings values.
            """
            if not _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
                return ({"error": "forbidden"}, 403, {"Content-Type": "application/json"})
            try:
                from . import template_exporter as _te
                from .template_extras import sharing_note

                payload = _json_object()
                # Under the write lock, so a save that is still running finishes first.
                result = self._run_off_hub(
                    self._spore_write,
                    functools.partial(
                        _te.export_and_notify,
                        str(payload.get("name") or "").strip(),
                        source="spore_studio",
                    ),
                )
                if not result.ok:
                    return ({"error": result.error}, 400, {"Content-Type": "application/json"})
                return (
                    {"ok": True, "path": str(result.path), "file": result.path.name,
                     "folder": str(result.path.parent), "note": self._run_off_hub(sharing_note, str(result.path))},
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error("Spore Studio export error: %s", e, exc_info=True)
                return (
                    {"error": str(e)},
                    500,
                    {"Content-Type": "application/json"},
                )

    def _register_spore_studio_safety_routes(self) -> None:
        """Unsaved work, earlier versions, the bin, rename, "what uses this", and the canvas background."""
        from .spore_studio import canvas_background, safety_routes

        safety_routes.register(self)
        canvas_background.register(self)

    def _register_streamdeck_routes(self) -> None:
        """The Stream Deck plugin's HTTP API and connector webhooks."""

        # Add Stream Deck API endpoints
        @self.app.route("/api/streamdeck/toggle_alerts", methods=["POST"])
        def streamdeck_toggle_alerts():
            """Stream Deck endpoint to toggle alert pause/resume status"""
            try:
                logger.debug("Stream Deck: Toggle alerts requested")

                # Toggle the pause status
                old_status = ALERTS_PAUSED
                set_alerts_paused(not ALERTS_PAUSED)

                logger.info(
                    f"Stream Deck: Alerts paused status changed from {old_status} to {ALERTS_PAUSED}"
                )

                # Emit appropriate events to all connected templates
                if ALERTS_PAUSED:
                    self.socketio.emit("alerts_paused", {"paused": True})
                else:
                    self.socketio.emit("alerts_resumed", {"paused": False})

                # Also emit the general status update
                self.socketio.emit("pause_status_update", {"paused": ALERTS_PAUSED})

                return (
                    {
                        "success": True,
                        "paused": ALERTS_PAUSED,
                        "message": f"Alerts {'paused' if ALERTS_PAUSED else 'resumed'}",
                    },
                    200,
                    {"Content-Type": "application/json"},
                )

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error toggling alerts: {str(e)}", exc_info=True
                )
                return (
                    {
                        "success": False,
                        "error": str(e),
                        "message": "Failed to toggle alerts",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

        # Add deep-linking endpoint for Stream Deck communication
        @self.app.route("/api/streamdeck/deeplink/<action>", methods=["GET", "POST"])
        def streamdeck_deeplink(action):
            """Deep-linking endpoint for Stream Deck plugin communication"""
            try:
                global ALERTS_PAUSED
                global web_engine_running

                logger.info(f"Stream Deck: Deep link action requested - {action}")

                if action == "toggle_alerts":
                    # Toggle the pause status
                    old_status = ALERTS_PAUSED
                    set_alerts_paused(not ALERTS_PAUSED)

                    logger.info(
                        f"Stream Deck: Alerts paused status changed from {old_status} to {ALERTS_PAUSED}"
                    )

                    # Emit appropriate events to all connected templates
                    if ALERTS_PAUSED:
                        self.socketio.emit("alerts_paused", {"paused": True})
                    else:
                        self.socketio.emit("alerts_resumed", {"paused": False})

                    # Also emit the general status update
                    self.socketio.emit("pause_status_update", {"paused": ALERTS_PAUSED})

                    return (
                        {
                            "success": True,
                            "action": "toggle_alerts",
                            "paused": ALERTS_PAUSED,
                            "message": f"Alerts {'paused' if ALERTS_PAUSED else 'resumed'}",
                        },
                        200,
                        {"Content-Type": "application/json"},
                    )

                elif action == "template_action":
                    # Handle template action execution
                    try:
                        data = _json_object() if request.is_json else request.args.to_dict()

                        template_name = data.get("templateName", "")
                        action_name = data.get("actionName", "")
                        raw_event_name = data.get("eventName")
                        use_client_event = (
                            raw_event_name is not None
                            and str(raw_event_name).strip() != ""
                        )
                        event_name = (
                            str(raw_event_name).strip()
                            if use_client_event
                            else action_name
                        )
                        action_data = data.get("actionData", {})

                        if not template_name or not action_name:
                            return (
                                {
                                    "success": False,
                                    "error": "Missing required fields",
                                    "message": "templateName and actionName are required",
                                },
                                400,
                                {"Content-Type": "application/json"},
                            )
                        if not self._template_exists(template_name):
                            return _no_such_overlay(template_name)
                        if not use_client_event and self._streamdeck_key_removed(template_name, action_name):
                            return _no_such_streamdeck_key(template_name, action_name)

                        compat_key, resolved_event = (
                            self._streamdeck_http_dispatch_emits(
                                template_name,
                                action_name,
                                event_name,
                                action_data,
                                use_client_event_name=use_client_event,
                            )
                        )

                        logger.debug(
                            "Stream Deck: Template action requested - %s.%s "
                            "(resolved key: %s, event: %s)",
                            template_name,
                            action_name,
                            compat_key,
                            resolved_event,
                        )

                        return (
                            {
                                "success": True,
                                "templateName": template_name,
                                "actionName": compat_key,
                                "eventName": resolved_event,
                                "message": f"Executed {template_name}.{compat_key} (event: {resolved_event})",
                            },
                            200,
                            {"Content-Type": "application/json"},
                        )

                    except Exception as e:
                        logger.error(
                            f"Stream Deck: Error executing template action: {str(e)}",
                            exc_info=True,
                        )
                        return (
                            {
                                "success": False,
                                "error": str(e),
                                "message": "Failed to execute template action",
                            },
                            500,
                            {"Content-Type": "application/json"},
                        )

                elif action == "get_template_actions":
                    # Return available template actions
                    try:
                        logger.debug("Stream Deck: Get template actions requested")

                        actions_list = []
                        template_configs = (
                            self.template_config_parser.get_config_files()
                        )

                        for template_name in template_configs:
                            try:
                                # Load template configuration with Stream Deck options and dynamic controls
                                config = self.template_config_parser.load_config(
                                    template_name,
                                    include_dynamic_controls=True,
                                    include_streamdeck_options=True,
                                )

                                if (
                                    isinstance(config, dict)
                                    and "streamdeck_options" in config
                                ):
                                    streamdeck_options = config["streamdeck_options"]

                                    if "actions" in streamdeck_options:
                                        template_actions = streamdeck_options["actions"]

                                        for (
                                            action_key,
                                            action_config,
                                        ) in template_actions.items():
                                            if isinstance(action_config, dict):
                                                action_info = {
                                                    "template_name": template_name,
                                                    "action_key": action_key,
                                                    "action_name": action_config.get(
                                                        "name", action_key
                                                    ),
                                                    "description": action_config.get(
                                                        "description", ""
                                                    ),
                                                    "event": action_config.get(
                                                        "event",
                                                        f"{template_name}_{action_key}",
                                                    ),
                                                    "default_data": action_config.get(
                                                        "default_data", {}
                                                    ),
                                                    "template_description": streamdeck_options.get(
                                                        "description", ""
                                                    ),
                                                    "category": "streamdeck_action",
                                                }

                                                actions_list.append(action_info)

                                # Also check for dynamic controls that can be used as actions
                                if (
                                    isinstance(config, dict)
                                    and "dynamic_controls" in config
                                ):
                                    dynamic_controls = config["dynamic_controls"]

                                    if "elements" in dynamic_controls:
                                        for element in dynamic_controls["elements"]:
                                            if (
                                                isinstance(element, dict)
                                                and "action" in element
                                            ):
                                                element_type = element.get("type", "")
                                                action_name = element.get("action", "")

                                                # Create action info for dynamic controls
                                                action_info = {
                                                    "template_name": template_name,
                                                    "action_key": f"{template_name}_{action_name}",
                                                    "action_name": element.get(
                                                        "label", action_name
                                                    ),
                                                    "description": element.get(
                                                        "description", ""
                                                    ),
                                                    "event": f"{template_name}_{action_name}",
                                                    "default_data": {},
                                                    "element_type": element_type,
                                                    "category": "dynamic_control",
                                                }

                                                # Add type-specific data based on element configuration
                                                if element_type == "counter_control":
                                                    action_info["default_data"] = (
                                                        _dynamic_counter_control_default_data(
                                                            element
                                                        )
                                                    )
                                                elif element_type in [
                                                    "number_input",
                                                    "text_input",
                                                ]:
                                                    if "value" in element:
                                                        if (
                                                            element_type
                                                            == "number_input"
                                                        ):
                                                            action_info[
                                                                "default_data"
                                                            ] = {
                                                                "value": element.get(
                                                                    "value", 0
                                                                )
                                                            }
                                                        else:
                                                            action_info[
                                                                "default_data"
                                                            ] = {
                                                                "text": element.get(
                                                                    "value", ""
                                                                )
                                                            }
                                                elif element_type == "button":
                                                    action_info["default_data"] = {}

                                                _finish_dynamic_control_action(action_info, element, actions_list)
                                                actions_list.append(action_info)

                            except Exception as e:
                                logger.warning(
                                    f"Error processing template {template_name}: {str(e)}"
                                )
                                continue

                        logger.debug(
                            "Stream Deck: Found %s template actions across %s templates", len(actions_list), len(template_configs)
                        )

                        return (
                            {
                                "success": True,
                                "actions": actions_list,
                                "count": len(actions_list),
                                "templates_count": len(template_configs),
                                "message": f"Found {len(actions_list)} actions from {len(template_configs)} templates",
                            },
                            200,
                            {"Content-Type": "application/json"},
                        )

                    except Exception as e:
                        logger.error(
                            f"Stream Deck: Error getting template actions: {str(e)}",
                            exc_info=True,
                        )
                        return (
                            {
                                "success": False,
                                "error": str(e),
                                "actions": [],
                                "count": 0,
                                "message": "Failed to load template actions",
                            },
                            500,
                            {"Content-Type": "application/json"},
                        )

                elif action == "check_connection":
                    # Check connection status
                    try:
                        logger.debug("Stream Deck: Connection check requested")

                        return (
                            {
                                "success": True,
                                "connected": True,
                                "server_running": web_engine_running,
                                "alerts_paused": ALERTS_PAUSED,
                                "timestamp": datetime.now().isoformat(),
                                "message": "Mycelian server is running and responsive",
                            },
                            200,
                            {"Content-Type": "application/json"},
                        )

                    except Exception as e:
                        logger.error(
                            f"Stream Deck: Error in connection check: {str(e)}",
                            exc_info=True,
                        )
                        return (
                            {
                                "success": False,
                                "connected": False,
                                "error": str(e),
                                "message": "Server error occurred",
                            },
                            500,
                            {"Content-Type": "application/json"},
                        )

                else:
                    return (
                        {
                            "success": False,
                            "error": "Unknown action",
                            "message": f"Unsupported deep link action: {action}",
                        },
                        400,
                        {"Content-Type": "application/json"},
                    )

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error in deep link handler: {str(e)}", exc_info=True
                )
                return (
                    {
                        "success": False,
                        "error": str(e),
                        "message": "Failed to handle deep link request",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/streamdeck/get_pause_status", methods=["GET"])
        def streamdeck_get_pause_status():
            """Stream Deck endpoint to get current alert pause status"""
            try:
                logger.debug("Stream Deck: Get pause status requested")

                global ALERTS_PAUSED

                return (
                    {
                        "success": True,
                        "paused": ALERTS_PAUSED,
                        "message": f"Alerts are currently {'paused' if ALERTS_PAUSED else 'active'}",
                    },
                    200,
                    {"Content-Type": "application/json"},
                )

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error getting pause status: {str(e)}", exc_info=True
                )
                return (
                    {
                        "success": False,
                        "error": str(e),
                        "message": "Failed to get pause status",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/streamdeck/template_action", methods=["POST"])
        def streamdeck_template_action():
            """Stream Deck endpoint to execute template actions"""
            try:
                data = _json_object()
                if not data:
                    return (
                        {
                            "success": False,
                            "error": "No JSON data provided",
                            "message": "Request must contain JSON data",
                        },
                        400,
                        {"Content-Type": "application/json"},
                    )

                template_name = data.get("templateName", "")
                action_name = data.get("actionName", "")
                raw_event_name = data.get("eventName")
                use_client_event = (
                    raw_event_name is not None and str(raw_event_name).strip() != ""
                )
                event_name = (
                    str(raw_event_name).strip() if use_client_event else action_name
                )
                action_data = data.get("actionData", {})

                if not template_name or not action_name:
                    return (
                        {
                            "success": False,
                            "error": "Missing required fields",
                            "message": "templateName and actionName are required",
                        },
                        400,
                        {"Content-Type": "application/json"},
                    )
                if not self._template_exists(template_name):
                    return _no_such_overlay(template_name)
                if not use_client_event and self._streamdeck_key_removed(template_name, action_name):
                    return _no_such_streamdeck_key(template_name, action_name)

                compat_key, resolved_event = self._streamdeck_http_dispatch_emits(
                    template_name,
                    action_name,
                    event_name,
                    action_data,
                    use_client_event_name=use_client_event,
                )

                logger.debug(
                    "Stream Deck: Template action requested - %s.%s "
                    "(resolved key: %s, event: %s)",
                    template_name,
                    action_name,
                    compat_key,
                    resolved_event,
                )

                logger.debug(
                    "Stream Deck: Emitted template action events for %s.%s",
                    template_name,
                    compat_key,
                )

                return (
                    {
                        "success": True,
                        "templateName": template_name,
                        "actionName": compat_key,
                        "eventName": resolved_event,
                        "message": f"Executed {template_name}.{compat_key} (event: {resolved_event})",
                    },
                    200,
                    {"Content-Type": "application/json"},
                )

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error executing template action: {str(e)}",
                    exc_info=True,
                )
                return (
                    {
                        "success": False,
                        "error": str(e),
                        "message": "Failed to execute template action",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/streamdeck/get_template_actions", methods=["GET"])
        def streamdeck_get_template_actions():
            """Stream Deck endpoint to get available template actions from template configurations"""
            try:
                logger.debug("Stream Deck: Get template actions requested")

                actions_list = []
                template_configs = self.template_config_parser.get_config_files()

                for template_name in template_configs:
                    try:
                        # Load template configuration with Stream Deck options and dynamic controls
                        config = self.template_config_parser.load_config(
                            template_name,
                            include_dynamic_controls=True,
                            include_streamdeck_options=True,
                        )

                        if isinstance(config, dict) and "streamdeck_options" in config:
                            streamdeck_options = config["streamdeck_options"]

                            if "actions" in streamdeck_options:
                                template_actions = streamdeck_options["actions"]

                                for (
                                    action_key,
                                    action_config,
                                ) in template_actions.items():
                                    if isinstance(action_config, dict):
                                        action_info = {
                                            "template_name": template_name,
                                            "action_key": action_key,
                                            "action_name": action_config.get(
                                                "name", action_key
                                            ),
                                            "description": action_config.get(
                                                "description", ""
                                            ),
                                            "event": action_config.get(
                                                "event", f"{template_name}_{action_key}"
                                            ),
                                            "default_data": action_config.get(
                                                "default_data", {}
                                            ),
                                            "template_description": streamdeck_options.get(
                                                "description", ""
                                            ),
                                            "category": "streamdeck_action",
                                        }

                                        actions_list.append(action_info)

                        # Also check for dynamic controls that can be used as actions
                        if isinstance(config, dict) and "dynamic_controls" in config:
                            dynamic_controls = config["dynamic_controls"]

                            if "elements" in dynamic_controls:
                                for element in dynamic_controls["elements"]:
                                    if (
                                        isinstance(element, dict)
                                        and "action" in element
                                    ):
                                        element_type = element.get("type", "")
                                        action_name = element.get("action", "")

                                        # Create action info for dynamic controls
                                        action_info = {
                                            "template_name": template_name,
                                            "action_key": f"{template_name}_{action_name}",
                                            "action_name": element.get(
                                                "label", action_name
                                            ),
                                            "description": element.get(
                                                "description", ""
                                            ),
                                            "event": f"{template_name}_{action_name}",
                                            "default_data": {},
                                            "element_type": element_type,
                                            "category": "dynamic_control",
                                        }

                                        # Add type-specific data based on element configuration
                                        if element_type == "counter_control":
                                            action_info["default_data"] = (
                                                _dynamic_counter_control_default_data(
                                                    element
                                                )
                                            )
                                        elif element_type in [
                                            "number_input",
                                            "text_input",
                                        ]:
                                            if "value" in element:
                                                if element_type == "number_input":
                                                    action_info["default_data"] = {
                                                        "value": element.get("value", 0)
                                                    }
                                                else:
                                                    action_info["default_data"] = {
                                                        "text": element.get("value", "")
                                                    }
                                        elif element_type == "button":
                                            action_info["default_data"] = {}

                                        _finish_dynamic_control_action(action_info, element, actions_list)
                                        actions_list.append(action_info)

                    except Exception as e:
                        logger.warning(
                            f"Error processing template {template_name}: {str(e)}"
                        )
                        continue

                logger.debug(
                    "Stream Deck: Found %s template actions across %s templates", len(actions_list), len(template_configs)
                )

                return (
                    {
                        "success": True,
                        "actions": actions_list,
                        "count": len(actions_list),
                        "templates_count": len(template_configs),
                        "message": f"Found {len(actions_list)} actions from {len(template_configs)} templates",
                    },
                    200,
                    {"Content-Type": "application/json"},
                )

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error getting template actions: {str(e)}",
                    exc_info=True,
                )
                return (
                    {
                        "success": False,
                        "error": str(e),
                        "actions": [],
                        "count": 0,
                        "message": "Failed to load template actions",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/streamdeck/get_connectors", methods=["GET"])
        def streamdeck_get_connectors():
            """List connectors with the Stream Deck trigger for the plugin dropdown.

            Only the ones that are on, unless ``?include_off=1`` (the settings page uses
            that so a key keeps showing its connector while it is switched off).
            """
            try:
                from .connector_core import TriggerType
                from .connector_manager import get_manager

                include_off = str(request.args.get("include_off") or "").lower() in ("1", "true", "yes")
                manager = get_manager()
                connectors = manager.get_connectors_by_trigger_type(
                    TriggerType.STREAMDECK
                )
                payload = []
                for c in connectors:
                    if not c.enabled and not include_off:
                        continue
                    row = {
                        "connector_id": c.connector_id,
                        "name": c.name,
                        "description": c.description or "",
                    }
                    if include_off:
                        row["enabled"] = bool(c.enabled)
                    payload.append(row)
                payload.sort(key=lambda item: item["name"].lower())
                return (
                    {
                        "success": True,
                        "connectors": payload,
                        "count": len(payload),
                    },
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    f"Stream Deck: Error loading connectors: {e}", exc_info=True
                )
                return (
                    {
                        "success": False,
                        "connectors": [],
                        "count": 0,
                        "error": str(e),
                        "message": "Failed to load connectors",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

        @self.app.route("/api/streamdeck/get_game_goals", methods=["GET"])
        def streamdeck_get_game_goals():
            """Games with manual goals, and those goals, for the Game Goal action's dropdowns.

            ``?goalId=`` returns just that goal (the key polls it to keep its title current).
            """
            try:
                from .game_tracker.goals import MANUAL, goal_public
                from .game_tracker.models import platform_name
                from .game_tracker.service import get_service

                svc = get_service()
                wanted = (request.args.get("goalId") or "").strip()
                games = []
                for key, goals in svc.goals_by_game().items():
                    platform, _, game_id = key.partition(":")
                    game = svc.store.get_game(platform, game_id)
                    rows = [goal_public(g, game) for g in goals if g.kind == MANUAL and (not wanted or g.id == wanted)]
                    if game is None or not rows:
                        continue
                    games.append({
                        "key": key,
                        "title": game.display_title,
                        "platform_label": platform_name(platform, game.platform_label),
                        "goals": [{k: r[k] for k in ("id", "name", "current", "target", "progress", "completed")} for r in rows],
                    })
                games.sort(key=lambda g: g["title"].lower())
                if wanted and not games:
                    return {"success": False, "games": [], "message": "Goal not found"}, 404
                return {"success": True, "games": games}, 200
            except Exception as e:
                logger.error("Stream Deck: Error loading game goals: %s", e, exc_info=True)
                return {"success": False, "games": [], "message": "Failed to load game goals"}, 500

        @self.app.route("/api/streamdeck/adjust_goal", methods=["POST"])
        def streamdeck_adjust_goal():
            """Count a manual Games Tracker goal up or down: ``{goalId, operation: add|subtract, amount}``."""
            try:
                from .game_tracker.goals import goal_public
                from .game_tracker.service import get_service

                data = _json_object()
                goal_id = str(data.get("goalId") or data.get("goal_id") or "").strip()
                operation = str(data.get("operation") or "add").strip().lower()
                if not goal_id:
                    return {"success": False, "message": "goalId is required"}, 400
                if operation not in ("add", "subtract"):
                    return {"success": False, "message": "operation must be add or subtract"}, 400
                try:
                    amount = max(1, int(float(data.get("amount") or 1)))
                except (TypeError, ValueError, OverflowError):
                    return {"success": False, "message": "amount must be a number"}, 400
                svc = get_service()
                goal, error = svc.adjust_goal_by_id(goal_id, operation, amount)
                if goal is None:
                    status = 404 if "no longer exists" in error else 400
                    return {"success": False, "message": error or "Couldn't change the goal"}, status
                game = svc.store.get_game(goal.platform, goal.game_id)
                row = goal_public(goal, game)
                return {
                    "success": True,
                    "game_title": game.display_title if game else "",
                    "goal": {k: row[k] for k in ("id", "name", "current", "target", "progress", "completed")},
                }, 200
            except Exception as e:
                logger.error("Stream Deck: Error adjusting goal: %s", e, exc_info=True)
                return {"success": False, "message": "Failed to change the goal"}, 500

        @self.app.route("/api/streamdeck/trigger_connector", methods=["POST"])
        def streamdeck_trigger_connector():
            """Queue a Stream Deck connector trigger (returns after enqueue)."""
            try:
                from .connector_core import TriggerType
                from .connector_manager import get_manager

                data = _json_object()
                connector_id = data.get("connectorId") or data.get("connector_id")
                if not connector_id:
                    return (
                        {
                            "success": False,
                            "message": "connectorId is required",
                            "reason": "missing_id",
                        },
                        400,
                        {"Content-Type": "application/json"},
                    )

                manager = get_manager()
                connector = manager.get_connector(connector_id)
                if not connector:
                    return (
                        {
                            "success": False,
                            "message": "Connector not found",
                            "reason": "not_found",
                        },
                        404,
                        {"Content-Type": "application/json"},
                    )
                if not connector.enabled:
                    return (
                        {
                            "success": False,
                            "message": "Connector is disabled",
                            "reason": "disabled",
                        },
                        400,
                        {"Content-Type": "application/json"},
                    )
                if (
                    not connector.trigger
                    or connector.trigger.trigger_type != TriggerType.STREAMDECK
                ):
                    return (
                        {
                            "success": False,
                            "message": "Connector is not a Stream Deck trigger",
                            "reason": "wrong_trigger",
                        },
                        400,
                        {"Content-Type": "application/json"},
                    )

                event_data = {
                    "event_type": "streamdeck",
                    "connector_id": connector_id,
                    "source": "streamdeck",
                    "timestamp": time.time(),
                }
                if not enqueue_streamdeck_connector_event(event_data):
                    return (
                        {
                            "success": False,
                            "message": (
                                "Connector system is not ready yet. "
                                "Wait for Mycelian to finish starting, then try again."
                            ),
                            "reason": "not_ready",
                        },
                        503,
                        {"Content-Type": "application/json"},
                    )

                return (
                    {
                        "success": True,
                        "connector_id": connector_id,
                        "message": f"Queued connector '{connector.name}'",
                    },
                    200,
                    {"Content-Type": "application/json"},
                )
            except Exception as e:
                logger.error(
                    f"Stream Deck: Error triggering connector: {e}", exc_info=True
                )
                return (
                    {
                        "success": False,
                        "error": str(e),
                        "message": "Failed to trigger connector",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

        # Connector webhook triggers: POST/GET /api/connectors/webhook/<connector_id>
        from .connector_webhook import install_connector_webhook_route

        install_connector_webhook_route(self.app)

        @self.app.route("/api/streamdeck/check_connection", methods=["GET"])
        def streamdeck_check_connection():
            """Stream Deck endpoint to check server connection and status"""
            try:
                logger.debug("Stream Deck: Connection check requested")

                global ALERTS_PAUSED
                global web_engine_running

                return (
                    {
                        "success": True,
                        "connected": True,
                        "server_running": web_engine_running,
                        "alerts_paused": ALERTS_PAUSED,
                        "timestamp": datetime.now().isoformat(),
                        "message": "Mycelian server is running and responsive",
                    },
                    200,
                    {"Content-Type": "application/json"},
                )

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error in connection check: {str(e)}", exc_info=True
                )
                return (
                    {
                        "success": False,
                        "connected": False,
                        "error": str(e),
                        "message": "Server error occurred",
                    },
                    500,
                    {"Content-Type": "application/json"},
                )

    def _build_all_template_configs(self, preview_tok: Optional[str]) -> Dict[str, Any]:
        """Load every template JSON (used by cached all-template-configs route)."""
        configs: Dict[str, Any] = {}
        config_parser = self.template_config_parser
        config_files = config_parser.get_config_files()
        for config_name in config_files:
            try:
                config = config_parser.load_config(
                    config_name, include_dynamic_controls=False
                )
                self._merge_preview_session_into_config(
                    preview_tok, config_name, config
                )
                configs[config_name] = config
            except Exception as e:
                logger.warning("Error loading config for %s: %s", config_name, e)
        return configs

    # Work moved off the hub (database reads, Spore compiles, exports) runs on gevent's
    # threadpool, 10 threads by default. Many docks reconnecting at once queued there.
    _HUB_THREADPOOL_MAX = 32

    def _size_hub_threadpool(self) -> None:
        """Let the hub's threadpool grow with the machine (call on the server thread)."""
        try:
            from gevent import get_hub

            pool = get_hub().threadpool
            want = max(10, min(self._HUB_THREADPOOL_MAX, 4 * (os.cpu_count() or 2)))
            if pool.maxsize < want:
                pool.maxsize = want
        except Exception as exc:
            logger.debug("Could not size the gevent threadpool: %s", exc)

    def _yield_sleep(self, seconds: float) -> None:
        """Sleep without blocking the gevent hub when called from a greenlet."""
        try:
            self.socketio.sleep(seconds)
        except Exception:
            time.sleep(seconds)

    # NOTE: singleflight here must never use threading.Condition.wait() or a
    # blocking Lock.acquire(). All request handlers are greenlets sharing one
    # OS thread; a native wait blocks the whole gevent hub, and the builder
    # greenlet can never be rescheduled to finish -- a permanent freeze of the
    # overlay server. Poll with a hub-yielding sleep instead, and fall through
    # to a duplicate build after the deadline (duplicate work beats a stall).
    _SINGLEFLIGHT_WAIT_SEC = 5.0
    _SINGLEFLIGHT_POLL_SEC = 0.05

    def _template_configs_cache_key(self, preview_tok: Optional[str]) -> str:
        """Cache key: preview token plus the preview-session revision.

        Preview overrides are merged into the cached bodies, so a pushed
        override must not be answered from a body built before it.
        """
        if not preview_tok:
            return ""
        return f"{preview_tok}#{getattr(self, '_preview_sessions_rev', 0)}"

    def _bump_preview_sessions_rev(self) -> None:
        """Call with ``_preview_sessions_lock`` held after changing a session."""
        self._preview_sessions_rev = getattr(self, "_preview_sessions_rev", 0) + 1

    def _template_configs_fingerprint(self) -> tuple:
        """Config names plus their mtimes: what the cached bodies are built from."""
        parser = self.template_config_parser
        out = []
        for name in parser.get_config_files():
            try:
                mtime = os.stat(parser.get_config_path(name)).st_mtime
            except (OSError, ValueError):
                mtime = 0.0
            out.append((name, mtime))
        return tuple(out)

    @staticmethod
    def _template_configs_cache_slot(preview_tok: Optional[str]) -> str:
        return "_all_template_configs_preview_cache" if preview_tok else "_all_template_configs_cache"

    def _peek_all_template_configs_cache(self, preview_tok: str) -> Optional[bytes]:
        """Return the cached all-template-configs payload if fresh, else None."""
        cache_key = self._template_configs_cache_key(preview_tok)
        slot = self._template_configs_cache_slot(preview_tok)
        with self._all_template_configs_cache_lock:
            cached = getattr(self, slot, None)
        if cached is None:
            return None
        key, expires_at, payload_bytes, generation, fingerprint, verified_at = cached
        now = time.time()
        if (
            key != cache_key
            or now >= expires_at
            or generation != self._template_config_generation
        ):
            return None
        if now - verified_at < self._TEMPLATE_CONFIGS_VERIFY_SEC:
            return payload_bytes
        try:
            unchanged = self._template_configs_fingerprint() == fingerprint
        except Exception:
            unchanged = False
        if not unchanged:
            return None
        with self._all_template_configs_cache_lock:
            if getattr(self, slot, None) is cached:
                setattr(self, slot, cached[:5] + (now,))
        return payload_bytes

    def _get_all_template_configs_cached(self, preview_tok: str) -> Tuple[bytes, bool]:
        """Return UTF-8 JSON bytes and whether the response came from TTL cache."""
        payload = self._peek_all_template_configs_cache(preview_tok)
        if payload is not None:
            return payload, True

        deadline = time.monotonic() + self._SINGLEFLIGHT_WAIT_SEC
        while True:
            with self._all_template_configs_cache_lock:
                if not self._all_template_configs_building:
                    self._all_template_configs_building = True
                    break
            if time.monotonic() >= deadline:
                break
            self._yield_sleep(self._SINGLEFLIGHT_POLL_SEC)
            payload = self._peek_all_template_configs_cache(preview_tok)
            if payload is not None:
                return payload, True

        try:
            # Captured before building: an invalidate (or file change) during
            # the build must not leave the older body cached.
            cache_key = self._template_configs_cache_key(preview_tok)
            generation = self._template_config_generation
            try:
                fingerprint = self._template_configs_fingerprint()
            except Exception:
                fingerprint = None
            built_at = time.time()
            configs = self._build_all_template_configs(preview_tok or None)
            payload_bytes = json.dumps(configs, separators=(",", ":")).encode("utf-8")
            with self._all_template_configs_cache_lock:
                if generation == self._template_config_generation:
                    setattr(self, self._template_configs_cache_slot(preview_tok), (
                        cache_key,
                        built_at + self._ALL_TEMPLATE_CONFIGS_CACHE_TTL,
                        payload_bytes,
                        generation,
                        fingerprint,
                        built_at,
                    ))
            return payload_bytes, False
        finally:
            with self._all_template_configs_cache_lock:
                self._all_template_configs_building = False

    def _get_template_queue_metadata_cached(self) -> Tuple[bytes, bool]:
        """Slim queue-timing metadata for alerts overlay."""
        from .template_config_parser import build_template_queue_metadata

        def _cached_payload() -> Optional[bytes]:
            with self._template_queue_metadata_cache_lock:
                cached = self._template_queue_metadata_cache
            if cached is not None:
                expires_at, payload_bytes = cached
                if time.time() < expires_at:
                    return payload_bytes
            return None

        payload = _cached_payload()
        if payload is not None:
            return payload, True

        deadline = time.monotonic() + self._SINGLEFLIGHT_WAIT_SEC
        while True:
            with self._template_queue_metadata_cache_lock:
                if not self._template_queue_metadata_building:
                    self._template_queue_metadata_building = True
                    break
            if time.monotonic() >= deadline:
                break
            self._yield_sleep(self._SINGLEFLIGHT_POLL_SEC)
            payload = _cached_payload()
            if payload is not None:
                return payload, True

        try:
            generation = getattr(self, "_template_config_generation", 0)
            metadata = build_template_queue_metadata()
            payload_bytes = json.dumps(metadata, separators=(",", ":")).encode("utf-8")
            with self._template_queue_metadata_cache_lock:
                if generation == getattr(self, "_template_config_generation", 0):
                    self._template_queue_metadata_cache = (
                        time.time() + self._TEMPLATE_QUEUE_METADATA_CACHE_TTL,
                        payload_bytes,
                    )
            return payload_bytes, False
        finally:
            with self._template_queue_metadata_cache_lock:
                self._template_queue_metadata_building = False

    def _build_dynamic_controls_configs(
        self, preview_tok: Optional[str]
    ) -> Dict[str, Any]:
        """Load dynamic-controls configs for every template (cached route body)."""
        configs: Dict[str, Any] = {}
        config_parser = self.template_config_parser
        for config_name in config_parser.get_config_files():
            try:
                config = config_parser.load_config(
                    config_name, include_dynamic_controls=True
                )
                if isinstance(config, dict) and "dynamic_controls" in config:
                    dynamic_controls = resolve_dynamic_control_values_from_elements(
                        config
                    )
                    if isinstance(dynamic_controls, dict) and dynamic_controls.get(
                        "elements"
                    ):
                        self._merge_preview_session_into_config(
                            preview_tok, config_name, dynamic_controls
                        )
                        # Only when true, so the payload is unchanged otherwise
                        # (the OBS dock shows a "Hidden" tag).
                        if config_parser.is_config_hidden(config_name):
                            dynamic_controls["hidden"] = True
                        configs[config_name] = dynamic_controls
            except Exception as e:
                logger.warning(
                    "Error loading dynamic controls for %s: %s", config_name, e
                )
        return configs

    def _peek_dynamic_controls_cache(self, preview_tok: str) -> Optional[bytes]:
        cache_key = self._template_configs_cache_key(preview_tok)
        with self._dynamic_controls_cache_lock:
            cached = self._dynamic_controls_cache
        if cached is not None:
            key, expires_at, payload_bytes = cached
            if key == cache_key and time.time() < expires_at:
                return payload_bytes
        return None

    def _get_dynamic_controls_configs_cached(
        self, preview_tok: str
    ) -> Tuple[bytes, bool]:
        """TTL-cached /api/template-configs payload (same singleflight pattern)."""
        payload = self._peek_dynamic_controls_cache(preview_tok)
        if payload is not None:
            return payload, True

        deadline = time.monotonic() + self._SINGLEFLIGHT_WAIT_SEC
        while True:
            with self._dynamic_controls_cache_lock:
                if not self._dynamic_controls_building:
                    self._dynamic_controls_building = True
                    break
            if time.monotonic() >= deadline:
                break
            self._yield_sleep(self._SINGLEFLIGHT_POLL_SEC)
            payload = self._peek_dynamic_controls_cache(preview_tok)
            if payload is not None:
                return payload, True

        try:
            cache_key = self._template_configs_cache_key(preview_tok)
            generation = self._template_config_generation
            built_at = time.time()
            configs = self._build_dynamic_controls_configs(preview_tok or None)
            payload_bytes = json.dumps(configs, separators=(",", ":")).encode("utf-8")
            with self._dynamic_controls_cache_lock:
                if generation == self._template_config_generation:
                    self._dynamic_controls_cache = (
                        cache_key,
                        built_at + self._DYNAMIC_CONTROLS_CACHE_TTL,
                        payload_bytes,
                    )
            return payload_bytes, False
        finally:
            with self._dynamic_controls_cache_lock:
                self._dynamic_controls_building = False

    def get_source_controls_configs(self) -> Dict[str, Any]:
        """The /api/template-configs body (live control values) for the app's Source Controls tab.

        Safe from any thread: reuses the warm cache, otherwise builds directly
        without the gevent singleflight wait.
        """
        cached = self._peek_dynamic_controls_cache("")
        if cached is not None:
            return json.loads(cached)
        return self._build_dynamic_controls_configs(None)

    def invalidate_template_queue_metadata_cache(self) -> None:
        with self._template_queue_metadata_cache_lock:
            self._template_queue_metadata_cache = None

    def invalidate_all_template_configs_cache(self) -> None:
        # First: a build that is running now must see that its result is out of date.
        self._template_config_generation = getattr(self, "_template_config_generation", 0) + 1
        with self._all_template_configs_cache_lock:
            self._all_template_configs_cache = None
            self._all_template_configs_preview_cache = None
        with self._dynamic_controls_cache_lock:
            self._dynamic_controls_cache = None
        self.invalidate_template_queue_metadata_cache()
        self._persist_absence_cache = {}
        self._runtime_path_index_cache = None
        overlay_cache = getattr(self, "_overlay_html_cache", None)
        if isinstance(overlay_cache, dict):
            overlay_cache.clear()

    def register_assets_watch_template(self, template_name: str) -> None:
        """Limit Spore assets mtime polling to active preview/editor templates."""
        name = (template_name or "").strip()
        if not name:
            return
        with self._assets_watch_templates_lock:
            self._assets_watch_templates.add(name)

    def unregister_assets_watch_template(self, template_name: str) -> None:
        name = (template_name or "").strip()
        if not name:
            return
        with self._assets_watch_templates_lock:
            self._assets_watch_templates.discard(name)

    def set_editor_assets_watch(self, sid: str, template_name: Any) -> None:
        """Watch the assets of the template an open Spore Studio editor shows.

        One template per editor socket; an empty name (or a disconnect) ends the watch.
        The sweep keeps these templates watched alongside live previews.
        """
        if not sid:
            return
        name = str(template_name).strip()[:200] if template_name else ""
        lock = getattr(self, "_assets_watch_templates_lock", None)
        if lock is None:
            return
        with lock:
            editors = getattr(self, "_assets_watch_editor_sids", None)
            if editors is None:
                editors = self._assets_watch_editor_sids = {}
            previous = editors.pop(sid, None)
            if name:
                editors[sid] = name
                self._assets_watch_templates.add(name)
        if previous and previous != name:
            self._sweep_preview_sessions()

    # A preview session nobody has used (no iframe socket, no draft) for this long is
    # dropped; each one can hold a whole draft template and its config.
    _PREVIEW_SESSION_IDLE_SEC = 600.0
    # Assets are polled only for templates with a live preview (or one opened just now).
    _ASSETS_WATCH_IDLE_SEC = 60.0

    def _sweep_preview_sessions(self, now: Optional[float] = None) -> None:
        """Drop idle preview sessions and watch assets only for live previews (WE-43/44).

        Previously a template stayed in the assets watch list for the rest of the
        session once previewed (``os.walk`` of its folder every 1.5 s), and preview
        sessions without an explicit release were never removed.
        """
        now = time.time() if now is None else now
        lock = getattr(self, "_preview_sessions_lock", None)
        if lock is None:
            return
        with lock:
            sessions = self._preview_sessions
            sids = getattr(self, "_preview_iframe_sids", {})

            def _age(sess: Any) -> float:
                try:
                    return now - float((sess or {}).get("ts") or 0)
                except (TypeError, ValueError, AttributeError):
                    return now

            stale = [tok for tok, sess in sessions.items()
                     if not sids.get(tok) and _age(sess) > self._PREVIEW_SESSION_IDLE_SEC]
            for tok in stale:
                sessions.pop(tok, None)
            if stale:
                self._bump_preview_sessions_rev()
            live = {
                str(sess.get("template"))
                for tok, sess in sessions.items()
                if isinstance(sess, dict) and sess.get("template")
                and (sids.get(tok) or _age(sess) < self._ASSETS_WATCH_IDLE_SEC)
            }
        watch_lock = getattr(self, "_assets_watch_templates_lock", None)
        if watch_lock is None:
            return
        with watch_lock:
            # Templates open in a Spore Studio editor stay watched too.
            live |= set((getattr(self, "_assets_watch_editor_sids", None) or {}).values())
            gone = self._assets_watch_templates - live
            self._assets_watch_templates.intersection_update(live)
        if stale or gone:
            logger.debug("Preview sweep: dropped %d session(s); stopped watching %s", len(stale), sorted(gone))

    def get_assets_watch_templates(self) -> List[str]:
        with self._assets_watch_templates_lock:
            return sorted(self._assets_watch_templates)

    def _stop_twitch_api_worker(self) -> None:
        """Signal the dedicated Twitch API worker thread to exit."""
        with self._twitch_api_worker_lock:
            if not self._twitch_api_worker_started:
                return
        try:
            # put_nowait: a full queue (worker stuck) must not hang the caller,
            # which is often the restart thread.
            self._twitch_api_queue.put_nowait(None)
        except Exception as e:
            logger.debug("Could not enqueue Twitch API worker shutdown: %s", e)

    def ensure_twitch_api_worker(self) -> None:
        with self._twitch_api_worker_lock:
            if self._twitch_api_worker_started:
                return
            self._twitch_api_worker_started = True
        threading.Thread(
            target=self._twitch_api_worker_loop,
            name="MycelianTwitchApiWorker",
            daemon=True,
        ).start()

    _TWITCH_API_BATCH_MAX = 8
    # Overlays stop waiting for a twitch-api-response after 30 s (title.html's
    # API_WATCHDOG_MS); a reply slower than this is reported so a log shows why.
    _TWITCH_API_SLOW_REPLY_SEC = 25.0
    _TWITCH_API_SLOW_REPLY_LOG_EVERY_SEC = 600.0

    def _note_slow_twitch_api_reply(
        self, endpoint: str, received_at: float, started_at: float
    ) -> None:
        """Warn (at most every 10 min) when an overlay's Helix reply went out late."""
        now = time.monotonic()
        total = now - received_at
        if total < self._TWITCH_API_SLOW_REPLY_SEC:
            return
        last = getattr(self, "_twitch_api_slow_reply_logged_at", None)
        if last is not None and now - last < self._TWITCH_API_SLOW_REPLY_LOG_EVERY_SEC:
            return
        self._twitch_api_slow_reply_logged_at = now
        logger.warning(
            "Overlay Twitch API reply took %.0fs (%.0fs waiting for the Twitch API "
            "worker, %.0fs for Twitch; %s more queued): %s",
            total,
            started_at - received_at,
            now - started_at,
            self._twitch_api_queue.qsize(),
            endpoint,
        )

    def _submit_twitch_api_coro(self, coro) -> None:
        self.ensure_twitch_api_worker()
        try:
            with self._queue_metrics_lock:
                self._tw_enqueue_times.append(time.monotonic())
            self._twitch_api_queue.put_nowait(coro)
        except queue.Full:
            self._record_event_timestamp(self._tw_drop_times)
            logger.warning(
                "Twitch API queue full (%s); dropping request",
                self._twitch_api_queue.qsize(),
            )
            _bottleneck_print(f"tw_drop depth={self._twitch_api_queue.qsize()}")

    def _twitch_api_worker_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            stop = False
            while not stop:
                # Run everything already queued together. One at a time, a burst
                # of overlay requests (several sources polling on the same tick)
                # queued each reply behind the others and overlays timed out.
                batch = [self._twitch_api_queue.get()]
                while len(batch) < self._TWITCH_API_BATCH_MAX:
                    try:
                        batch.append(self._twitch_api_queue.get_nowait())
                    except queue.Empty:
                        break
                with self._queue_metrics_lock:
                    for _ in batch:
                        if self._tw_enqueue_times:
                            self._tw_enqueue_times.popleft()
                if None in batch:
                    stop = True
                coros = [c for c in batch if c is not None]
                if not coros:
                    continue
                try:
                    results = loop.run_until_complete(
                        asyncio.gather(*coros, return_exceptions=True)
                    )
                except Exception as e:
                    logger.error("Twitch API worker batch failed: %s", e, exc_info=True)
                    continue
                for result in results:
                    if isinstance(result, Exception):
                        logger.error(
                            "Twitch API worker job failed: %s",
                            result,
                            exc_info=result,
                        )
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass
            with self._twitch_api_worker_lock:
                self._twitch_api_worker_started = False
            from .shutdown import is_shutdown_in_progress

            if self._twitch_api_queue.qsize() and not is_shutdown_in_progress():
                self.ensure_twitch_api_worker()  # requests that came in while this one stopped

    def _log_socket_lifecycle(self, action: str, sid: Any, connected: int) -> None:
        """Rate-limit OBS reconnect INFO logs; always keep debug."""
        now = time.monotonic()
        last = getattr(self, "_socket_lifecycle_log_last", 0.0)
        suppressed = getattr(self, "_socket_lifecycle_log_suppressed", 0)
        logger.debug(
            "Socket.IO client %s sid=%s (connected=%s)", action, sid, connected
        )
        if last and (now - last) < 5.0:
            self._socket_lifecycle_log_suppressed = suppressed + 1
            return
        extra = ""
        if suppressed:
            extra = f" ({suppressed} more in the last {now - last:.0f}s)"
        logger.info(
            "Socket.IO client %s sid=%s (connected=%s)%s",
            action,
            sid,
            connected,
            extra,
        )
        self._socket_lifecycle_log_last = now
        self._socket_lifecycle_log_suppressed = 0

    def _socket_client_connected(self) -> int:
        with self._socket_connected_lock:
            self._socket_connected_count += 1
            self._record_event_timestamp(self._socket_connect_times)
            count = self._socket_connected_count
        _bottleneck_print(
            f"connect connected={count} net_30s={self._net_connects_30s()}"
        )
        return count

    def _socket_client_disconnected(self) -> int:
        with self._socket_connected_lock:
            self._socket_connected_count = max(0, self._socket_connected_count - 1)
            self._record_event_timestamp(self._socket_disconnect_times)
            count = self._socket_connected_count
        _bottleneck_print(
            f"disconnect connected={count} net_30s={self._net_connects_30s()}"
        )
        return count

    def _get_socket_connected_count(self) -> int:
        with self._socket_connected_lock:
            return self._socket_connected_count

    def _preview_iframe_sid_count(self) -> int:
        with self._preview_sessions_lock:
            return len(self._pretend_sids | set(self._preview_iframe_tokens))

    def _overlay_socket_connected_count(self) -> int:
        """Socket.IO clients that are OBS/overlay sources, not Spore Studio previews."""
        return max(0, self._get_socket_connected_count() - self._preview_iframe_sid_count())

    def _overlay_connected_routes(self) -> Set[str]:
        """Template routes that have sent overlay_hello from a non-preview client."""
        with self._socket_connected_lock:
            routes = getattr(self, "_overlay_hello_routes", None) or {}
            return {route for route in routes.values() if route}

    def _register_overlay_hello(self, sid: str, path: Any) -> None:
        if not sid:
            return
        try:
            if self._is_preview_page(sid):
                return
        except Exception:
            pass
        try:
            from .obs_browser_source_match import overlay_template_route_from_path
        except Exception:
            return
        route = overlay_template_route_from_path(str(path or ""))
        if not route:
            return
        with self._socket_connected_lock:
            routes = getattr(self, "_overlay_hello_routes", None)
            if routes is None:
                self._overlay_hello_routes = {}
                routes = self._overlay_hello_routes
            routes[str(sid)] = route

    def _unregister_overlay_hello(self, sid: str) -> None:
        if not sid:
            return
        with self._socket_connected_lock:
            routes = getattr(self, "_overlay_hello_routes", None)
            if routes is None:
                return
            routes.pop(str(sid), None)

    def _overlay_hello_route_for_sid(self, sid: str) -> Optional[str]:
        if not sid:
            return None
        with self._socket_connected_lock:
            routes = getattr(self, "_overlay_hello_routes", None) or {}
            return routes.get(str(sid))

    def _handshake_route_for_sid(self, sid: str, data: Any = None) -> Optional[str]:
        """Prefer overlay_hello path; fall back to client-reported route."""
        route = self._overlay_hello_route_for_sid(sid)
        if route:
            return route
        if not isinstance(data, dict):
            return None
        raw = data.get("route") or data.get("path") or ""
        if not raw:
            return None
        try:
            from .obs_browser_source_match import overlay_template_route_from_path
        except Exception:
            overlay_template_route_from_path = None  # type: ignore[assignment]
        text = str(raw)
        if overlay_template_route_from_path is not None:
            parsed = overlay_template_route_from_path(text)
            if parsed:
                return parsed
        return text.strip().lstrip("/") or None

    def _record_http_latency(self, elapsed_ms: float, path: str) -> None:
        now = time.time()
        with self._http_latency_lock:
            self._http_latency_samples.append((now, elapsed_ms))
            cutoff = now - self._HTTP_LATENCY_WINDOW_SEC
            while (
                self._http_latency_samples and self._http_latency_samples[0][0] < cutoff
            ):
                self._http_latency_samples.popleft()

    def _http_latency_stats(self) -> Dict[str, float]:
        now = time.time()
        with self._http_latency_lock:
            cutoff = now - self._HTTP_LATENCY_WINDOW_SEC
            values = [ms for ts, ms in self._http_latency_samples if ts >= cutoff]
        if not values:
            return {"http_p50_ms": 0.0, "http_p95_ms": 0.0, "http_max_ms": 0.0}
        return {
            "http_p50_ms": _percentile_value(values, 0.50),
            "http_p95_ms": _percentile_value(values, 0.95),
            "http_max_ms": float(max(values)),
        }

    def _queue_oldest_age_ms(self, enqueue_times: Deque[float]) -> float:
        with self._queue_metrics_lock:
            if not enqueue_times:
                return 0.0
            return max(0.0, (time.monotonic() - enqueue_times[0]) * 1000.0)

    def _emit_delivery_p95_ms(self) -> float:
        with self._overload_lock:
            if not self._emit_delivery_lags_ms:
                return 0.0
            return _percentile_value(list(self._emit_delivery_lags_ms), 0.95)

    def _net_connects_30s(self) -> int:
        cutoff = time.time() - 30.0
        with self._overload_lock:
            while self._socket_connect_times and self._socket_connect_times[0] < cutoff:
                self._socket_connect_times.popleft()
            while (
                self._socket_disconnect_times
                and self._socket_disconnect_times[0] < cutoff
            ):
                self._socket_disconnect_times.popleft()
            connects = sum(1 for t in self._socket_connect_times if t >= cutoff)
            disconnects = sum(1 for t in self._socket_disconnect_times if t >= cutoff)
        return connects - disconnects

    def _record_event_timestamp(self, bucket: Deque[float]) -> None:
        with self._overload_lock:
            bucket.append(time.time())

    def _record_slow_request(
        self, source: str = "unknown", elapsed_sec: Optional[float] = None
    ) -> None:
        now = time.time()
        with self._overload_lock:
            self._slow_request_times.append(now)
        recent = self._slow_request_count_recent()
        if elapsed_sec is not None:
            _bottleneck_print(
                f"slow_request source={source} elapsed={elapsed_sec:.3f}s recent={recent}"
            )
            logger.debug(
                "slow_request recorded source=%s elapsed=%.3fs recent=%s",
                source,
                elapsed_sec,
                recent,
            )
        else:
            _bottleneck_print(f"slow_request source={source} recent={recent}")
            logger.debug("slow_request recorded source=%s recent=%s", source, recent)

    def _slow_request_count_recent(self) -> int:
        cutoff = time.time() - self._OVERLOAD_SLOW_REQUEST_WINDOW_SEC
        with self._overload_lock:
            while self._slow_request_times and self._slow_request_times[0] < cutoff:
                self._slow_request_times.popleft()
            return len(self._slow_request_times)

    def _collect_bottleneck_metrics(self) -> Dict[str, Any]:
        clients = self._get_socket_connected_count()
        try:
            tc_depth = self._template_control_queue.qsize()
        except Exception:
            tc_depth = 0
        try:
            tw_depth = self._twitch_api_queue.qsize()
        except Exception:
            tw_depth = 0
        slow_recent = self._slow_request_count_recent()
        stale_sec = self._heartbeat_stale_seconds()
        http_stats = self._http_latency_stats()
        hub_drift = 0.0
        if self._last_heartbeat_mono is not None:
            hub_drift = max(
                0.0,
                (
                    time.monotonic()
                    - self._last_heartbeat_mono
                    - self._HEARTBEAT_EXPECTED_INTERVAL_SEC
                )
                * 1000.0,
            )
        with self._overload_lock:
            tc_drops = _count_recent_timestamps(
                self._tc_drop_times, self._BN_COUNTER_WINDOW_SEC
            )
            tw_drops = _count_recent_timestamps(
                self._tw_drop_times, self._BN_COUNTER_WINDOW_SEC
            )
            emit_errors = _count_recent_timestamps(
                self._socket_emit_error_times, self._BN_COUNTER_WINDOW_SEC
            )
        return {
            "hub_tick_drift_ms": hub_drift,
            "heartbeat_stale_sec": stale_sec if stale_sec is not None else 0.0,
            "http_p50_ms": http_stats["http_p50_ms"],
            "http_p95_ms": http_stats["http_p95_ms"],
            "http_max_ms": http_stats["http_max_ms"],
            "slow_requests_recent": slow_recent,
            "template_control_queue_depth": tc_depth,
            "template_control_oldest_age_ms": self._queue_oldest_age_ms(
                self._tc_enqueue_times
            ),
            "template_control_drops_60s": tc_drops,
            "emit_delivery_p95_ms": self._emit_delivery_p95_ms(),
            "twitch_api_queue_depth": tw_depth,
            "twitch_api_oldest_age_ms": self._queue_oldest_age_ms(
                self._tw_enqueue_times
            ),
            "twitch_api_drops_60s": tw_drops,
            "socket_emit_errors_60s": emit_errors,
            "net_connects_30s": self._net_connects_30s(),
            "connected_clients": clients,
            "template_control_worker_alive": self._template_control_worker_alive,
        }

    def _maybe_log_bottleneck_calibration_watch(self, m: Dict[str, Any]) -> None:
        """Log metrics approaching hard thresholds (calibration aid)."""
        watches = [
            (
                "hub_tick_drift_ms",
                m.get("hub_tick_drift_ms", 0),
                self._BN_HUB_TICK_DRIFT_MS,
            ),
            ("http_p95_ms", m.get("http_p95_ms", 0), self._BN_HTTP_P95_MS),
            (
                "template_control_oldest_age_ms",
                m.get("template_control_oldest_age_ms", 0),
                self._BN_TC_OLDEST_AGE_MS,
            ),
            (
                "template_control_queue_depth",
                m.get("template_control_queue_depth", 0),
                float(self._BN_TC_QUEUE_DEPTH_HARD),
            ),
            (
                "twitch_api_oldest_age_ms",
                m.get("twitch_api_oldest_age_ms", 0),
                self._BN_TW_OLDEST_AGE_MS,
            ),
            (
                "twitch_api_queue_depth",
                m.get("twitch_api_queue_depth", 0),
                float(self._BN_TW_QUEUE_DEPTH_HARD),
            ),
        ]
        for name, value, threshold in watches:
            if threshold > 0 and value >= threshold * 0.5:
                logger.info(
                    "WebEngine bottleneck watch: %s=%.0f (thresh %.0f)",
                    name,
                    value,
                    threshold,
                )

    def _apply_overload_hysteresis(
        self, raw_bottlenecked: bool, now_mono: Optional[float] = None
    ) -> bool:
        """Latch Overloaded only after a sustained bottleneck, and hold it briefly."""
        now = time.monotonic() if now_mono is None else now_mono
        if raw_bottlenecked:
            self._clear_since_mono = None
            if self._held_overloaded:
                held = True
            else:
                if self._bottleneck_since_mono is None:
                    self._bottleneck_since_mono = now
                held = (now - self._bottleneck_since_mono) >= self._BN_OVERLOAD_HOLD_SEC
        else:
            self._bottleneck_since_mono = None
            if self._held_overloaded:
                if self._clear_since_mono is None:
                    self._clear_since_mono = now
                held = (now - self._clear_since_mono) < self._BN_OVERLOAD_CLEAR_SEC
            else:
                self._clear_since_mono = None
                held = False
        self._held_overloaded = held
        return held

    def _get_bottleneck_diagnostics(self) -> Dict[str, Any]:
        """Real-time gevent-thread bottleneck evaluation."""
        m = self._collect_bottleneck_metrics()
        evaluated = evaluate_bottleneck(
            m,
            is_running=self.is_running,
            template_control_emit_worker_started=(
                self._template_control_emit_worker_started
            ),
            hub_tick_drift_ms=self._BN_HUB_TICK_DRIFT_MS,
            http_p95_ms=self._BN_HTTP_P95_MS,
            tc_oldest_age_ms=self._BN_TC_OLDEST_AGE_MS,
            tc_queue_depth_hard=self._BN_TC_QUEUE_DEPTH_HARD,
            tw_oldest_age_ms=self._BN_TW_OLDEST_AGE_MS,
            tw_queue_depth_hard=self._BN_TW_QUEUE_DEPTH_HARD,
            slow_request_count=self._OVERLOAD_SLOW_REQUEST_COUNT,
            http_p95_soft_ms=self._BN_HTTP_P95_SOFT_MS,
            tc_queue_depth_soft=self._BN_TC_QUEUE_DEPTH_SOFT,
            net_connects_30s=self._BN_NET_CONNECTS_30S,
        )
        raw = bool(evaluated["bottlenecked"])
        held = self._apply_overload_hysteresis(raw)
        _bottleneck_print(
            f"eval bottlenecked={held} raw={raw} hard={evaluated['hard_reasons']} "
            f"soft={evaluated['soft_hits']}"
        )
        return {
            "bottlenecked": held,
            "raw_bottlenecked": raw,
            "reasons": evaluated["reasons"],
            "metrics": m,
            "hard_reasons": evaluated["hard_reasons"],
            "soft_hits": evaluated["soft_hits"],
        }

    def _get_overload_diagnostics(self) -> Dict[str, Any]:
        """Backward-compatible wrapper around bottleneck diagnostics."""
        diag = self._get_bottleneck_diagnostics()
        return {
            "overloaded": diag["bottlenecked"],
            "reasons": diag["reasons"],
            "metrics": diag["metrics"],
        }

    def _is_overloaded(self) -> bool:
        return self._get_bottleneck_diagnostics()["bottlenecked"]

    def _maybe_log_health_state_transition(
        self, state: str, bottleneck_diag: Dict[str, Any]
    ) -> None:
        """Log once when health enters or leaves Overloaded."""
        prev = self._last_reported_health_state
        if state == prev:
            return

        if state == WEBENGINE_STATE_OVERLOADED:
            reasons = bottleneck_diag.get("reasons") or []
            metrics = bottleneck_diag.get("metrics") or {}
            reason_str = "; ".join(reasons) if reasons else "unknown"
            logger.warning(
                "WebEngine health: Overloaded — %s; clients: %s; "
                "template_control_queue: %s; twitch_api_queue: %s",
                reason_str,
                metrics.get("connected_clients", "?"),
                metrics.get("template_control_queue_depth", "?"),
                metrics.get("twitch_api_queue_depth", "?"),
            )
            _bottleneck_print(f"state OVERLOADED reasons={reason_str}")
            self._last_overload_health_log_at = time.time()
        elif prev == WEBENGINE_STATE_OVERLOADED:
            logger.warning(
                "WebEngine health: recovered from Overloaded (now %s)", state
            )
            _bottleneck_print(f"state recovered from OVERLOADED now={state}")

        self._last_reported_health_state = state

    def _heartbeat_stale_seconds(self) -> Optional[float]:
        last = self._last_gevent_heartbeat
        if last is None:
            return None
        return time.monotonic() - last

    def _is_heartbeat_stale(self) -> bool:
        stale = self._heartbeat_stale_seconds()
        return stale is not None and stale > self._FREEZE_HEALTH_SEC

    def _thread_alive(self) -> bool:
        return self.server_thread is not None and self.server_thread.is_alive()

    def _is_zombie_thread(self) -> bool:
        return self._thread_alive() and not self.is_running

    def _local_connect_host(self) -> str:
        """Return an address local clients can connect to.

        Wildcard addresses are valid listener addresses, but they are not
        destinations. Internal health checks and generated local URLs must use
        loopback while the server continues to bind to all interfaces.
        """
        if self.host in ("0.0.0.0", ""):
            return "127.0.0.1"
        return self.host

    def get_health(self) -> Dict[str, Any]:
        """Structured overlay-server health for footer and supervisor."""
        from .shutdown import is_shutdown_in_progress

        thread_alive = self._thread_alive()
        bottleneck_diag = self._get_bottleneck_diagnostics()
        overloaded = bottleneck_diag["bottlenecked"]
        clients = bottleneck_diag["metrics"]["connected_clients"]
        stale_sec = self._heartbeat_stale_seconds()
        with self._restart_lock:
            restart_attempts = self._restart_attempts
            gave_up = (
                self._restart_giveup_notified
                or restart_attempts >= self._MAX_RESTART_ATTEMPTS
            )

        detail_parts: List[str] = []
        if clients:
            detail_parts.append(f"{clients} clients")
        if self._last_run_error:
            detail_parts.append(str(self._last_run_error)[:80])
        if stale_sec is not None and stale_sec > self._FREEZE_HEALTH_SEC:
            detail_parts.append(f"heartbeat {stale_sec:.0f}s stale")
        if overloaded:
            detail_parts.extend(bottleneck_diag["reasons"])

        if self.is_running and thread_alive and not self._is_heartbeat_stale():
            gave_up = False  # the last attempt worked

        state = WEBENGINE_STATE_RUNNING
        if is_shutdown_in_progress() and not self.is_running and not thread_alive:
            state = WEBENGINE_STATE_STOPPED
        elif self._restart_in_progress:
            state = WEBENGINE_STATE_RESTARTING
        elif (
            gave_up
            or self._is_zombie_thread()
            or (self._last_run_error and not self.is_running)
            or (not thread_alive and not self.is_running)
        ):
            state = WEBENGINE_STATE_CRASHED
        elif self.is_running and self._is_heartbeat_stale():
            state = WEBENGINE_STATE_STALLED
        elif self.is_running and overloaded:
            state = WEBENGINE_STATE_OVERLOADED
        elif self.is_running:
            state = WEBENGINE_STATE_RUNNING
        elif thread_alive and self._server_started_at is None:
            state = WEBENGINE_STATE_STARTING
        elif thread_alive and self._last_gevent_heartbeat is None:
            started = self._server_started_at or 0.0
            if time.monotonic() - started < self._STARTING_GRACE_SEC:
                state = WEBENGINE_STATE_STARTING
            else:
                state = WEBENGINE_STATE_CRASHED
        else:
            state = WEBENGINE_STATE_STOPPED

        self._maybe_log_health_state_transition(state, bottleneck_diag)

        return {
            "state": state,
            "connected_clients": clients,
            "is_running": self.is_running,
            "thread_alive": thread_alive,
            "last_error": self._last_run_error,
            "restart_attempts": restart_attempts,
            "overload": overloaded,
            "overload_reasons": bottleneck_diag["reasons"],
            "overload_metrics": bottleneck_diag["metrics"],
            "bottlenecked": overloaded,
            "bottleneck_reasons": bottleneck_diag["reasons"],
            "bottleneck_metrics": bottleneck_diag["metrics"],
            "heartbeat_stale_sec": stale_sec,
            "detail": "; ".join(detail_parts),
        }

    def _all_template_configs_rate_limited(self, client_key: str) -> bool:
        now = time.time()
        window = self._ALL_TEMPLATE_CONFIGS_RATE_WINDOW_SEC
        limit = self._ALL_TEMPLATE_CONFIGS_RATE_LIMIT
        with self._all_template_configs_rate_lock:
            hits = self._all_template_configs_rate.setdefault(
                client_key, deque(maxlen=limit + 2)
            )
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                return True
            hits.append(now)
            return False

    def _port_is_open(self) -> bool:
        try:
            with socket.create_connection(
                (self._local_connect_host(), self.port), timeout=0.5
            ):
                return True
        except OSError:
            return False

    def _probe_health_endpoint(self) -> bool:
        try:
            req = Request(
                f"http://{self._local_connect_host()}:{self.port}/api/health",
                headers={"User-Agent": "Mycelian-WebEngine-Probe"},
            )
            with urlopen(req, timeout=2.0) as resp:
                return resp.status == 200
        except Exception:
            return False

    def _log_port_holder_hint(self) -> None:
        if sys.platform == "win32":
            try:
                out = subprocess.run(
                    [
                        "netstat",
                        "-ano",
                        "-p",
                        "TCP",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                needle = (
                    f"{self.host}:{self.port}"
                    if self.host != "0.0.0.0"
                    else f":{self.port}"
                )
                for line in out.stdout.splitlines():
                    if needle in line and "LISTENING" in line.upper():
                        logger.warning(
                            "Port %s may be held by: %s", self.port, line.strip()
                        )
                        return
            except Exception as e:
                logger.debug("Could not log port holder hint: %s", e)
            return

        if sys.platform == "darwin":
            try:
                out = subprocess.run(
                    ["lsof", "-nP", f"-iTCP:{self.port}", "-sTCP:LISTEN"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                for line in out.stdout.splitlines():
                    if line.strip() and not line.startswith("COMMAND"):
                        logger.warning(
                            "Port %s may be held by: %s", self.port, line.strip()
                        )
                        return
            except Exception as e:
                logger.debug("Could not log port holder hint: %s", e)

    def _run_off_hub(self, fn, *args):
        """Call a blocking ``fn`` without stalling the gevent hub (TH-04 / TH-05).

        On the hub thread the call runs on gevent's native threadpool and only
        the calling greenlet waits; the result (or exception) is the same. Off
        the hub it is a plain call. ``fn`` must not need the request context.
        """
        if threading.get_ident() != self._server_thread_ident:
            return fn(*args)
        try:
            from gevent import get_hub

            pool = get_hub().threadpool
        except Exception:
            return fn(*args)
        return pool.apply(fn, args)

    # ----- Spore Studio work that used to run on the hub (WE-40) -----

    _SPORE_DRAFT_CACHE_SIZE = 8
    _SPORE_DRAFT_CACHE_TTL_SEC = 60.0

    def _spore_write(self, fn, *args):
        """Run a template save/create/delete; one at a time (they share files and routes)."""
        lock = self.__dict__.setdefault("_spore_write_lock", HubSafeLock())
        with lock:
            return fn(*args)

    def _spore_compile_draft(self, model: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """``compile_preview_draft``, reused for the same model for a short while.

        The preview draft and the Advanced JS checker compile the same unsaved model
        within a second or two of each other. The key includes the template-config
        generation so a saved Source Settings change is never answered from cache.
        """
        from .spore_studio import save_pipeline as _sp

        try:
            body = json.dumps(model, sort_keys=True, separators=(",", ":"), default=str)
        except (TypeError, ValueError):
            return _sp.compile_preview_draft(model)
        key = (
            hashlib.sha1(body.encode("utf-8")).hexdigest(),
            getattr(self, "_template_config_generation", 0),
        )
        cache = self.__dict__.setdefault("_spore_draft_cache", OrderedDict())
        lock = self.__dict__.setdefault("_spore_draft_cache_lock", HubSafeLock())
        now = time.monotonic()
        with lock:
            hit = cache.get(key)
            if hit is not None and now - hit[2] < self._SPORE_DRAFT_CACHE_TTL_SEC:
                cache.move_to_end(key)
                return hit[0], copy.deepcopy(hit[1])
        html, config = _sp.compile_preview_draft(model)
        with lock:
            cache[key] = (html, copy.deepcopy(config), now)
            while len(cache) > self._SPORE_DRAFT_CACHE_SIZE:
                cache.popitem(last=False)
        return html, config

    def _compiled_draft_template(self, draft_html: str):
        """Jinja template for a preview draft, compiled once per draft (about 18 ms each)."""
        cache = self.__dict__.setdefault("_draft_template_cache", OrderedDict())
        key = hashlib.sha1(draft_html.encode("utf-8")).hexdigest()
        template = cache.get(key)
        if template is None:
            template = self.app.jinja_env.from_string(draft_html)
            cache[key] = template
            while len(cache) > self._SPORE_DRAFT_CACHE_SIZE:
                cache.popitem(last=False)
        else:
            cache.move_to_end(key)
        return template

    def _hub_alert_state_serialized(self, handler):
        """Let one hub greenlet at a time into AlertStateManager (TH-14).

        Its RLock is re-entrant per OS thread and every hub greenlet shares one
        thread, so when a handler yields while holding it (the remote-DB poll)
        a second greenlet walks straight in. A gevent lock makes the second
        one wait cooperatively instead; uncontended (SQLite never yields) it
        changes nothing.
        """

        @functools.wraps(handler)
        def wrapper(*args, **kwargs):
            with self._hub_alert_state_guard():
                return handler(*args, **kwargs)

        return wrapper

    def _hub_alert_state_guard(self):
        if threading.get_ident() != self._server_thread_ident:
            return contextlib.nullcontext()
        try:
            from gevent.lock import RLock as GeventRLock
        except Exception:
            return contextlib.nullcontext()
        locks = self.__dict__.setdefault("_hub_alert_state_locks", {})
        gen = self._hub_run_generation()
        lock = locks.get(gen)
        if lock is None:
            locks.clear()  # locks of earlier hubs belong to dead loops
            lock = locks[gen] = GeventRLock()
        return lock

    def _hub_run_generation(self) -> int:
        """Run generation owned by the calling (hub) thread."""
        gens = getattr(self, "_run_thread_generations", None)
        if gens:
            gen = gens.get(threading.get_ident())
            if gen is not None:
                return gen
        return self._run_generation

    def _run_is_current(self, gen: int) -> bool:
        return bool(self.is_running) and gen == self._run_generation

    def ensure_web_engine_heartbeat(self) -> None:
        """Log connected client count periodically and arm the freeze watchdog."""
        with self._heartbeat_lock:
            if self._heartbeat_task_started:
                return
            self._heartbeat_task_started = True
            # Seed the heartbeat now so the watchdog has a baseline.
            self._last_gevent_heartbeat = time.monotonic()
        try:
            self.socketio.start_background_task(self._web_engine_heartbeat_loop)
        except Exception as exc:
            with self._heartbeat_lock:
                self._heartbeat_task_started = False
            logger.warning(
                "Could not start WebEngine heartbeat task: %s", exc, exc_info=True
            )
            return

        # Native (non-greenlet) watchdog thread: keeps running even if the gevent
        # hub is fully blocked, so it can capture the frozen state.
        if self._watchdog_thread is None or not self._watchdog_thread.is_alive():
            self._watchdog_thread = threading.Thread(
                target=self._watchdog_loop,
                name="MycelianWebEngineWatchdog",
                daemon=True,
            )
            self._watchdog_thread.start()

    def ensure_startup_client_sync(self) -> None:
        """Arm the one-shot overlay startup sync (soft recovery / dock wake)."""
        with self._startup_client_sync_lock:
            if self._startup_client_sync_started:
                return
            self._startup_client_sync_started = True
        try:
            self.socketio.start_background_task(self._startup_client_sync_loop)
        except Exception as exc:
            with self._startup_client_sync_lock:
                self._startup_client_sync_started = False
            logger.warning(
                "Could not start WebEngine startup client sync: %s",
                exc,
                exc_info=True,
            )

    def _emit_startup_overlay_recovery_once(self) -> None:
        if self._startup_overlay_recovery_sent:
            return
        self._startup_overlay_recovery_sent = True
        try:
            self.broadcast_overlay_recovery("web_engine", "startup")
        except Exception as e:
            logger.debug("WebEngine startup overlay-recovery failed: %s", e)

    def _maybe_enqueue_startup_dock_wake(self) -> bool:
        """Wake Mycelian OBS custom browser docks that have not connected.

        Returns True when there is nothing left to wait for (no such docks,
        already connected, already attempted, or a wake was queued).
        Returns False when OBS is not up yet or we are waiting one poll for
        overlay_hello from docks that may still be loading.
        """
        if _obs_dock_reload_already_done():
            return True
        routes = self.overlay_source_routes()
        if not routes:
            return False
        try:
            from .obs_browser_docks import (
                ensure_dock_boot_html,
                is_dock_boot_file_url,
                list_mycelian_extra_browser_docks,
                migrate_extra_browser_docks_to_boot,
                obs_appears_running,
                pending_docks_missing_routes,
                set_dock_boot_context,
                wake_mycelian_browser_docks,
            )
        except Exception as e:
            logger.warning("WebEngine startup sync: dock helpers unavailable: %s", e)
            return True
        try:
            ensure_dock_boot_html()
            set_dock_boot_context(self.port, routes)
        except Exception as e:
            logger.debug("WebEngine startup sync: dock boot file skipped: %s", e)
        try:
            docks = list_mycelian_extra_browser_docks(self.port, routes)
        except Exception as e:
            logger.warning("WebEngine startup sync: ExtraBrowserDocks read failed: %s", e)
            return True
        if not docks:
            logger.warning(
                "WebEngine startup sync: no Mycelian OBS browser docks found in OBS config"
            )
            return True
        if not obs_appears_running():
            try:
                migrate_extra_browser_docks_to_boot(self.port, routes)
            except Exception as e:
                logger.debug("WebEngine startup sync: dock retarget skipped: %s", e)
            return False
        pending = pending_docks_missing_routes(
            docks, self._overlay_connected_routes()
        )
        if not pending:
            logger.warning(
                "WebEngine startup sync: Mycelian OBS docks already connected"
            )
            return True
        http_pending = [
            row for row in pending if not is_dock_boot_file_url(row.get("url"))
        ]
        if not http_pending:
            logger.warning(
                "WebEngine startup sync: Mycelian OBS docks are on the local "
                "boot page and will load when the overlay answers"
            )
            return True
        if not getattr(self, "_dock_wake_grace_done", False):
            self._dock_wake_grace_done = True
            return False
        if not _claim_obs_dock_reload_this_process():
            return True
        titles = [str(row.get("title") or row.get("route") or "") for row in http_pending]
        try:
            threading.Thread(
                target=wake_mycelian_browser_docks,
                args=(http_pending,),
                name="MycelianOBSDockWake",
                daemon=True,
            ).start()
            logger.warning(
                "WebEngine startup sync: Mycelian OBS docks need an OBS restart %s",
                titles,
            )
        except Exception as e:
            logger.warning(
                "WebEngine startup sync: OBS dock wake failed to start: %s", e
            )
        return True

    def _startup_client_sync_loop(self) -> None:
        """After settle: overlay-recovery, then dock wake.

        Browser sources that never loaded are handled by the overlay keeper
        (``overlay_sync``), which also covers OBS opening or reconnecting later.
        """
        gen = self._hub_run_generation()
        try:
            self.socketio.sleep(self._STARTUP_CLIENT_SYNC_SETTLE_SEC)
        except Exception:
            return
        if not self._run_is_current(gen):
            return

        deadline = time.monotonic() + self._STARTUP_CLIENT_SYNC_OBS_WAIT_SEC
        dock_attempted = False
        while self._run_is_current(gen):
            overlay_clients = self._overlay_socket_connected_count()
            if overlay_clients > 0:
                self._emit_startup_overlay_recovery_once()

            if not dock_attempted:
                dock_attempted = self._maybe_enqueue_startup_dock_wake()

            if dock_attempted:
                logger.warning(
                    "WebEngine startup sync: %s overlay client(s); "
                    "dock wake attempted=%s",
                    overlay_clients,
                    _obs_dock_reload_already_done(),
                )
                return

            if time.monotonic() >= deadline:
                logger.warning(
                    "WebEngine startup sync: finished wait overlay_clients=%s "
                    "dock wake attempted=%s",
                    overlay_clients,
                    dock_attempted,
                )
                return
            try:
                self.socketio.sleep(self._STARTUP_CLIENT_SYNC_POLL_SEC)
            except Exception:
                return

    def _web_engine_heartbeat_loop(self) -> None:
        gen = self._hub_run_generation()
        try:
            while self._run_is_current(gen):
                try:
                    self.socketio.sleep(self._HEARTBEAT_EXPECTED_INTERVAL_SEC)
                except Exception:
                    break
                if not self._run_is_current(gen):
                    break
                # One bad tick (diagnostics, formatting) must not end the
                # greenlet: a stalled heartbeat reads as a frozen hub and the
                # supervisor would restart a healthy server (WE-27).
                try:
                    self._web_engine_heartbeat_tick()
                except Exception as exc:
                    self._last_gevent_heartbeat = time.monotonic()
                    logger.debug("WebEngine heartbeat tick failed: %s", exc, exc_info=True)
        finally:
            if gen == self._run_generation:
                with self._heartbeat_lock:
                    self._heartbeat_task_started = False

    def _web_engine_heartbeat_tick(self) -> None:
        now_mono = time.monotonic()
        if self._last_heartbeat_mono is not None:
            drift_ms = max(
                0.0,
                (
                    now_mono
                    - self._last_heartbeat_mono
                    - self._HEARTBEAT_EXPECTED_INTERVAL_SEC
                )
                * 1000.0,
            )
        else:
            drift_ms = 0.0
        self._last_heartbeat_mono = now_mono
        # Mark the gevent hub as alive for the watchdog.
        self._last_gevent_heartbeat = now_mono
        try:
            self._sweep_preview_sessions()
        except Exception as exc:
            logger.debug("Preview session sweep failed: %s", exc)
        bottleneck_diag = self._get_bottleneck_diagnostics()
        m = bottleneck_diag.get("metrics") or {}
        status = "overloaded" if bottleneck_diag.get("bottlenecked") else "running"
        _bottleneck_print(
            f"heartbeat drift={drift_ms:.0f}ms p95={m.get('http_p95_ms', 0):.0f}ms "
            f"tc_q={m.get('template_control_queue_depth', 0)} "
            f"tc_age={m.get('template_control_oldest_age_ms', 0):.0f}ms "
            f"drops={m.get('template_control_drops_60s', 0)} "
            f"clients={m.get('connected_clients', 0)} -> {status}"
        )
        if bottleneck_diag.get("bottlenecked"):
            logger.debug(
                "WebEngine heartbeat: overloaded — %s; clients=%s "
                "template_control_queue=%s template_control_oldest_age_ms=%s "
                "http_p95_ms=%s",
                "; ".join(bottleneck_diag.get("reasons") or []),
                m.get("connected_clients"),
                m.get("template_control_queue_depth"),
                m.get("template_control_oldest_age_ms"),
                m.get("http_p95_ms"),
            )
        else:
            self._maybe_log_bottleneck_calibration_watch(m)
            logger.debug(
                "WebEngine heartbeat: connected_clients=%s is_running=%s",
                self._get_socket_connected_count(),
                self.is_running,
            )

    _GEVENT_MONITOR_ENV = "MYCELIAN_GEVENT_MONITOR"
    _GEVENT_MONITOR_LOG_INTERVAL_SEC = 30.0

    def _maybe_enable_gevent_blocking_monitor(self) -> None:
        """Opt-in diagnostics (TH-13): log hub stalls >1s with the blocking stack.

        Off unless ``MYCELIAN_GEVENT_MONITOR`` is set; it only logs. Must run on
        the hub thread before ``socketio.run`` starts the loop.
        """
        if not os.environ.get(self._GEVENT_MONITOR_ENV):
            return
        try:
            import gevent
            import gevent.events as gevent_events

            gevent.config.monitor_thread = True
            gevent.config.max_blocking_time = 1.0
            gevent.config.print_blocking_reports = False
            if getattr(WebEngine, "_gevent_monitor_subscribed", False):
                return
            WebEngine._gevent_monitor_subscribed = True
            last_log = [0.0]

            def _on_gevent_event(event: Any) -> None:
                if not isinstance(event, gevent_events.EventLoopBlocked):
                    return
                now = time.monotonic()
                if now - last_log[0] < self._GEVENT_MONITOR_LOG_INTERVAL_SEC:
                    return
                last_log[0] = now
                logger.warning(
                    "WebEngine gevent hub blocked > %.1fs:\n%s",
                    event.blocking_time,
                    "\n".join(str(line) for line in (event.info or [])),
                )

            gevent_events.subscribers.append(_on_gevent_event)
            logger.info("WebEngine gevent blocking monitor enabled")
        except Exception as exc:
            logger.debug("gevent blocking monitor unavailable: %s", exc)

    def _watchdog_loop(self) -> None:
        """Detect a frozen gevent hub and dump thread stacks for diagnosis.

        The gevent heartbeat ticks every ~10s. If it stops advancing, the
        Socket.IO hub thread is blocked (e.g. on a native lock) and OBS sources /
        Stream Deck are effectively dead. We dump every thread's stack once per
        stall so the actual blocking call site is captured in the logs.
        """
        stall_threshold = 45.0  # ~4 missed 10s heartbeats
        poll_interval = 15.0
        dumped = False
        while self.is_running:
            time.sleep(poll_interval)
            if not self.is_running:
                break
            last = self._last_gevent_heartbeat
            if last is None:
                continue
            stalled_for = time.monotonic() - last
            if stalled_for > stall_threshold:
                if not dumped:
                    self._dump_all_thread_stacks(
                        f"WebEngine gevent hub unresponsive for {stalled_for:.0f}s"
                    )
                    dumped = True
            else:
                if dumped:
                    logger.warning(
                        "WebEngine watchdog: gevent hub recovered after stall"
                    )
                dumped = False

    def _dump_all_thread_stacks(self, reason: str) -> None:
        """Write every thread's stack to a freeze-dump file (and the log).

        Uses ``faulthandler`` writing straight to a file descriptor so the dump
        succeeds even if the stall involves the logging lock itself.
        """
        try:
            log_dir = Path(get_data_path("logs"))
            log_dir.mkdir(exist_ok=True)
            dump_path = log_dir / f"freeze_dump_{datetime.now():%Y%m%d_%H%M%S}.txt"
            with open(dump_path, "w", encoding="utf-8") as fh:
                fh.write(
                    f"Thread stack dump ({reason}) at "
                    f"{datetime.now().isoformat()}\n\n"
                )
                faulthandler.dump_traceback(file=fh, all_threads=True)
            logger.error(
                "WebEngine watchdog: %s — wrote thread stack dump to %s",
                reason,
                dump_path,
            )
        except Exception as e:
            logger.error(
                "WebEngine watchdog: failed to write thread dump (%s): %s",
                reason,
                e,
            )

    # --- Auto-recovery (supervisor + restart) --------------------------------

    _RESTART_COOLDOWN_SEC = 30.0
    _SUPERVISOR_POLL_SEC = 15.0
    _FREEZE_RESTART_THRESHOLD_SEC = 60.0
    _MAX_RESTART_ATTEMPTS = 5
    _RESTART_FLAP_WINDOW_SEC = 300.0

    def start_supervisor(self) -> None:
        """Start the native supervisor that keeps the overlay server alive.

        Detects the two failure modes that leave the NiceGUI window working
        while OBS sources, Stream Deck, and alerts go dead: the WebEngine
        thread exiting, and the gevent hub freezing. Both trigger an automatic
        restart attempt.
        """
        if self._supervisor_thread is not None and self._supervisor_thread.is_alive():
            return
        self._supervisor_thread = threading.Thread(
            target=self._supervisor_loop,
            name="WebEngineSupervisor",
            daemon=True,
        )
        self._supervisor_thread.start()
        logger.info("WebEngine supervisor thread started")

    def _supervisor_loop(self) -> None:
        from .shutdown import is_shutdown_in_progress

        # Give the server a moment to bind before judging its health.
        time.sleep(self._SUPERVISOR_POLL_SEC)
        consecutive_probe_failures = 0
        last_round = time.monotonic()
        while True:
            if is_shutdown_in_progress():
                return
            asleep = time.monotonic() - last_round > self._SUPERVISOR_POLL_SEC + self._FREEZE_HEALTH_SEC
            last_round = time.monotonic()
            if asleep:
                # The computer slept: every heartbeat looks old now. Let the server tick first.
                consecutive_probe_failures = 0
                time.sleep(self._SUPERVISOR_POLL_SEC)
                continue
            try:
                if self._foreign_port_wait_active:
                    time.sleep(self._SUPERVISOR_POLL_SEC)
                    continue
                thread_alive = self._thread_alive()
                if self._is_zombie_thread():
                    self.request_restart(
                        "WebEngine thread alive but server is not running (zombie)"
                    )
                elif not thread_alive and not self.is_running:
                    self.request_restart("WebEngine thread is no longer running")
                else:
                    last = self._last_gevent_heartbeat
                    if (
                        self.is_running
                        and last is not None
                        and (time.monotonic() - last) > self._FREEZE_RESTART_THRESHOLD_SEC
                    ):
                        self.request_restart(
                            "WebEngine gevent hub stopped responding "
                            f"({time.monotonic() - last:.0f}s without heartbeat)"
                        )

                # Liveness probe over real HTTP: catches freezes the heartbeat
                # misses (e.g. accept loop wedged while background greenlets
                # still tick). Skipped during restarts and the startup grace.
                if (
                    self.is_running
                    and thread_alive
                    and not self._restart_in_progress
                ):
                    started_at = self._server_started_at
                    in_grace = (
                        started_at is not None
                        and (time.monotonic() - started_at) < self._STARTING_GRACE_SEC
                    )
                    if not in_grace:
                        if self._probe_health_endpoint():
                            consecutive_probe_failures = 0
                            self._forgive_old_restarts()
                        else:
                            consecutive_probe_failures += 1
                            if consecutive_probe_failures >= 2:
                                consecutive_probe_failures = 0
                                self.request_restart(
                                    "WebEngine /api/health unresponsive "
                                    "(2 consecutive probe failures)"
                                )
                else:
                    consecutive_probe_failures = 0
            except Exception as e:
                logger.debug("WebEngine supervisor check failed: %s", e)
            time.sleep(self._SUPERVISOR_POLL_SEC)

    def _forgive_old_restarts(self) -> None:
        """A server that has been fine for a while gets all its restart attempts back."""
        with self._restart_lock:
            if (
                self._restart_attempts
                and not self._restart_in_progress
                and time.monotonic() - self._last_restart_ts > self._RESTART_FLAP_WINDOW_SEC
            ):
                self._restart_attempts = 0
                self._restart_giveup_notified = False

    def _extract_listener_from_wsgi(self, wsgi_server: Any) -> Any:
        if wsgi_server is None:
            return None
        return getattr(wsgi_server, "socket", None) or getattr(
            wsgi_server, "server", None
        )

    def _refresh_cached_listener(self) -> None:
        """Remember the bound listener so we can close it after thread death."""
        try:
            wsgi_server = getattr(self.socketio, "wsgi_server", None)
            listener = self._extract_listener_from_wsgi(wsgi_server)
            if listener is not None:
                with self._listener_cache_lock:
                    self._cached_listener = listener
        except Exception as e:
            logger.debug("WebEngine listener cache refresh failed: %s", e)

    def _close_listener(self) -> None:
        """Close cached and live listeners (safe when is_running is False)."""
        listeners: List[Any] = []
        with self._listener_cache_lock:
            if self._cached_listener is not None:
                listeners.append(self._cached_listener)
        try:
            wsgi_server = getattr(self.socketio, "wsgi_server", None)
            live_listener = self._extract_listener_from_wsgi(wsgi_server)
            if live_listener is not None and live_listener not in listeners:
                listeners.append(live_listener)
        except Exception as e:
            logger.debug("WebEngine listener lookup failed: %s", e)

        closed_any = False
        for listener in listeners:
            if listener is None or not hasattr(listener, "close"):
                continue
            try:
                listener.close()
                closed_any = True
            except Exception as e:
                logger.debug("WebEngine listener close: %s", e)

        if closed_any:
            with self._listener_cache_lock:
                self._cached_listener = None

    def _prune_known_server_threads(self) -> None:
        abandoned = getattr(self, "_abandoned_server_threads", None) or []
        self._known_server_threads = [
            t
            for t in self._known_server_threads
            if t is not None and t.is_alive() and t not in abandoned
        ]
        if abandoned:
            self._abandoned_server_threads = [t for t in abandoned if t.is_alive()]

    def _has_live_abandoned_thread(self) -> bool:
        abandoned = getattr(self, "_abandoned_server_threads", None) or []
        return any(t is not None and t.is_alive() for t in abandoned)

    def _join_known_server_threads(self, join_timeout: float) -> None:
        """Join every WebEngine thread this instance has started.

        A thread that already failed one join has a frozen hub and can't be
        stopped from outside, so it is abandoned instead of being waited on again
        by every later restart.
        """
        abandoned = getattr(self, "_abandoned_server_threads", None)
        if abandoned is None:
            abandoned = self._abandoned_server_threads = []
        threads = list(self._known_server_threads)
        if self.server_thread is not None and self.server_thread not in threads:
            threads.append(self.server_thread)
        for thread in threads:
            if thread is None or not thread.is_alive() or thread in abandoned:
                continue
            thread.join(timeout=join_timeout)
            if thread.is_alive():
                logger.warning(
                    "WebEngine thread %s did not exit within %.0fs; abandoning it",
                    thread.name,
                    join_timeout,
                )
                # Capture where the hub is stuck before it is abandoned: the
                # probe-driven restart fires before the 45s watchdog would.
                self._dump_all_thread_stacks(
                    f"WebEngine thread {thread.name} did not exit within "
                    f"{join_timeout:.0f}s; abandoning it"
                )
                abandoned.append(thread)
        self._prune_known_server_threads()

    def _reset_client_tracking(self) -> None:
        """Forget socket clients of a stopped server.

        Clients of a frozen hub never run their disconnect handlers, so without
        this the connected count only grows across restarts (22 -> 44 -> 68 ...)
        as OBS sources reconnect to the new server.
        """
        try:
            with self._socket_connected_lock:
                self._socket_connected_count = 0
                if getattr(self, "_overlay_hello_routes", None) is not None:
                    self._overlay_hello_routes = {}
            self._reset_overlay_clients()
        except Exception as e:
            logger.debug("WebEngine client tracking reset failed: %s", e)

    def _remember_connections(self) -> Dict[str, Any]:
        """Server options that keep track of open connections, for ``_drop_old_connections``."""
        self._open_connections = connections = set()
        try:
            import geventwebsocket  # noqa: F401  (brings its own handler)

            return {}
        except ImportError:
            pass
        from gevent.pywsgi import WSGIHandler

        class TrackedHandler(WSGIHandler):
            def handle(self) -> None:
                sock = self.socket
                connections.add(sock)
                try:
                    super().handle()
                finally:
                    connections.discard(sock)

        return {"handler_class": TrackedHandler}

    def _drop_old_connections(self) -> None:
        """Hang up on the clients of an earlier run, so they connect to this one.

        Their greenlets died with the old thread but the sockets stay open: an overlay would wait
        for its ping to time out (85 s) before it connects again, and Socket.IO would go on
        queueing every event for it.
        """
        frozen = self._has_live_abandoned_thread()
        for sock in list(getattr(self, "_open_connections", ()) or ()):
            raw = getattr(sock, "_sock", sock)  # the plain socket: gevent's belongs to the old hub
            try:
                raw.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # already gone
            if not frozen:
                try:
                    raw.close()
                except OSError:
                    pass
        server = self.socketio.server
        server.eio.sockets = {}
        server.eio.start_service_task = True  # its ping check ended with the old hub
        server.environ.clear()
        server._binary_packet.clear()
        manager = server.manager
        manager.rooms, manager.eio_to_sid, manager.callbacks, manager.pending_disconnect = {}, {}, {}, {}
        with self._preview_sessions_lock:
            self._preview_iframe_sids.clear()
            self._preview_iframe_tokens.clear()
        self._reset_client_tracking()

    def ready_for_alerts(self) -> bool:
        """False while the overlay server is down or its overlays haven't had time to come back."""
        started = self._server_started_at
        if not self.is_running or started is None:
            return False
        return self._get_socket_connected_count() > 0 or time.monotonic() - started > _OVERLAY_RETURN_SEC

    def _port_held_by_this_process(self) -> bool:
        """True when netstat/lsof says this very process owns the port listener."""
        try:
            return self._extract_listening_pid() == os.getpid()
        except Exception:
            return False

    def _wait_for_port_free(self, timeout: float = 20.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self._port_is_open():
                return True
            time.sleep(0.25)
        return not self._port_is_open()

    def _is_healthy(self) -> bool:
        return (
            self.is_running
            and self._thread_alive()
            and self._probe_health_endpoint()
        )

    def force_stop(self, join_timeout: Optional[float] = None) -> None:
        """Public entry for shutdown and zombie recovery."""
        self._aggressive_stop(join_timeout=join_timeout)

    def _aggressive_stop(self, join_timeout: Optional[float] = None) -> None:
        """Best-effort stop when the gevent hub may be frozen or holding the port."""
        join_timeout = (
            self._RESTART_THREAD_JOIN_SEC if join_timeout is None else join_timeout
        )
        try:
            self.stop()
        except Exception as e:
            logger.warning("WebEngine aggressive stop: stop() failed: %s", e)

        self._close_listener()
        try:
            self.socketio.stop()
        except Exception as e:
            logger.debug("WebEngine aggressive stop: socketio.stop: %s", e)

        self._join_known_server_threads(join_timeout)
        if self._port_is_open():
            self._log_port_holder_hint()

    def _extract_listening_pid(self) -> Optional[int]:
        """Best-effort PID listening on our overlay port (lsof on macOS, which needs root for psutil)."""
        try:
            if sys.platform != "darwin":
                import psutil

                for conn in psutil.net_connections(kind="tcp"):
                    if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == self.port and conn.pid:
                        return conn.pid
            else:
                out = subprocess.run(
                    ["lsof", "-nP", "-t", f"-iTCP:{self.port}", "-sTCP:LISTEN"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                for line in out.stdout.splitlines():
                    if line.strip():
                        return int(line.strip())
        except Exception as e:
            # Warning (not debug): a silent None here previously hid why the
            # stale-port terminate step was skipped during failed restarts.
            logger.warning("Could not extract port %s holder PID: %s", self.port, e)
        return None

    def _is_own_overlay_pid(self, pid: int) -> bool:
        """Allow terminate only for this process or a leftover Mycelian overlay.

        Never treat macOS Control Center / AirPlay (ControlCe) or other foreign
        apps as safe to kill — even if they hold port 5000. A /api/health answer
        is not proof either: it may come from another, healthy Mycelian
        instance, which must never be killed by this one.
        """
        if pid == os.getpid():
            return True
        cmdline = _process_cmdline(pid)
        if _cmdline_looks_like_mycelian(cmdline):
            return True
        return False

    def _try_terminate_stale_port_holder(
        self, *, allow_other_process: bool = False
    ) -> bool:
        """Terminate a leftover Mycelian process still holding our port after stop.

        Foreign holders (e.g. macOS AirPlay Receiver / ControlCe) are never killed.
        Another Mycelian process is only killed when *allow_other_process* is set,
        which only startup does (this process then holds the single-instance
        lock, so any other Mycelian on the port is a stale leftover). During
        runtime restarts another Mycelian on the port is a live instance.
        """
        pid = self._extract_listening_pid()
        if pid is None:
            logger.warning(
                "Port %s is in use but the holding PID could not be identified; "
                "skipping stale-holder termination",
                self.port,
            )
            return False
        if pid == os.getpid():
            logger.warning(
                "Port %s held by current process (zombie_in_process); "
                "attempting in-process listener release",
                self.port,
            )
            self._close_listener()
            self._join_known_server_threads(join_timeout=5.0)
            return not self._port_is_open()
        if not allow_other_process:
            logger.warning(
                "Port %s held by another process %s; not terminating it during "
                "a restart",
                self.port,
                pid,
            )
            return False
        if not self._is_own_overlay_pid(pid):
            logger.warning(
                "Port %s held by foreign process %s; will not terminate it",
                self.port,
                pid,
            )
            self._log_port_holder_hint()
            return False
        logger.warning(
            "Attempting to terminate stale Mycelian process %s holding port %s",
            pid,
            self.port,
        )
        try:
            if sys.platform == "win32":
                taskkill_kwargs: dict = {
                    "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
                }
                startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
                if startupinfo_cls is not None:
                    startupinfo = startupinfo_cls()
                    startupinfo.dwFlags |= getattr(
                        subprocess, "STARTF_USESHOWWINDOW", 0
                    )
                    startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
                    taskkill_kwargs["startupinfo"] = startupinfo
                result = subprocess.run(
                    # /T: also end the stale instance's children (webview, tray).
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                    **taskkill_kwargs,
                )
                if result.returncode == 0:
                    logger.warning(
                        "Terminated stale process %s holding port %s", pid, self.port
                    )
                    return True
                logger.warning(
                    "taskkill failed for PID %s (rc=%s): %s",
                    pid,
                    result.returncode,
                    (result.stderr or result.stdout or "").strip(),
                )
            else:
                import signal as _signal

                os.kill(pid, _signal.SIGTERM)
                logger.warning(
                    "Sent SIGTERM to stale process %s holding port %s", pid, self.port
                )
                return True
        except Exception as e:
            logger.warning("Could not terminate stale port holder PID %s: %s", pid, e)
        return False

    def _notify_port_conflict(self, context: str) -> None:
        try:
            from .notification_engine import notify_critical

            if sys.platform == "darwin":
                hint = (
                    "Turn off AirPlay Receiver in System Settings → General → AirDrop & Handoff, "
                    "or quit the app using that port. Mycelian starts the overlay server as soon as it's free."
                )
            else:
                hint = (
                    f"Quit the other app using port {self.port}. Mycelian starts the overlay "
                    "server as soon as the port is free."
                )
            notify_critical(
                "OBS browser sources, alerts and Stream Deck won't work until the port is free.",
                source="overlay_server",
                title=f"Another app is using port {self.port}",
                hint=hint,
                details=f"Overlay server could not bind {self.host}:{self.port} ({context})",
                dedupe_key="web_engine:port_conflict",
                dedupe_cooldown_sec=1800.0,
            )
        except Exception as e:
            logger.debug("WebEngine port conflict notification failed: %s", e)

    def prepare_port_for_startup(self) -> None:
        """Release a stale Mycelian listener before the first WebEngine bind."""
        if not self._port_is_open():
            return

        # A hung earlier Mycelian (e.g. one whose window died while its overlay
        # hub was frozen) holds the port but no longer answers /api/health, so
        # identify it by PID/command line as well, not only by health.
        holder_pid = self._extract_listening_pid()
        leftover_mycelian = (
            holder_pid is not None
            and holder_pid != os.getpid()
            and _cmdline_looks_like_mycelian(_process_cmdline(holder_pid))
        )
        if leftover_mycelian or self._probe_health_endpoint():
            logger.warning(
                "Port %s is held by a leftover Mycelian process (pid=%s) before "
                "startup; attempting release",
                self.port,
                holder_pid,
            )
            self._try_terminate_stale_port_holder(allow_other_process=True)
            for delay in (0.5, 1.0, 2.0, 4.0):
                if not self._port_is_open():
                    return
                time.sleep(delay)
        else:
            self._log_port_holder_hint()
            logger.warning(
                "Port %s is in use by another application (not Mycelian). "
                "The overlay server may fail to bind. On macOS, disable AirPlay "
                "Receiver in System Settings → General → AirDrop & Handoff.",
                self.port,
            )
            return

        if self._port_is_open():
            self._log_port_holder_hint()
            logger.error(
                "Port %s still in use after startup release attempts",
                self.port,
            )

    def _prepare_port_for_restart(self) -> None:
        """Release or validate port 5000 before binding a new server thread.

        Only aggressive-stop / terminate when Mycelian's own /api/health is
        still serving. Foreign holders are left alone; the wait/retry path
        binds once the port is free.
        """
        if not self._port_is_open():
            return
        if self._probe_health_endpoint():
            logger.warning(
                "Port %s still serves /api/health; attempting aggressive stop",
                self.port,
            )
            self._aggressive_stop()
            if self._port_is_open():
                self._try_terminate_stale_port_holder()
            self._wait_for_port_free(timeout=8.0)
            return

        self._log_port_holder_hint()
        logger.warning(
            "Port %s is open but health probe failed; not terminating foreign holder. "
            "On macOS, disable AirPlay Receiver if Control Center holds the port.",
            self.port,
        )

    def _schedule_foreign_port_wait(self) -> None:
        """Background wait until port 5000 is free, then bind (no restart budget)."""
        from .shutdown import is_shutdown_in_progress

        if is_shutdown_in_progress():
            return
        with self._restart_lock:
            if self._foreign_port_wait_active:
                return
            self._foreign_port_wait_active = True
        self._notify_port_conflict("foreign-holder")
        threading.Thread(
            target=self._foreign_port_wait_loop,
            name="WebEnginePortWait",
            daemon=True,
        ).start()

    def _foreign_port_wait_loop(self) -> None:
        """Poll until a foreign holder releases port 5000, then start the overlay."""
        from .shutdown import is_shutdown_in_progress

        try:
            logger.warning(
                "WebEngine waiting for port %s to become free (foreign holder); "
                "overlay will start automatically when available",
                self.port,
            )
            while not is_shutdown_in_progress():
                if self._is_healthy():
                    return
                if not self._port_is_open():
                    try:
                        self._start_server_thread()
                    except Exception as e:
                        logger.warning(
                            "WebEngine port-wait bind failed: %s", e, exc_info=True
                        )
                        time.sleep(_FOREIGN_PORT_WAIT_POLL_SEC)
                        continue
                    recovery_deadline = time.monotonic() + _FOREIGN_PORT_RECOVERY_SEC
                    while time.monotonic() < recovery_deadline:
                        if is_shutdown_in_progress():
                            return
                        time.sleep(1.0)
                        if self._is_healthy():
                            logger.warning(
                                "WebEngine bound to port %s after foreign holder released it",
                                self.port,
                            )
                            with self._restart_lock:
                                self._restart_attempts = 0
                                self._restart_giveup_notified = False
                            self._last_run_error = None
                            return
                    logger.warning(
                        "WebEngine port-wait: bind attempted but health not confirmed; "
                        "will keep waiting"
                    )
                time.sleep(_FOREIGN_PORT_WAIT_POLL_SEC)
        finally:
            with self._restart_lock:
                self._foreign_port_wait_active = False

    def _release_own_listener_or_give_up(self) -> Optional[bool]:
        """Handle the port still being held by *this* process after a stop.

        Returns None when another process (or nobody) holds the port, True when
        our own stale listener was released, and False when it could not be:
        a frozen hub's listener can't be freed from outside, so further restarts
        are pointless and the user is told to restart Mycelian. Without this the
        app called its own frozen listener a "foreign holder" and waited forever.
        """
        if not self._port_is_open() or not self._port_held_by_this_process():
            return None
        if self._try_terminate_stale_port_holder() and not self._port_is_open():
            return True
        logger.error(
            "WebEngine restart: port %s is still held by this process's frozen "
            "overlay server; Mycelian must be restarted to recover",
            self.port,
        )
        self._last_run_error = (
            f"port {self.port} held by this process's frozen overlay server"
        )
        with self._restart_lock:
            self._restart_attempts = self._MAX_RESTART_ATTEMPTS
            notify = not self._restart_giveup_notified
            self._restart_giveup_notified = True
        if notify:
            self._notify_restart_giveup()
        return False

    def _do_restart(self, reason: str, attempt: int) -> None:
        logger.error("WebEngine auto-restart (attempt %s): %s", attempt, reason)
        self._restart_in_progress = True
        try:
            self._aggressive_stop()

            # Re-arm the lazily-started gevent workers so they restart when a
            # client (e.g. an OBS browser source) reconnects.
            with self._heartbeat_lock:
                self._heartbeat_task_started = False
            with self._startup_client_sync_lock:
                self._startup_client_sync_started = False
            self._startup_overlay_recovery_sent = False
            with self._template_control_emit_worker_lock:
                self._template_control_emit_worker_started = False
            self._last_gevent_heartbeat = None
            self._server_started_at = None
            self._reset_client_tracking()

            self._prepare_port_for_restart()
            if self._release_own_listener_or_give_up() is False:
                return

            # Foreign holder still on the port: do not burn remaining restart
            # attempts; hand off to the wait/retry loop instead.
            if self._port_is_open() and not self._probe_health_endpoint():
                logger.error(
                    "WebEngine restart: port %s held by foreign process; "
                    "switching to wait/retry (not counting toward restart limit)",
                    self.port,
                )
                self._last_run_error = f"port {self.port} held by foreign process"
                with self._restart_lock:
                    # Refund this attempt — foreign holders are not our failure.
                    self._restart_attempts = max(0, self._restart_attempts - 1)
                self._schedule_foreign_port_wait()
                return

            bind_backoff = min(2.0 ** (attempt - 1), 8.0)
            if self._port_is_open():
                logger.warning(
                    "WebEngine restart: port %s still in use; backing off %.1fs",
                    self.port,
                    bind_backoff,
                )
                time.sleep(bind_backoff)
                self._prepare_port_for_restart()
                if self._release_own_listener_or_give_up() is False:
                    return

            if self._port_is_open() and not self._probe_health_endpoint():
                logger.error(
                    "WebEngine restart: port %s still held by foreign process; "
                    "switching to wait/retry",
                    self.port,
                )
                self._last_run_error = f"port {self.port} held by foreign process"
                with self._restart_lock:
                    self._restart_attempts = max(0, self._restart_attempts - 1)
                self._schedule_foreign_port_wait()
                return

            if self._port_is_open():
                logger.error(
                    "WebEngine restart: port %s still in use after cleanup; "
                    "skipping bind",
                    self.port,
                )
                self._last_run_error = f"port {self.port} still in use"
            else:
                try:
                    self._start_server_thread()
                except Exception as e:
                    logger.error("WebEngine restart: failed to start new thread: %s", e)
                    self._last_run_error = str(e)
                    if _is_addr_in_use(e):
                        with self._restart_lock:
                            self._restart_attempts = max(
                                0, self._restart_attempts - 1
                            )
                        self._schedule_foreign_port_wait()
                        return

            # Poll for recovery instead of a single fixed-delay probe: on slow
            # machines the server can need >3s to serve /api/health, and a
            # false "did not recover" both notifies the user needlessly and
            # misreads our own new listener as a port conflict.
            recovered = False
            recovery_deadline = time.monotonic() + 15.0
            while time.monotonic() < recovery_deadline:
                time.sleep(1.0)
                if self._is_healthy():
                    recovered = True
                    break
            if recovered:
                logger.warning("WebEngine auto-restart succeeded (attempt %s)", attempt)
                with self._restart_lock:
                    now = time.monotonic()
                    flapping = (
                        self._last_restart_success_ts > 0
                        and now - self._last_restart_success_ts
                        < self._RESTART_FLAP_WINDOW_SEC
                    )
                    self._last_restart_success_ts = now
                    if not flapping:
                        self._restart_attempts = 0
                        self._restart_giveup_notified = False
                if flapping:
                    logger.warning(
                        "WebEngine restarted again within %.0fs of the last restart; "
                        "keeping attempt count %s of %s",
                        self._RESTART_FLAP_WINDOW_SEC,
                        attempt,
                        self._MAX_RESTART_ATTEMPTS,
                    )
                self._last_run_error = None
            else:
                logger.error(
                    "WebEngine auto-restart did not recover (attempt %s)", attempt
                )
                if self._release_own_listener_or_give_up() is False:
                    return
                if self._port_is_open() and not self._probe_health_endpoint():
                    self._log_port_holder_hint()
                    with self._restart_lock:
                        self._restart_attempts = max(0, self._restart_attempts - 1)
                    self._schedule_foreign_port_wait()
                    return
                if self._port_is_open():
                    self._log_port_holder_hint()
                    self._notify_port_conflict("auto-restart")
                with self._restart_lock:
                    give_up = self._restart_attempts >= self._MAX_RESTART_ATTEMPTS
                if give_up and not self._restart_giveup_notified:
                    self._restart_giveup_notified = True
                    self._notify_restart_giveup()
        finally:
            self._restart_in_progress = False

    def request_restart(self, reason: str) -> None:
        """Schedule a best-effort server restart (cooldown- and limit-gated)."""
        from .shutdown import is_shutdown_in_progress

        if is_shutdown_in_progress():
            return
        with self._restart_lock:
            if self._restart_in_progress:
                return
            now = time.monotonic()
            if now - self._last_restart_ts < self._RESTART_COOLDOWN_SEC:
                return
            if self._restart_attempts >= self._MAX_RESTART_ATTEMPTS:
                if not self._restart_giveup_notified:
                    self._restart_giveup_notified = True
                    self._notify_restart_giveup()
                return
            if self._has_live_abandoned_thread():
                # A hub that never stopped is still blocked in a native call and
                # shares this SocketIO object and the app's locks with any new
                # server, so a replacement that froze too can't be fixed by
                # restarting again in-process.
                logger.error(
                    "WebEngine: a previous overlay server thread is still frozen and "
                    "its replacement stopped responding too (%s); not restarting "
                    "again — Mycelian must be restarted",
                    reason,
                )
                self._last_run_error = (
                    "overlay server froze again after an automatic restart"
                )
                self._restart_attempts = self._MAX_RESTART_ATTEMPTS
                if not self._restart_giveup_notified:
                    self._restart_giveup_notified = True
                    self._notify_restart_giveup()
                return
            self._last_restart_ts = now
            self._restart_attempts += 1
            attempt = self._restart_attempts
        threading.Thread(
            target=self._do_restart,
            args=(reason, attempt),
            name="WebEngineRestart",
            daemon=True,
        ).start()

    def _start_server_thread(self) -> None:
        global web_engine_instance
        if self._port_is_open():
            raise OSError(
                f"Refusing to start WebEngine: port {self.host}:{self.port} is in use"
            )
        thread = threading.Thread(target=self.run, name="WebEngine", daemon=True)
        self.server_thread = thread
        self._prune_known_server_threads()
        self._known_server_threads.append(thread)
        thread.start()
        web_engine_instance = self

    def _notify_restart_giveup(self) -> None:
        # Restarts and recoveries are announced by the status poller
        # (service_alerts). Giving up is not: say it once, sharing the poller's
        # "problem" key so its "Overlay server crashed" notice updates this entry.
        try:
            from .notification_engine import notify

            notify(
                "Mycelian tried to restart it several times. OBS browser sources, "
                "alerts and Stream Deck stay down until Mycelian restarts.",
                type="error",
                source="overlay_server",
                title="The overlay server stopped",
                hint="Quit and reopen Mycelian.",
                details=f"Last error: {self._last_run_error}" if self._last_run_error else None,
                dedupe_key="svc:webengine:problem",
                dedupe_cooldown_sec=600.0,
            )
        except Exception as e:
            logger.debug("WebEngine give-up notification failed: %s", e)

    def _register_game_tracker_routes(self):
        """Games Tracker: library, edits, sync, cached covers and the export image."""
        from .game_tracker.models import PLATFORMS as platforms

        def _service():
            from .game_tracker.service import get_service

            return get_service()

        def _bad(message: str, status: int = 400):
            return {"error": message}, status

        @self.app.route("/api/game-tracker/games")
        def game_tracker_games():
            try:
                platform = (request.args.get("platform") or "").strip().lower()
                if platform and platform not in platforms:
                    return _bad("platform must be psn, steam or retro")
                q = (request.args.get("q") or "").strip().lower()
                sort = (request.args.get("sort") or "recent").strip().lower()
                include_hidden = (request.args.get("include_hidden") or "").strip().lower() in ("1", "true", "yes")
                # SQLite reads (games, goals, speedruns) run off the hub (WE-41).
                return {"games": self._run_off_hub(_games_rows, platform, q, sort, include_hidden)}
            except Exception as e:
                logger.error("game tracker games: %s", e, exc_info=True)
                return _bad("Couldn't read the games library", 500)

        def _games_rows(platform: str, q: str, sort: str, include_hidden: bool) -> list:
            games = _service().store.list_games(platform or None)
            if not include_hidden:
                games = [g for g in games if not g.hidden]
            if q:
                games = [g for g in games if q in g.display_title.lower()]
            if sort == "name":
                games.sort(key=lambda g: g.display_title.lower())
            elif sort == "progress":
                games.sort(key=lambda g: (-g.progress, -g.last_played))
            else:
                games.sort(key=lambda g: -g.last_played)
            from .game_tracker.speedrun import speedruns_public

            goals = _service().goals_by_game()
            runs = _service().speedruns_by_game()
            rows = []
            for g in games:
                row = g.public()
                mine = goals.get(g.key) or []
                row["key"] = g.key
                row["goals_total"] = len(mine)
                row["goals_done"] = sum(1 for x in mine if x.completed_at)
                row["speedruns"] = speedruns_public(runs.get(g.key, []))
                rows.append(row)
            return rows

        @self.app.route("/api/game-tracker/backlog")
        def game_tracker_backlog():
            """Every game with goals, with its goals (open sets first, then the furthest along)."""
            try:
                include_hidden = (request.args.get("include_hidden") or "").strip().lower() in ("1", "true", "yes")
                return {"games": self._run_off_hub(functools.partial(_service().backlog, include_hidden=include_hidden))}
            except Exception as e:
                logger.error("game tracker backlog: %s", e, exc_info=True)
                return _bad("Couldn't read the backlog", 500)

        @self.app.route("/api/game-tracker/summary")
        def game_tracker_summary():
            try:
                svc = _service()
                return self._run_off_hub(lambda: {"summary": svc.summary(), "status": svc.status()})
            except Exception as e:
                logger.error("game tracker summary: %s", e, exc_info=True)
                return _bad("Couldn't read the games library", 500)

        @self.app.route("/api/game-tracker/games/<platform>/<game_id>", methods=["GET", "PATCH", "DELETE"])
        def game_tracker_game(platform: str, game_id: str):
            platform = (platform or "").lower()
            if platform not in platforms:
                return _bad("platform must be psn, steam or retro")
            method = request.method
            payload = request.get_json(silent=True) if method == "PATCH" else None
            try:
                return self._run_off_hub(_game_request, method, platform, game_id, payload)
            except Exception as e:
                logger.error("game tracker game %s/%s: %s", platform, game_id, e, exc_info=True)
                return _bad("Couldn't read the game", 500)

        def _game_request(method: str, platform: str, game_id: str, payload: Any):
            svc = _service()
            if method == "DELETE":
                if not svc.remove_game(platform, game_id):
                    return _bad("Unknown game", 404)
                return {"ok": True}
            if method == "PATCH":
                if not isinstance(payload, dict):
                    return _bad("Send a JSON object")
                if svc.store.get_game(platform, game_id) is None:
                    return _bad("Unknown game", 404)
                changes = {}
                if "title" in payload:
                    changes["title"] = str(payload.get("title") or "")
                if "hidden" in payload:
                    changes["hidden"] = bool(payload.get("hidden"))
                if platform == "psn":
                    if "np_title_id" in payload:
                        changes["np_title_id"] = str(payload.get("np_title_id") or "")
                    if "np_communication_id" in payload:
                        changes["np_communication_id"] = str(payload.get("np_communication_id") or "")
                game, error = svc.update_game(platform, game_id, **changes)
                if error or game is None:
                    return _bad(error or "Couldn't save the game")
                return {"game": game.public()}
            game = svc.store.get_game(platform, game_id)
            if game is None:
                return _bad("Unknown game", 404)
            unlocks = svc.store.recent_events(10, platform=platform, game_id=game.game_id, kinds=("unlock",))
            payload = svc.game_payload_for(game.key) or {}
            return {"game": game.public(), "goals": payload.get("goals", []),
                    "recent_unlocks": [e.fields_for_events() for e in unlocks]}

        @self.app.route("/api/game-tracker/games/psn/<game_id>/resolve", methods=["POST"])
        def game_tracker_resolve(game_id: str):
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or not str(payload.get("np_title_id") or "").strip():
                return _bad("Send np_title_id")
            try:
                return self._run_off_hub(_resolve, game_id, str(payload["np_title_id"]).strip().upper())
            except Exception as e:
                logger.error("game tracker resolve %s: %s", game_id, e, exc_info=True)
                return _bad("Couldn't resolve the NPWR ID", 500)

        def _resolve(game_id: str, np_title_id: str):
            """Blocking PSN lookup: runs on a worker thread, never on the hub (WE-41)."""
            svc = _service()
            if svc.store.get_game("psn", game_id) is None:
                return _bad("Unknown game", 404)
            npwr = svc.resolve_npwr(np_title_id)
            if not npwr:
                return _bad("PlayStation didn't return an NPWR ID for that title ID", 404)
            game, error = svc.update_game("psn", game_id, np_title_id=np_title_id, np_communication_id=npwr)
            if error or game is None:
                return _bad(error or "Couldn't save the game")
            return {"game": game.public(), "np_communication_id": npwr}

        @self.app.route("/api/game-tracker/sync", methods=["POST"])
        def game_tracker_sync():
            payload = _json_object()
            platform = str(payload.get("platform") or "").strip().lower() if isinstance(payload, dict) else ""
            if platform and platform not in platforms:
                return _bad("platform must be psn, steam or retro")
            _service().sync_now(platform or None)
            return {"ok": True, "platform": platform or "all"}, 202

        @self.app.route("/api/game-tracker/cover/<platform>/<game_id>.jpg")
        def game_tracker_cover(platform: str, game_id: str):
            platform = (platform or "").lower()
            if platform not in platforms:
                return make_response(b"", 404)
            try:
                from .game_tracker.covers import cover_bytes

                data = cover_bytes(platform, game_id)
            except Exception as e:
                logger.debug("game tracker cover %s/%s: %s", platform, game_id, e)
                data = None
            if not data:
                return make_response(b"", 404)
            resp = make_response(data)
            resp.headers["Content-Type"] = "image/jpeg"
            resp.headers["Cache-Control"] = "public, max-age=86400"
            return resp

        @self.app.route("/api/game-tracker/export.png")
        def game_tracker_export():
            try:
                import io

                from .game_tracker.export import ExportOptions, render_games_image

                svc = _service()
                raw = dict(svc.settings.export or {})
                args = request.args
                for key in ("template", "layout", "platform", "period", "title"):
                    if args.get(key) is not None:
                        raw[key] = args.get(key)
                if args.get("game") is not None:
                    raw["game_key"] = args.get("game")

                def _png() -> Optional[bytes]:
                    # PIL drawing and PNG encoding: CPU work, off the hub (WE-41).
                    image = render_games_image(ExportOptions.from_dict(raw), store=svc.store)
                    if image is None:
                        return None
                    buf = io.BytesIO()
                    image.convert("RGB").save(buf, "PNG")
                    return buf.getvalue()

                data = self._run_off_hub(_png)
                if data is None:
                    return make_response(b"", 404)
                resp = make_response(data)
                resp.headers["Content-Type"] = "image/png"
                resp.headers["Cache-Control"] = "no-store"
                return resp
            except Exception as e:
                logger.error("game tracker export: %s", e, exc_info=True)
                return _bad("Couldn't draw the image", 500)

        @self.app.route("/api/game-tracker/export.xlsx")
        def game_tracker_export_xlsx():
            try:
                from .game_tracker.spreadsheet import XLSX_MIME, SpreadsheetOptions, export_filename, workbook_bytes

                svc = _service()
                raw = dict((svc.settings.export or {}).get("spreadsheet") or {})
                args = request.args
                if args.get("platform") is not None:
                    raw["platform"] = args.get("platform")
                for key in ("include_hidden", "include_history"):
                    if args.get(key) is not None:
                        raw[key] = str(args.get(key)).strip().lower() in ("1", "true", "yes", "on")
                options = SpreadsheetOptions.from_dict(raw)
                data = self._run_off_hub(workbook_bytes, svc.store, options)
                if data is None:
                    return make_response(b"", 404)
                resp = make_response(data)
                resp.headers["Content-Type"] = XLSX_MIME
                resp.headers["Content-Disposition"] = f'attachment; filename="{export_filename(options)}"'
                resp.headers["Cache-Control"] = "no-store"
                return resp
            except Exception as e:
                logger.error("game tracker spreadsheet export: %s", e, exc_info=True)
                return _bad("Couldn't build the spreadsheet", 500)

    def register_routes(self):
        """Register dynamic routes based on HTML templates in the template directory"""
        logger.debug("Registering template routes...")

        # Get current HTML files in template directory
        current_templates = set()
        if os.path.exists(self.template_dir):
            html_files = glob.glob(os.path.join(self.template_dir, "*.html"))
            current_templates = {
                os.path.basename(f).replace(".html", "") for f in html_files
            }
            logger.debug(
                "Found %s HTML templates: %s", len(current_templates), sorted(current_templates)
            )
        else:
            logger.warning(f"Template directory {self.template_dir} not found.")
            return

        # Find templates to add and remove
        templates_to_add = current_templates - self._registered_template_routes
        templates_to_remove = self._registered_template_routes - current_templates

        if templates_to_remove:
            logger.info(f"Templates removed: {sorted(templates_to_remove)}")
            # Note: Flask doesn't support dynamic route removal,
            # but we track this for logging and potential future use

        if templates_to_add:
            logger.info(f"Adding new templates: {sorted(templates_to_add)}")

        # Register routes for new templates
        for template_name in templates_to_add:
            self._register_template_route(template_name)

        # Update our tracking set
        self._registered_template_routes = current_templates

        logger.debug(
            "Template route registration complete. Total routes: %s", len(self._registered_template_routes)
        )

    def _note_overlay_page_response(self, response) -> None:
        """Record overlay pages OBS loads (not previews or pages inside a container)."""
        try:
            path = request.path or "/"
            if (
                request.method != "GET"
                or response.status_code != 200
                or path.count("/") != 1
                or "OBS/" not in (request.headers.get("User-Agent") or "")
                or request.args.get("__preview_token")
                or request.args.get("mycelian_pretend") == "1"
                or request.args.get("mycelian_embed") == "1"
            ):
                return
            from .obs_browser_source_match import overlay_template_route_from_path

            route = overlay_template_route_from_path(path)
            if route:
                self.note_overlay_served(route, request.headers.get("User-Agent"))
        except Exception as exc:
            logger.debug("Overlay page note skipped: %s", exc)

    def overlay_source_routes(self):
        """Template routes plus enabled container routes, for OBS matching."""
        routes = set(self._registered_template_routes)
        try:
            from .spore_studio.containers import list_enabled_routes

            routes.update(list_enabled_routes())
        except Exception as exc:
            logger.debug("Container route list skipped: %s", exc)
        return sorted(routes)

    def register_container_routes(self):
        """Register exact routes for containers that already exist on disk."""
        if not hasattr(self, "_registered_container_routes"):
            self._registered_container_routes = set()
        try:
            from .spore_studio.containers import list_enabled_routes
        except Exception as exc:
            logger.debug("Container route registration skipped: %s", exc)
            return
        for route in list_enabled_routes():
            if route in self._registered_template_routes:
                logger.warning(
                    "Container route /%s matches a template and was not registered",
                    route,
                )
                continue
            if route in self._registered_container_routes:
                continue
            self._register_container_route(route)

    def _register_container_route(self, route):
        try:
            self._route_counter += 1
            endpoint_name = f"container_{route}_{self._route_counter}"

            def handler(container_route=route):
                response = self._container_shell_response(container_route)
                if response is None:
                    # The container was deleted or renamed; a template may use the name now.
                    fallback = getattr(self, "_template_fallback", None)
                    if fallback is not None:
                        return fallback(container_route)
                    return ("Not found", 404)
                return response

            self.app.add_url_rule(
                f"/{route}", endpoint_name, handler, methods=["GET"]
            )
            self._registered_container_routes.add(route)
            logger.debug("Registered container route /%s", route)
        except AssertionError as exc:
            logger.debug(
                "Skipping explicit container route /%s (post-startup); "
                "fallback route will serve it: %s",
                route,
                exc,
            )
        except Exception as exc:
            logger.error(
                "Error registering container route /%s: %s", route, exc, exc_info=True
            )

    def _send_scene_boxes(self, sid: str, route: str) -> None:
        """A scene page (re)connected: which boxes show now, in case it missed a connector's change."""
        if route in self._registered_template_routes:
            return
        from .spore_studio import scene_live
        from .spore_studio.containers import load_container

        model = load_container(route)
        if model is not None:
            self.safe_emit(scene_live.EVENT, scene_live.payload(model), to=sid)

    def _container_shell_response(self, route):
        """The page of a container, empty while it is switched off. None when there is no such container."""
        try:
            from .spore_studio import scene_live
            from .spore_studio.containers import load_container, render_off_shell, render_shell
        except Exception as exc:
            logger.debug("Container shell import failed: %s", exc)
            return None
        model = load_container(route)
        if not model:
            return None
        revs = self.overlay_revisions(route)
        try:
            if model.get("enabled", True):
                html = render_shell(model, live=scene_live.overrides(model.get("route") or route))
            else:
                # Switched off: an empty page that comes back by itself when it is on again.
                html = render_off_shell()
            html = inject_overlay_revision(html, revs)
        except Exception as exc:
            logger.error("Container shell render failed for %s: %s", route, exc)
            return (f"Error loading scene /{route}: {exc}", 500)
        response = make_response(html)
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        response.headers["Cache-Control"] = "no-store"
        return response

    def _notify_template_render_failed(
        self, template: str, exc: BaseException, *, preview: bool = False
    ) -> None:
        """An overlay page failed to render, so OBS shows an error page instead.

        Runs per request (OBS retries), so one notice per template per 30 minutes.
        Editor previews are skipped: Spore Studio shows its own preview errors.
        """
        if preview:
            return
        try:
            from .notification_engine import (
                nav_source_template,
                nav_spore_template,
                notify,
            )

            name = str(template)
            sidecar = os.path.join(self.template_dir, "_spore", f"{name}.spore.json")
            if os.path.isfile(sidecar):
                hint = ("Open it in Spore Studio, fix or remove the widget that changed last, and "
                        "save. Then refresh the browser source in OBS.")
                actions = nav_spore_template(name)
            else:
                hint = ("Check the template's HTML for errors (the details show the line), "
                        "then refresh the browser source in OBS.")
                actions = nav_source_template(name)
            notify(
                "OBS shows an error page instead of this overlay.",
                type="error",
                source="overlay_server",
                title=f"Overlay “{name}” failed to load",
                hint=hint,
                details=f"{name}.html: {type(exc).__name__}: {exc}",
                dedupe_key=f"overlay:render:{name}",
                dedupe_cooldown_sec=1800.0,
                actions=actions,
            )
        except Exception:
            logger.debug("Template render notice failed for %s", template, exc_info=True)

    def _register_template_route(self, template_name):
        """Register a single template route"""
        try:
            route_path = f"/{template_name}"
            # Create unique endpoint name using counter to avoid conflicts
            self._route_counter += 1
            endpoint_name = f"route_{template_name}_{self._route_counter}"

            logger.debug(
                "Registering route: %s -> %s.html (endpoint: %s)", route_path, template_name, endpoint_name
            )

            # Create assets folder for this template if it doesn't exist
            self._create_template_assets_folder(template_name)

            def create_route_handler(template):
                engine_self = self

                def route_handler():
                    logger.debug("Serving template %s", template)
                    if not os.path.isfile(
                        os.path.join(engine_self.template_dir, f"{template}.html")
                    ):
                        # Deleted since startup; a container may use the name now.
                        fallback = getattr(engine_self, "_template_fallback", None)
                        if fallback is not None:
                            return fallback(template)
                    return engine_self._serve_overlay_page(template)

                return route_handler

            # Register the route with Flask
            route_handler = create_route_handler(template_name)
            self.app.add_url_rule(
                route_path, endpoint_name, route_handler, methods=["GET"]
            )

            logger.debug("Successfully registered route for template: %s", template_name)

        except AssertionError as e:
            # Flask 3.x forbids add_url_rule after the first request. The
            # template fallback registered in __init__ handles runtime-
            # created templates instead; downgrade this from error to
            # debug so the log isn't spammed on every save.
            logger.debug(
                "Skipping explicit route for template %s (post-startup); "
                "fallback route will serve it: %s",
                template_name,
                e,
            )
        except Exception as e:
            logger.error(
                f"Error registering route for template {template_name}: {str(e)}",
                exc_info=True,
            )
            try:
                from .notification_engine import nav_spore_template, notify

                notify(
                    "Its OBS browser source URL won't work until Mycelian restarts.",
                    type="error",
                    source="overlay_server",
                    title=f"Couldn't publish overlay “{template_name}”",
                    hint="Restart Mycelian. If it keeps happening, check the template's name for unusual characters.",
                    details=f"{type(e).__name__}: {e}",
                    dedupe_key=f"overlay:route:{template_name}",
                    dedupe_cooldown_sec=3600.0,
                    actions=nav_spore_template(template_name),
                )
            except Exception:
                logger.debug("Route registration notice failed", exc_info=True)

    def _serve_overlay_page(self, template: str):
        """One overlay's page: rendered with its saved settings, or with a preview's unsaved ones."""
        try:
            preview_token = request.args.get("__preview_token")
            mycelian_preview_mode = False
            overrides: Dict[str, Any] = {}
            sess: Optional[Dict[str, Any]] = None
            if preview_token:
                with self._preview_sessions_lock:
                    sess = self._preview_sessions.get(preview_token)
                if isinstance(sess, dict) and sess.get("template") != template:
                    sess = None  # the preview of another overlay
                if isinstance(sess, dict):
                    ov = sess.get("overrides")
                    if isinstance(ov, dict):
                        overrides = ov
                    mycelian_preview_mode = True

            draft_html: Optional[str] = None
            draft_config: Optional[Dict[str, Any]] = None
            if isinstance(sess, dict):
                dh = sess.get("draft_html")
                dc = sess.get("draft_config")
                if (
                    isinstance(dh, str)
                    and dh.strip()
                    and isinstance(dc, dict)
                ):
                    draft_html = dh
                    draft_config = dc

            html_cache_key = None
            page_revs = None
            if (
                draft_html is None
                and not mycelian_preview_mode
                and not overrides
            ):
                # Key from the files as they are before rendering, so
                # a save mid-render is not cached as current (WE-28).
                html_cache_key = self._overlay_html_cache_key(
                    template
                )
                cached_html = self._cached_overlay_html(
                    template, html_cache_key
                )
                if cached_html is not None:
                    return _theme_dock_html(template, cached_html)
                # Read before rendering too: a save mid-render then looks
                # newer than this page, which reloads it.
                page_revs = self.overlay_revisions(template)

            if draft_html is not None and draft_config is not None:
                template_config = copy.deepcopy(draft_config)
            elif overrides or mycelian_preview_mode:
                template_config = copy.deepcopy(
                    self.template_config_parser.load_config(template)
                )
            else:
                template_config = (
                    self.template_config_parser.load_config(template)
                )

            self._apply_preview_config_layers(
                template_config,
                overrides,
                preview_mode=mycelian_preview_mode,
            )

            template_vars = WebEngine._template_variable_map(
                template_config
            )

            logger.debug(
                "Template %s variables: %s", template, list(template_vars.keys())
            )
            if draft_html is not None:
                html = render_template(
                    self._compiled_draft_template(draft_html),
                    **template_vars,
                    mycelian_html_stem=str(template),
                    mycelian_preview_mode=mycelian_preview_mode,
                )
            else:
                html = render_template(
                    f"{template}.html",
                    **template_vars,
                    mycelian_html_stem=str(template),
                    mycelian_preview_mode=mycelian_preview_mode,
                )
            html = _finalize_served_overlay_html(html, page_revs)
            if html_cache_key is not None:
                self._store_overlay_html(
                    template, html, html_cache_key
                )
            html = _theme_dock_html(template, html)
            if mycelian_preview_mode and preview_token:
                # Inject preview helper (force-show + mock-data
                # MutationObserver). Try </body> first, then
                # fall back to appending so malformed templates
                # still get the helper.
                if "</body>" in html:
                    html = html.replace(
                        "</body>",
                        MYCELIAN_PREVIEW_HELPER_HTML + "</body>",
                        1,
                    )
                else:
                    html = html + MYCELIAN_PREVIEW_HELPER_HTML
                resp = make_response(html)
                resp.set_cookie(
                    "mycelian_preview_token",
                    preview_token,
                    path="/",
                    samesite="Lax",
                    httponly=False,
                )
                return resp
            return html
        except Exception as e:
            logger.error(
                f"Error rendering template {template}: {str(e)}",
                exc_info=True,
            )
            self._notify_template_render_failed(
                template, e, preview=bool(request.args.get("__preview_token"))
            )
            return f"Error loading template {template}: {str(e)}", 500

    def _register_template_fallback_route(self):
        """Register a one-time catch-all route for runtime-created templates.

        Flask 3.x forbids ``add_url_rule`` after the first request. Without
        this fallback, templates created at runtime (e.g. through Spore
        Studio's Create dialog) would 404 until the user restarted the
        app. The single ``/<__spore_template>`` rule is registered now,
        during ``__init__``, and resolves the template file from disk on
        every request — so any new ``templates/{name}.html`` is served
        immediately.

        Specific routes registered by :func:`_register_template_route`
        always win over this catch-all (Flask matches exact rules before
        variable rules), so existing behavior is unchanged.
        """
        engine_self = self

        def template_fallback(spore_template_name):
            template_name = spore_template_name
            if not template_name or "/" in template_name:
                return ("Not found", 404)
            html_path = os.path.join(self.template_dir, f"{template_name}.html")
            if not os.path.isfile(html_path):
                container_response = engine_self._container_shell_response(
                    template_name
                )
                if container_response is not None:
                    return container_response
                return ("Not found", 404)
            return engine_self._serve_overlay_page(template_name)

        # Explicit routes registered at startup hand off here when their file is gone.
        self._template_fallback = template_fallback
        try:
            self.app.add_url_rule(
                "/<spore_template_name>",
                "template_fallback",
                template_fallback,
                methods=["GET"],
            )
        except AssertionError as e:
            logger.warning(
                "Template fallback registration skipped (post-startup): %s", e
            )

    def _create_template_assets_folder(self, template_name):
        """Create assets folder for a template if it doesn't exist"""
        try:
            # Resolve the assets root through path_utils so dev and frozen
            # builds agree on a single location (matches the rest of the
            # codebase). Using os.path.abspath("assets") here would diverge
            # under PyInstaller because cwd != exe_dir.
            assets_dir = get_assets_path()
            if not os.path.exists(assets_dir):
                os.makedirs(assets_dir)
                logger.debug("Created main assets directory: %s", assets_dir)

            # Create template-specific folder within assets
            template_assets_dir = os.path.join(assets_dir, template_name)
            if not os.path.exists(template_assets_dir):
                os.makedirs(template_assets_dir)
                logger.debug(
                    "Created assets folder for template '%s': %s", template_name, template_assets_dir
                )
            else:
                logger.debug(
                    "Assets folder already exists for template '%s': %s", template_name, template_assets_dir
                )

        except Exception as e:
            logger.error(
                f"Error creating assets folder for template {template_name}: {str(e)}",
                exc_info=True,
            )

    def _register_preview_iframe_sid(self, token: str, sid: str) -> None:
        """Associate a preview iframe websocket sid with a preview token."""
        tok = str(token)
        if not tok or not sid:
            return
        with self._preview_sessions_lock:
            bucket = self._preview_iframe_sids.get(tok)
            if bucket is None:
                bucket = set()
                self._preview_iframe_sids[tok] = bucket
            bucket.add(sid)
            self._preview_iframe_tokens[sid] = tok

    def _preview_iframe_sid_list(self, token: str) -> List[str]:
        with self._preview_sessions_lock:
            sids = self._preview_iframe_sids.get(str(token))
            if not sids:
                return []
            return list(sids)

    def _unregister_preview_iframe_sid(self, sid: str) -> None:
        with self._preview_sessions_lock:
            stale_token = self._preview_iframe_tokens.pop(sid, None)
            if stale_token is None:
                return
            sids = self._preview_iframe_sids.get(stale_token)
            if sids:
                sids.discard(sid)
                if not sids:
                    self._preview_iframe_sids.pop(stale_token, None)
        self._sweep_preview_sessions()

    def _preview_iframe_has_sid(self, sid: str) -> bool:
        with self._preview_sessions_lock:
            return sid in self._preview_iframe_tokens

    def _is_preview_page(self, sid: str) -> bool:
        """A page that only shows what an overlay looks like: a "pretend page".

        Two kinds of address make one:

        * ``?__preview_token=...``: the previews in Spore Studio and Source Settings, which also
          get test events and unsaved settings through that token;
        * ``?mycelian_pretend=1``: any other page that shows an overlay without being it, such as
          the overlays on the Scenes canvas. It needs no token and gets the live events.

        Everything a pretend page does stays among pretend pages. What it saves or counts is
        dropped (the page is told it worked), its results only reach other pretend pages, they
        start no connectors, it can't switch the OBS scene, and the alert queue doesn't wait for
        it. The overlays in a container that pretends do too (see _finalize_served_overlay_html).

        The page says so when its socket connects: overlay_recovery.js puts the flag in the
        handshake, and for other pages it is read from the Referer. An overlay with its own
        ``io(..., {transports: ["websocket"]})`` sends neither and counts as a live page.
        """
        return self._preview_iframe_has_sid(sid) or sid in self._pretend_sids

    def _is_pretend_page(self, sid: str) -> bool:
        """A pretend page (_is_preview_page), or an overlay during a simulation: what it counts
        must not leave the overlays."""
        return self._is_preview_page(sid) or event_simulator.ignores_save(sid)

    def _pretend_page_sids(self) -> Optional[List[str]]:
        """Every open page whose saves are dropped; None when that is all of them (a simulation)."""
        simulated = event_simulator.pretend_pages()
        if simulated is None:
            return None
        with self._preview_sessions_lock:
            return sorted(simulated | self._pretend_sids | set(self._preview_iframe_tokens))

    def _note_pretend_page(self, sid: str) -> None:
        if request.args.get("mycelian_pretend") == "1" or re.search(
            r"[?&]mycelian_pretend=1(&|#|$)", request.headers.get("Referer") or ""
        ):
            with self._preview_sessions_lock:
                self._pretend_sids.add(sid)

    def _forget_page(self, sid: str) -> None:
        """A page closed or lost its connection. When it comes back it is a new page."""
        with self._preview_sessions_lock:
            self._pretend_sids.discard(sid)
        for seen in list(self._recent_outputs.values()):
            for pretend in [p for p, (page, _at) in seen.items() if page == sid]:
                seen.pop(pretend, None)

    def _is_repeated_output(self, template: str, event: str, payload: Dict[str, Any], pretend: bool) -> Tuple[bool, bool]:
        """(another open copy of the overlay sent this result already, the pretend pages have it already)

        Every open copy of an overlay (two scenes, two PCs, a preview next to OBS) plays the same
        alert and reports the same result, which must count once. The copy that was first goes on
        being the one that counts; the same page may send as many results as it likes.
        """
        if not template:
            return False, False  # unknown sender: these may be different overlays
        now, sid = time.monotonic(), request.sid
        spin = str(payload.get("spin") or "")[:64]
        # A wheel result names its spin, so a copy that is far behind is recognized too.
        window = OUTPUT_SPIN_SEC if spin else OUTPUT_REPEAT_SEC
        key = (template, event, str(payload.get("elementId") or "")[:200], spin)
        self._recent_outputs = {
            k: v for k, v in self._recent_outputs.items()
            if any(now - at < (OUTPUT_SPIN_SEC if k[3] else OUTPUT_REPEAT_SEC) for _page, at in v.values())
        }
        seen = self._recent_outputs.setdefault(key, {})

        def sent_by_other(audience: bool) -> bool:
            page, at = seen.get(audience, ("", 0.0))
            return bool(page) and page != sid and now - at < window

        pretend_had_it = sent_by_other(True)
        if sent_by_other(False) or (pretend and pretend_had_it):
            return True, pretend_had_it
        seen[pretend] = (sid, now)
        return False, pretend_had_it

    def _pick_wheel(self, data: Any) -> Optional[Dict[str, Any]]:
        """Where a prize wheel lands, the same for every open copy that spins it now.

        *data* is ``{template, element_id, segments, index, vary, last}``: index is -1, or the
        segment a rule wants; vary means "not the last one again". ``chances`` (one number per
        segment) makes some more likely than others; then the last one may win again, or the odds
        would be wrong. ``offset`` and ``turns`` (0 to 1) are the small differences between spins,
        ``spin`` names this one.
        """
        if not isinstance(data, dict):
            return None
        try:
            count, wanted, last = (int(data.get(k, d)) for k, d in (("segments", 0), ("index", -1), ("last", -1)))
        except (TypeError, ValueError, OverflowError):
            return None
        if not 1 <= count <= 1000:
            return None
        chances = data.get("chances")
        if not (isinstance(chances, list) and len(chances) == count and all(
                isinstance(c, (int, float)) and not isinstance(c, bool) and 0 < c <= 1000 for c in chances)):
            chances = None
        key = (str(data.get("template") or "")[:200], str(data.get("element_id") or "")[:200], count, wanted)
        now, sid = time.monotonic(), request.sid
        self._wheel_picks = [p for p in self._wheel_picks if now - p["at"] < WHEEL_SHARE_SEC][-200:]
        for pick in self._wheel_picks:
            if pick["key"] == key and sid not in pick["pages"]:
                pick["pages"].add(sid)
                return pick["answer"]
        index = wanted if 0 <= wanted < count else random.randrange(count)
        if wanted < 0 and chances:
            index = random.choices(range(count), weights=chances)[0]
        elif wanted < 0 and data.get("vary") and count > 1 and index == last:
            index = (index + random.randrange(1, count)) % count
        answer = {"index": index, "offset": random.random(), "turns": random.random(), "spin": uuid.uuid4().hex[:12]}
        self._wheel_picks.append({"key": key, "at": now, "pages": {sid}, "answer": answer})
        return answer

    def _is_second_copy_press(self, event: str, *what: Any) -> bool:
        """True when another open copy of the overlay just sent the same command.

        A control press reaches every open copy of an overlay (two scenes, a preview), and each
        copy sends the command. The same page may send it as often as it likes.
        """
        now, sid = time.monotonic(), request.sid
        key = (event, *(str(w) for w in what))
        last_sid, last_at = self._control_presses.get(key, ("", 0.0))
        if last_sid and last_sid != sid and now - last_at < SKIP_DOUBLE_PRESS_GUARD_SEC:
            return True
        self._control_presses = {k: v for k, v in self._control_presses.items()
                                 if now - v[1] < SKIP_DOUBLE_PRESS_GUARD_SEC}
        self._control_presses[key] = (sid, now)
        return False

    def _preview_token_for_sid(self, sid: str) -> Optional[str]:
        with self._preview_sessions_lock:
            return self._preview_iframe_tokens.get(sid)

    def push_preview_overrides(
        self, token: str, template_name: str, overrides: Dict[str, Any]
    ) -> None:
        """
        Store unsaved form values for the Custom Sources iframe preview.

        The template GET handler merges ``overrides`` into the loaded JSON when
        ``__preview_token`` matches and ``template_name`` equals the route template.
        """
        if not token or not template_name:
            return
        safe = dict(overrides) if isinstance(overrides, dict) else {}
        with self._preview_sessions_lock:
            self._preview_sessions[token] = {
                "template": template_name,
                "overrides": safe,
                "ts": time.time(),
            }
            self._bump_preview_sessions_rev()

    def emit_preview_mock(
        self,
        token: str,
        event_name: str,
        custom: Optional[Any] = None,
        *,
        alert_type: Optional[str] = None,
        alert: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Emit one mock Socket.IO event to the preview iframe registered for
        ``token`` (Custom Sources or Spore Studio). Shared by the HTTP emit
        route and the NiceGUI toolbar. ``alert``: a test alert with the user's own details
        (``preview_mocks.build_custom_alert_payload``).

        Returns:
            ``(ok, error_message, emitted_event_name)``.
        """
        sid_list = self._preview_iframe_sid_list(token)
        if not sid_list:
            return (
                False,
                "No preview iframe registered for that token (open preview first).",
                None,
            )
        try:
            if custom is not None:
                for sid in sid_list:
                    self.safe_emit(str(event_name), self._preview_alert(str(event_name), custom, sid), to=sid)
                return True, None, str(event_name)
            from .spore_studio import preview_mocks as _pm

            if isinstance(alert, dict) and event_name in ("next_alert", "instant_alert"):
                spec = str(event_name), _pm.build_custom_alert_payload(
                    "queue" if event_name == "next_alert" else "instant", alert)
            else:
                spec = _pm.build_mock_payload(
                    str(event_name),
                    alert_type=str(alert_type).strip() if alert_type else None,
                )
            if spec is None:
                return False, f"No mock payload defined for '{event_name}'.", None
            socket_event, body = spec
            for sid in sid_list:
                self.safe_emit(socket_event, self._preview_alert(socket_event, body, sid), to=sid)
            return True, None, str(socket_event)
        except Exception as e:
            logger.error("emit_preview_mock failed: %s", e, exc_info=True)
            return False, str(e), None

    def emit_preview_settings_to_iframe(self, token: str) -> None:
        """Push persisted preview-only settings (sounds, toolbar) to one iframe."""
        sid_list = self._preview_iframe_sid_list(token)
        if not sid_list:
            return
        try:
            from .template_preview_settings import load_template_preview_settings

            payload = load_template_preview_settings()
            for sid in sid_list:
                self.safe_emit(
                    "mycelian_preview_settings",
                    payload,
                    to=sid,
                )
        except Exception as e:
            logger.debug("emit_preview_settings_to_iframe skipped: %s", e)

    def emit_preview_config_refresh(self, token: str) -> None:
        """Ask a preview iframe to reload config via ``loadTemplateConfig`` if present."""
        sid_list = self._preview_iframe_sid_list(token)
        if not sid_list:
            return
        try:
            for sid in sid_list:
                self.safe_emit("mycelian_preview_config_refresh", {}, to=sid)
        except Exception as e:
            logger.debug("emit_preview_config_refresh skipped: %s", e)

    def _register_spore_preview_session_keep_draft(
        self, token: str, template_name: str
    ) -> None:
        """
        Create or refresh Spore preview session without discarding compiled draft HTML.

        Custom Sources continues to use :meth:`push_preview_overrides`, which
        replaces the whole session — intentional: no Spore drafts there.
        """
        if not token or not template_name:
            return
        with self._preview_sessions_lock:
            prev = self._preview_sessions.get(str(token))
            overrides: Dict[str, Any] = {}
            draft_html = None
            draft_config = None
            if isinstance(prev, dict):
                ov = prev.get("overrides")
                if isinstance(ov, dict):
                    overrides = ov
                if prev.get("template") == str(template_name):
                    dh = prev.get("draft_html")
                    dc = prev.get("draft_config")
                    if isinstance(dh, str) and dh.strip() and isinstance(dc, dict):
                        draft_html = dh
                        draft_config = dc
            self._preview_sessions[str(token)] = {
                "template": str(template_name),
                "overrides": overrides,
                "draft_html": draft_html,
                "draft_config": draft_config,
                "ts": time.time(),
            }
            self._bump_preview_sessions_rev()

    @staticmethod
    def _apply_preview_config_layers(
        template_config: Dict[str, Any],
        overrides: Dict[str, Any],
        *,
        preview_mode: bool,
    ) -> None:
        """Apply Custom Sources overrides and preview mock_values to config."""
        if overrides:
            for element in template_config.get("elements", []):
                if not isinstance(element, dict):
                    continue
                eid = element.get("id")
                if eid in overrides:
                    element["value"] = overrides[eid]
        if preview_mode:
            preview_state = template_config.get("previewState")
            if isinstance(preview_state, dict):
                mock_values = preview_state.get("mock_values")
                if isinstance(mock_values, dict):
                    for element in template_config.get("elements", []):
                        if not isinstance(element, dict):
                            continue
                        eid = element.get("id")
                        if eid in mock_values and eid not in overrides:
                            element["value"] = mock_values[eid]

    @staticmethod
    def _color_with_opacity(color: Any, opacity: Any) -> str:
        """Return *color* as rgba with alpha multiplied by *opacity* (0–1)."""
        try:
            opacity_f = max(0.0, min(1.0, float(opacity)))
        except (TypeError, ValueError):
            opacity_f = 1.0
        if opacity_f >= 1.0:
            return str(color) if color is not None else "transparent"
        if opacity_f <= 0.0:
            return "transparent"
        c = str(color or "").strip()
        if not c or c.lower() == "transparent":
            return "transparent"
        hex_m = re.match(r"^#([0-9a-f]{3}|[0-9a-f]{6})$", c, re.I)
        if hex_m:
            h = hex_m.group(1)
            if len(h) == 3:
                h = "".join(ch * 2 for ch in h)
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            return f"rgba({r},{g},{b},{opacity_f})"
        rgb_m = re.match(
            r"^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)$",
            c,
            re.I,
        )
        if rgb_m:
            a = float(rgb_m.group(4)) if rgb_m.group(4) is not None else 1.0
            return (
                f"rgba({rgb_m.group(1)},{rgb_m.group(2)},"
                f"{rgb_m.group(3)},{a * opacity_f})"
            )
        return c

    @staticmethod
    def _template_variable_map(template_config: Dict[str, Any]) -> Dict[str, Any]:
        from .spore_studio.fonts_registry import resolve_font_filename

        out: Dict[str, Any] = {}
        for element in template_config.get("elements", []):
            if isinstance(element, dict) and "id" in element and "value" in element:
                eid = str(element["id"])
                val = element["value"]
                if eid.endswith("_font_family") and val not in (None, ""):
                    resolved = resolve_font_filename(str(val))
                    if resolved:
                        val = resolved
                out[eid] = val
        if "BGColor" in out and "BGOpacity" in out:
            out["BGColorWithOpacity"] = WebEngine._color_with_opacity(
                out["BGColor"], out["BGOpacity"]
            )
        return out

    def _merge_preview_session_into_config(
        self,
        token: Optional[str],
        config_name: str,
        config: Dict[str, Any],
    ) -> None:
        """Merge pending preview overrides into ``config`` when cookie/token matches."""
        if not token or not isinstance(config, dict):
            return
        with self._preview_sessions_lock:
            sess = self._preview_sessions.get(token)
        if not isinstance(sess, dict) or sess.get("template") != config_name:
            return
        overrides = sess.get("overrides")
        if not isinstance(overrides, dict):
            return
        for element in config.get("elements", []):
            if not isinstance(element, dict):
                continue
            eid = element.get("id")
            if eid in overrides:
                element["value"] = overrides[eid]

    def _maybe_start_preview_demo(self, sid: str) -> None:
        """
        Hook fired when a preview iframe (Custom Sources OR Spore Studio)
        connects. The continuous auto-demo loop has been removed; this
        hook now only exists to register the ``token -> sid`` mapping
        used by the Spore Studio manual mock-event endpoint
        (``/api/spore-studio/preview/emit``).
        """
        try:
            # Only a socket that carries the token itself (overlay_recovery.js adds
            # it to the handshake query; the preview helper also sends
            # ``mycelian_preview_register``). Not the ``mycelian_preview_token``
            # cookie: every page of this origin sends that (the editor, docks,
            # other overlays in the same webview), so mock events leaked to them.
            token = request.args.get("__preview_token")
            if not token:
                return
            self._register_preview_iframe_sid(token, sid)
        except Exception as e:
            logger.warning("preview iframe register failed: %s", e, exc_info=True)

    def _rebuild_url_map(self):
        """Rebuild the entire URL map to handle removed routes.

        Returns True on success; on failure the previous map is kept and False is returned.
        """
        old_url_map = self.app.url_map
        old_registered = set(self._registered_template_routes)
        try:
            logger.info("Rebuilding Flask URL map for template routes...")

            # Store the original URL map rules (non-template routes)
            original_rules = []
            template_rule_endpoints = set()

            # Identify which rules are template routes vs system routes
            for rule in list(self.app.url_map.iter_rules()):
                if rule.endpoint.startswith("route_"):
                    template_rule_endpoints.add(rule.endpoint)
                else:
                    # Keep system routes (static files, debug, etc.)
                    original_rules.append(rule)

            # Create a new URL map
            from werkzeug.routing import Map

            new_url_map = Map(
                strict_slashes=old_url_map.strict_slashes,
                merge_slashes=old_url_map.merge_slashes,
                host_matching=old_url_map.host_matching,
            )
            new_url_map.converters.update(old_url_map.converters)

            # Add back the original system routes (unbound copies; a rule can only belong to one map)
            for rule in original_rules:
                fresh = rule.empty()
                # Flask's own mark; without it OPTIONS runs the route instead of listing its methods.
                fresh.provide_automatic_options = getattr(rule, "provide_automatic_options", False)
                new_url_map.add(fresh)

            # Replace the app's URL map
            self.app.url_map = new_url_map

            # Clear our tracking and re-register all current templates
            self._registered_template_routes.clear()
            self.register_routes()

            logger.info("Flask URL map rebuilt successfully")
            return True

        except Exception as e:
            logger.error(f"Error rebuilding URL map: {str(e)}", exc_info=True)
            self.app.url_map = old_url_map
            self._registered_template_routes = old_registered
            return False

    def register_socket_events(self):
        """Register SocketIO event handlers"""

        self._register_connection_events()
        self._register_alert_playback_events()
        self._register_database_events()
        self._register_stored_alert_events()
        self._register_service_data_events()
        self._register_overlay_state_events()
        self._register_spotify_events()
        self._register_activity_feed_events()
        self._register_stream_tool_events()
        self._register_live_value_events()
        self._register_queue_and_route_events()
        # Dynamic template control handlers
        self.register_dynamic_control_handlers()

        # Standalone template relay handlers
        self.register_standalone_template_relay_handlers()

        # Template output relay (roulette_result, wheel_result, ...)
        self.register_template_output_relay()

        self._register_template_events()

    def _register_connection_events(self) -> None:
        """Connect and disconnect, editor previews, docks, themes and game hook commands."""

        @self.socketio.on("get_audio_files")
        def handle_get_audio_files(data):
            """
            Handle get_audio_files websocket event.
            Lists audio files in a specified folder for random selection.

            Args:
                data (dict): Dictionary containing:
                    - folder (str): The folder name under /assets/alerts/
                    - request_id (str): Unique request identifier for response matching
            """
            client_sid = request.sid
            logger.debug("Received get_audio_files request from %s: %s", client_sid, data)
            fallback_request_id = (
                data.get("request_id", "unknown") if isinstance(data, dict) else "unknown"
            )

            try:
                if (
                    not isinstance(data, dict)
                    or "folder" not in data
                    or "request_id" not in data
                ):
                    logger.error("Invalid data format for get_audio_files")
                    response_data = {
                        "success": False,
                        "error": "Invalid data format: folder and request_id required",
                        "request_id": fallback_request_id,
                        "files": [],
                    }
                    self.socketio.emit(
                        "audio_files_response", response_data, to=client_sid
                    )
                    return

                folder_name = data["folder"]
                request_id = data["request_id"]

                # Sanitize folder name to prevent directory traversal while allowing subdirectories
                # Remove dangerous patterns but keep legitimate path separators
                folder_name = folder_name.replace("..", "").replace("\\", "/")
                # Remove leading/trailing slashes and normalize multiple slashes
                folder_name = folder_name.strip("/").replace("//", "/")

                # Ensure we don't escape the assets/alerts directory
                if folder_name.startswith("/") or ".." in folder_name:
                    logger.warning(f"Invalid folder path attempted: {folder_name}")
                    response_data = {
                        "success": False,
                        "error": "Invalid folder path",
                        "request_id": request_id,
                        "files": [],
                    }
                    self.socketio.emit(
                        "audio_files_response", response_data, to=client_sid
                    )
                    return

                # Build the full path to the audio folder (same root as /assets HTTP serving)
                audio_folder_path = get_assets_path(os.path.join("alerts", folder_name))

                # Check if the folder exists
                if not os.path.exists(audio_folder_path):
                    logger.warning(f"Audio folder not found: {audio_folder_path}")
                    response_data = {
                        "success": False,
                        "error": f"Audio folder not found: {folder_name}",
                        "request_id": request_id,
                        "files": [],
                    }
                    self.socketio.emit(
                        "audio_files_response", response_data, to=client_sid
                    )
                    return

                # Get list of audio files in the folder
                audio_extensions = [".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac"]
                audio_files = []

                try:
                    for filename in os.listdir(audio_folder_path):
                        file_path = os.path.join(audio_folder_path, filename)
                        # Check if it's a file and has an audio extension
                        if os.path.isfile(file_path):
                            _, ext = os.path.splitext(filename.lower())
                            if ext in audio_extensions:
                                audio_files.append(filename)

                    audio_files.sort()  # Sort for consistent ordering

                    logger.debug(
                        "Found %s audio files in %s", len(audio_files), audio_folder_path
                    )

                    response_data = {
                        "success": True,
                        "request_id": request_id,
                        "files": audio_files,
                        "folder": folder_name,
                    }
                    self.socketio.emit(
                        "audio_files_response", response_data, to=client_sid
                    )

                except Exception as e:
                    logger.error(
                        f"Error listing files in {audio_folder_path}: {str(e)}",
                        exc_info=True,
                    )
                    response_data = {
                        "success": False,
                        "error": f"Error reading folder: {str(e)}",
                        "request_id": request_id,
                        "files": [],
                    }
                    self.socketio.emit(
                        "audio_files_response", response_data, to=client_sid
                    )

            except Exception as e:
                logger.error(f"Error handling get_audio_files: {str(e)}", exc_info=True)
                response_data = {
                    "success": False,
                    "error": str(e),
                    "request_id": fallback_request_id,
                    "files": [],
                }
                self.socketio.emit("audio_files_response", response_data, to=client_sid)

        @self.socketio.on("connect")
        def handle_connect():
            peer = getattr(request, "remote_addr", None)
            if not is_local_client_addr(peer):
                logger.warning("Rejected Socket.IO connect from %s", peer)
                return False
            connected = self._socket_client_connected()
            self._log_socket_lifecycle("connected", request.sid, connected)

            try:
                self.ensure_web_engine_heartbeat()
            except Exception as e:
                logger.debug("WebEngine heartbeat hook failed: %s", e)

            try:
                from .spore_studio import assets_watcher as _ss_aw

                _ss_aw.ensure_background_poller(self.socketio)
            except Exception as e:
                logger.debug("Spore Studio assets poller hook failed: %s", e)

            try:
                self.ensure_template_control_emit_worker()
            except Exception as e:
                logger.debug("template control emit worker hook failed: %s", e)

            try:
                self._maybe_start_preview_demo(request.sid)
            except Exception as e:
                logger.warning(
                    "preview iframe sid registration failed for %s: %s",
                    request.sid,
                    e,
                    exc_info=True,
                )

            connect_sid = request.sid
            self._note_pretend_page(connect_sid)

            def deferred_initial_client_broadcast() -> None:
                """Avoid spamming preview iframes with live pause/theme payloads."""
                try:
                    self.socketio.sleep(0.12)
                    if self._is_preview_page(connect_sid):
                        return
                    global ALERTS_PAUSED, ALERTS_MUTED
                    logger.debug(
                        "Sending initial pause status to %s: paused=%s",
                        connect_sid,
                        ALERTS_PAUSED,
                    )
                    self.socketio.emit(
                        "pause_status_update",
                        {"paused": ALERTS_PAUSED},
                        to=connect_sid,
                    )
                    if ALERTS_PAUSED:
                        self.socketio.emit(
                            "alerts_paused", {"paused": True}, to=connect_sid
                        )
                    else:
                        self.socketio.emit(
                            "alerts_resumed", {"paused": False}, to=connect_sid
                        )
                    logger.debug(
                        "Sending initial mute status to %s: muted=%s",
                        connect_sid,
                        ALERTS_MUTED,
                    )
                    self.socketio.emit(
                        "mute_status_update",
                        {"muted": ALERTS_MUTED},
                        to=connect_sid,
                    )
                    self.socketio.emit(
                        ALERT_QUEUE_STATE_EVENT,
                        get_alert_queue_state(),
                        to=connect_sid,
                    )
                    theme_mgr = get_theme_manager()
                    theme = theme_mgr.get_theme()
                    if theme:
                        theme_css = generate_css_variables(theme)
                        self.socketio.emit(
                            "theme_update",
                            {
                                "css": theme_css,
                                "theme_name": theme.name,
                                "theme_type": theme.theme_type or "dark",
                            },
                            to=connect_sid,
                        )
                        logger.debug(
                            "Sent initial theme to %s: %s",
                            connect_sid,
                            theme.name,
                        )
                except Exception as e:
                    logger.error(
                        "Error in deferred connect broadcast for %s: %s",
                        connect_sid,
                        str(e),
                        exc_info=True,
                    )

            try:
                self.socketio.start_background_task(deferred_initial_client_broadcast)
            except Exception as e:
                logger.warning(
                    "deferred connect broadcast scheduling failed: %s",
                    e,
                    exc_info=True,
                )

        @self.socketio.on("mycelian_preview_register")
        def handle_mycelian_preview_register(data=None):
            """Bind preview iframe sid to token (cookie-free fallback)."""
            try:
                tok = None
                if isinstance(data, dict):
                    tok = data.get("token")
                if not tok:
                    return
                tok = str(tok)
                self._register_preview_iframe_sid(tok, request.sid)
                with self._preview_sessions_lock:
                    sess = self._preview_sessions.get(tok)
                if isinstance(sess, dict) and sess.get("template"):
                    self.register_assets_watch_template(str(sess["template"]))
                from .template_preview_settings import load_template_preview_settings

                self.socketio.emit(
                    "mycelian_preview_settings",
                    load_template_preview_settings(),
                    to=request.sid,
                )
            except Exception as e:
                logger.debug("mycelian_preview_register failed: %s", e)

        @self.socketio.on("spore_studio_assets_watch")
        def handle_spore_studio_assets_watch(data=None):
            """The Spore Studio editor opened a template: watch its assets folder."""
            try:
                template = data.get("template") if isinstance(data, dict) else None
                self.set_editor_assets_watch(request.sid, template)
            except Exception as e:
                logger.debug("spore_studio_assets_watch failed: %s", e)

        @self.socketio.on("mycelian_preview_client_ready")
        def handle_mycelian_preview_client_ready():
            """Preview iframe registered hooks; push persisted preview-only settings."""
            try:
                token = self._preview_token_for_sid(request.sid)
                if not token:
                    return
                from .template_preview_settings import load_template_preview_settings

                self.socketio.emit(
                    "mycelian_preview_settings",
                    load_template_preview_settings(),
                    to=request.sid,
                )
            except Exception as e:
                logger.debug("mycelian_preview_client_ready failed: %s", e)

        @self.socketio.on("dock_notify")
        def handle_dock_notify(data=None):
            """OBS docks (Activity Feed, Source Controls) report their errors to the app's
            notification centre; routine dock messages stay inside the dock."""
            if _reject_non_localhost_socket():
                return
            try:
                data = data if isinstance(data, dict) else {}
                level = str(data.get("level") or "").lower()
                if level not in ("error", "negative"):
                    return
                source = str(data.get("source") or "")
                if source not in ("activity_feed", "source_controls"):
                    source = "app"
                from . import notification_engine as _ne

                _ne.notify(
                    str(data.get("message") or "")[:600],
                    type="error",
                    source=source,
                    title=str(data.get("title") or "")[:200] or None,
                    hint=str(data.get("hint") or "")[:400] or None,
                    skip_toast=True,
                    dedupe_key="dock:" + source + ":" + str(data.get("title") or data.get("message") or "")[:120],
                )
            except Exception as e:
                logger.debug("dock_notify failed: %s", e)

        @self.socketio.on("get_notify_settings")
        def handle_get_notify_settings():
            """Pop-up settings for pages that show their own (OBS docks)."""
            try:
                from .notify_settings import current_prefs

                self.socketio.emit("notify_settings", current_prefs().for_client(), to=request.sid)
            except Exception as e:
                logger.debug("get_notify_settings failed: %s", e)

        @self.socketio.on("spore_js_join")
        def handle_spore_js_join(data=None):
            """Join the relay room the Advanced JS editor and its pop-out window share."""
            from flask_socketio import join_room

            from .spore_studio.js_context import valid_channel

            if _reject_non_localhost_socket():
                return
            channel = (data or {}).get("channel") if isinstance(data, dict) else None
            if not valid_channel(channel):
                return
            join_room("spore_js:" + channel)

        @self.socketio.on("spore_js_relay")
        def handle_spore_js_relay(data=None):
            """Pass an editor <-> pop-out message to the other side of its channel."""
            from .spore_studio.js_context import valid_channel

            if _reject_non_localhost_socket():
                return
            if not isinstance(data, dict):
                return
            channel = data.get("channel")
            msg = data.get("msg")
            if not valid_channel(channel) or not isinstance(msg, dict):
                return
            try:
                if len(json.dumps(msg, default=str)) > 4 * 1024 * 1024:
                    logger.warning("Dropped oversized Advanced JS relay message")
                    return
            except (TypeError, ValueError):
                return
            self.socketio.emit(
                "spore_js_relay",
                {"channel": channel, "msg": msg},
                to="spore_js:" + channel,
                skip_sid=request.sid,
            )

        @self.socketio.on("get_current_theme")
        def handle_get_current_theme():
            """Send the current theme to the requesting client."""
            try:
                theme_mgr = get_theme_manager()
                theme = theme_mgr.get_theme()
                if theme:
                    theme_css = generate_css_variables(theme)
                    self.socketio.emit(
                        "theme_update",
                        {
                            "css": theme_css,
                            "theme_name": theme.name,
                            "theme_type": theme.theme_type or "dark",
                        },
                        to=request.sid,
                    )
                    logger.debug("Sent current theme to %s: %s", request.sid, theme.name)
            except Exception as e:
                logger.error(
                    f"Error handling get_current_theme: {str(e)}",
                    exc_info=True,
                )

        @self.socketio.on("disconnect")
        def handle_disconnect():
            connected = self._socket_client_disconnected()
            self._log_socket_lifecycle("disconnected", request.sid, connected)
            # Nothing reads this flag any more (the auto-demo loop is gone), so
            # marking the sid only accumulated a key per disconnect. OBS browser
            # sources reconnect constantly, so drop the entry instead.
            self._preview_demo_stop.pop(request.sid, None)
            self._unregister_preview_iframe_sid(request.sid)
            self._forget_page(request.sid)
            try:
                self.set_editor_assets_watch(request.sid, None)
            except Exception as e:
                logger.debug("Spore Studio assets unwatch failed: %s", e)
            try:
                from .alert_playback_session import get_session

                session = get_session()
                if session is not None and not session.finished:
                    _apply_playback_session_finished(
                        session.note_disconnect(request.sid)
                    )
            except Exception:
                pass
            self._unregister_overlay_hello(request.sid)
            self._forget_overlay_client(request.sid)
            event_simulator.page_gone(request.sid)

        @self.socketio.on("overlay_hello")
        def handle_overlay_hello(data=None):
            path = ""
            if isinstance(data, dict):
                path = data.get("path") or data.get("route") or ""
            try:
                self._register_overlay_hello(request.sid, path)
                route = self._overlay_hello_route_for_sid(request.sid)
                if route:
                    self._sync_overlay_client(
                        request.sid, route, data, request.headers.get("User-Agent")
                    )
                    self._send_scene_boxes(request.sid, route)
                    self._resend_interrupted_alert(request.sid, route)
            except Exception as e:
                logger.debug("overlay_hello failed for %s: %s", request.sid, e)

        @self.socketio.on("game_hook_command")
        def handle_game_hook_command(data):
            """Template → server commands for game hooks (e.g. clear boss list)."""
            try:
                from .game_hooks_service import (
                    handle_game_hook_command as _run_hook_cmd,
                )

                _run_hook_cmd(data)
            except Exception as e:
                logger.error(
                    f"Error handling game_hook_command: {str(e)}", exc_info=True
                )

    def _register_alert_playback_events(self) -> None:
        """What the alerts overlay reports while an alert plays, and the pause and clear buttons."""

        def _parse_handshake_seq(data):
            seq = data.get("queue_seq") if isinstance(data, dict) else None
            try:
                seq = int(seq)
            except (TypeError, ValueError):
                return None
            return seq

        def _active_handshake_session(seq):
            from .alert_playback_session import get_session

            global EXPECTED_ALERT_COMPLETE_SEQ
            if seq is None:
                return None
            if seq < 0:
                logger.debug("alert handshake ignored (preview seq=%s)", seq)
                return None
            session = get_session()
            expected = EXPECTED_ALERT_COMPLETE_SEQ
            if session is None or session.finished:
                logger.debug("alert handshake ignored (no active session seq=%s)", seq)
                return None
            if expected is not None and seq != expected:
                logger.debug(
                    "alert handshake ignored (seq=%s, expected=%s)",
                    seq,
                    expected,
                )
                return None
            if seq != session.seq:
                logger.debug(
                    "alert handshake ignored (seq=%s, session=%s)",
                    seq,
                    session.seq,
                )
                return None
            return session

        @self.socketio.on("alert_playing")
        def handle_alert_playing(data=None):
            seq = _parse_handshake_seq(data)
            session = _active_handshake_session(seq)
            if session is None:
                return
            sid = request.sid
            is_preview = self._is_preview_page(sid)
            route = self._handshake_route_for_sid(sid, data)
            session.note_playing(sid, route, is_preview=is_preview)
            _apply_playback_session_finished(session.tick())

        @self.socketio.on("alert_progress")
        def handle_alert_progress(data=None):
            seq = _parse_handshake_seq(data)
            session = _active_handshake_session(seq)
            if session is None:
                return
            sid = request.sid
            is_preview = self._is_preview_page(sid)
            route = self._handshake_route_for_sid(sid, data)
            session.note_progress(sid, route, is_preview=is_preview)
            _apply_playback_session_finished(session.tick())

        def _emit_alert_complete_ack(sid, seq):
            try:
                self.socketio.emit("alert_complete_ack", {"queue_seq": seq}, to=sid)
            except Exception as ack_exc:
                logger.debug("alert_complete_ack failed: %s", ack_exc)

        def _handshake_session_for_complete(seq):
            from .alert_playback_session import get_session

            if seq is None or seq < 0:
                return None
            session = get_session()
            if session is None or seq != session.seq:
                return None
            return session

        @self.socketio.on("alert_complete")
        def handle_alert_complete(data=None):
            seq = _parse_handshake_seq(data)
            if seq is None:
                logger.debug(
                    "alert_complete ignored (missing or invalid queue_seq): %s", data
                )
                return
            session = _handshake_session_for_complete(seq)
            if session is None:
                session = _active_handshake_session(seq)
            if session is None:
                return
            sid = request.sid
            if session.finished:
                _emit_alert_complete_ack(sid, seq)
                return
            is_preview = self._is_preview_page(sid)
            route = self._handshake_route_for_sid(sid, data)
            accepted, newly_finished = session.note_complete(
                sid, route, is_preview=is_preview
            )
            if accepted:
                _emit_alert_complete_ack(sid, seq)
            _apply_playback_session_finished(newly_finished)

        @self.socketio.on("pause_alerts")
        def handle_pause_alerts(data=None):
            if not ALERTS_PAUSED:
                self.toggle_alerts()

        @self.socketio.on("resume_alerts")
        def handle_resume_alerts(data=None):
            if ALERTS_PAUSED:
                self.toggle_alerts()

        @self.socketio.on("clear_alert_queue")
        def handle_clear_alert_queue(data=None):
            """Drop every queued alert (Source Controls / Stream Deck "Clear alert queue")."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            from .alert_processor import clear_alert_queue

            return {"ok": True, "removed": clear_alert_queue()}

        @self.socketio.on("toggle_alerts")
        def handle_toggle_alerts(data=None):
            if not self._is_second_copy_press("toggle_alerts"):
                self.toggle_alerts()

        @self.socketio.on("refresh-alerts")
        def handle_refresh_alerts(data=None):
            """Spore Studio's "Refresh alerts" control: the alerts overlay loads again."""
            self.safe_emit("refresh-alerts", {})

    def _register_database_events(self) -> None:
        """Overlays reading and writing database paths."""

        @self.socketio.on("set_data")
        def handle_data_set(data):
            """
            Handle set_data websocket event

            Args:
                data (dict): Dictionary containing:
                    - path (str): The path in the database to set the data
                    - data (dict): The data to set at the specified path
            """
            if _reject_save_from_other_computer():
                return False
            try:
                if (
                    not isinstance(data, dict)
                    or "path" not in data
                    or "data" not in data
                ):
                    logger.error("Invalid data format received in set_data event")
                    return False

                path = data["path"]
                if not overlay_may_save(path):
                    logger.warning("An overlay page tried to save the app's own data, refused: %r", path)
                    return False
                data_to_set = data["data"]
                if self._is_pretend_page(request.sid):
                    logger.debug("Not saved from a preview or during a simulation: %s", path)
                    return True

                if not database_manager.set_data(path, data_to_set):
                    logger.error("Could not save data at path: %s", path)
                    return False
                self._broadcast_source_control_runtime_path_update(path, data_to_set)
                logger.debug("Successfully set data at path: %s", path)
                return True
            except Exception as e:
                logger.error(f"Error setting data: {str(e)}", exc_info=True)
                return False

        @self.socketio.on("update_data")
        def handle_data_update(data):
            """
            Handle update_data websocket event

            Args:
                data (dict): Dictionary containing:
                    - path (str): The path in the database to update the data
                    - data (dict): The data to update at the specified path
            """
            if _reject_save_from_other_computer():
                return False
            try:
                if (
                    not isinstance(data, dict)
                    or "path" not in data
                    or "data" not in data
                ):
                    logger.error("Invalid data format received in update_data event")
                    return False

                path = data["path"]
                if not overlay_may_save(path):
                    logger.warning("An overlay page tried to change the app's own data, refused: %r", path)
                    return False
                data_to_update = data["data"]
                if self._is_pretend_page(request.sid):
                    logger.debug("Not saved from a preview or during a simulation: %s", path)
                    return True

                if not database_manager.update_data(path, data_to_update):
                    logger.error("Could not update data at path: %s", path)
                    return False
                self._broadcast_source_control_runtime_path_update(path, data_to_update)
                logger.debug("Successfully updated data at path: %s", path)
                return True
            except Exception as e:
                logger.error(f"Error updating data: {str(e)}", exc_info=True)
                return False

        @self.socketio.on("get_data")
        def handle_data_get(data):
            """
            Handle get_data websocket event

            Args:
                data (dict): Dictionary containing:
                    - path (str): The path in the database to get the data from
                    - request_etag (bool, optional): Whether to request the etag with the data
            """
            try:
                request_id = data.get("request_id") if isinstance(data, dict) else None

                def _emit_get_data(payload):
                    if request_id is not None:
                        payload = dict(payload)
                        payload["request_id"] = request_id
                    self.socketio.emit("get_data", payload, to=request.sid)
                    return payload

                if not isinstance(data, dict) or "path" not in data:
                    logger.error("Invalid data format received in get_data event")
                    _emit_get_data({"error": "Invalid data format"})
                    return False

                path = data["path"]
                request_etag = data.get("request_etag", False)

                if path.startswith("statistics/") and path != "statistics/session":
                    from . import spore_stats

                    stats_result = self._run_off_hub(spore_stats.handle_path, path)
                    if stats_result is not None:
                        _emit_get_data(stats_result)
                        return stats_result

                if path == "statistics/session":
                    try:
                        sm = statistics_manager.get_statistics_manager()
                        alerts = sm.data.alerts
                        session_doc = {
                            "total_gift_subs": int(alerts.total_gift_subs or 0),
                            "total_bits": int(alerts.total_bits or 0),
                            "follows": int(alerts.follow_alerts_played or 0),
                            "subs": int(alerts.new_subs_played or 0)
                            + int(alerts.resubs_played or 0),
                            "raids": int(alerts.raids or 0),
                            "cheers": int(alerts.bit_alerts_played or 0),
                        }
                        result = {"data": session_doc, "path": path}
                        _emit_get_data(result)
                        return result
                    except Exception as exc:
                        logger.debug("statistics/session snapshot failed: %s", exc)

                if request_etag:
                    result = database_manager.get_data(path, True)
                    ok = bool(result) or database_manager.get_data_checked(path)[1]
                else:
                    result, ok = database_manager.get_data_checked(path)
                if not ok:
                    # Never answer with an empty document: an overlay would start from
                    # zero and save that over what is stored.
                    _emit_get_data({"error": "The saved data couldn't be read.", "path": path})
                    return False
                logger.debug("Successfully retrieved data from path: %s", path)

                if isinstance(result, dict):
                    if request_etag and "data" in result:
                        result["path"] = path
                    else:
                        result = dict(result)
                        result["path"] = path
                else:
                    result = {"path": path, "data": result}

                _emit_get_data(result)
                return result
            except Exception as e:
                logger.error(f"Error getting data: {str(e)}", exc_info=True)
                err_payload = {"error": str(e)}
                if isinstance(data, dict) and data.get("path"):
                    err_payload["path"] = data["path"]
                if isinstance(data, dict) and data.get("request_id") is not None:
                    err_payload["request_id"] = data.get("request_id")
                self.socketio.emit("get_data", err_payload, to=request.sid)
                return False

    def _register_stored_alert_events(self) -> None:
        """Alert state and stored alerts."""

        @self.socketio.on("get_alert_state")
        @self._hub_alert_state_serialized
        def handle_get_alert_state(data=None):
            """
            Handle get_alert_state websocket event to retrieve the current alert configuration state

            Args:
                data (dict, optional): Dictionary containing optional parameters:
                    - alert_type (str, optional): Specific alert type to retrieve
                    - include_ranges (bool, optional): Whether to include range alerts (default: True)

            Returns:
                dict: The alert state data
            """
            client_sid = request.sid
            try:
                # Initialize the alert state manager if not already done
                alertutils.initialize_alert_state()

                # Check for specific alert type request
                if data and isinstance(data, dict) and "alert_type" in data:
                    alert_type = data["alert_type"]
                    include_ranges = data.get("include_ranges", True)

                    # Get specific alert type data
                    result = alertutils.alert_state_manager.get_alerts_by_type(
                        alert_type, include_ranges=include_ranges
                    )
                    logger.debug(
                        "Returning alert state for type: %s to %s", alert_type, client_sid
                    )
                else:
                    # Get all alert data
                    result = alertutils.alert_state_manager.get_all_alerts()
                    logger.debug("Returning complete alert state to %s", client_sid)

                # Emit the result back to the requesting client
                self.socketio.emit("alert_state_response", result, to=client_sid)
                logger.debug(
                    "Emitted alert_state_response to %s with %s alerts", client_sid, len(result) if result else 0
                )

                return result
            except Exception as e:
                logger.error(f"Error getting alert state: {str(e)}", exc_info=True)
                error_result = {"error": str(e)}
                self.socketio.emit("alert_state_response", error_result, to=client_sid)
                return error_result

        @self.socketio.on("update_alert_data")
        @self._hub_alert_state_serialized
        def handle_update_alert_data(data):
            """
            Handle update_alert_data websocket event to update alert data through AlertStateManager

            Args:
                data (dict): Dictionary containing:
                    - alert_id (str): The alert ID (format: "bits100", "subs1", etc.)
                    - alert_data (dict): The alert data to update

            Returns:
                dict: Success/error response
            """
            if _reject_non_localhost_socket():
                return {"success": False, "error": "Forbidden"}
            try:
                if (
                    not isinstance(data, dict)
                    or "alert_id" not in data
                    or "alert_data" not in data
                ):
                    logger.error(
                        "Invalid data format received in update_alert_data event"
                    )
                    return {
                        "success": False,
                        "error": "Invalid data format: alert_id and alert_data required",
                    }

                alert_id = data["alert_id"]
                alert_data = data["alert_data"]

                # Initialize the alert state manager if not already done
                alertutils.initialize_alert_state()

                # Update the alert data
                success = alertutils.alert_state_manager.update_alert_data(
                    alert_id, alert_data
                )

                if success:
                    logger.debug("Successfully updated alert data for %s", alert_id)
                    return {"success": True}
                else:
                    logger.error(f"Failed to update alert data for {alert_id}")
                    return {"success": False, "error": "Failed to update alert data"}

            except Exception as e:
                logger.error(f"Error updating alert data: {str(e)}", exc_info=True)
                return {"success": False, "error": str(e)}

        @self.socketio.on("save_alert_by_id")
        @self._hub_alert_state_serialized
        def handle_save_alert_by_id(data):
            """
            Handle save_alert_by_id websocket event to save current alert data to Firebase

            Args:
                data (dict): Dictionary containing:
                    - alert_id (str): The alert ID (format: "bits100", "subs1", etc.)

            Returns:
                dict: Success/error response
            """
            if _reject_non_localhost_socket():
                return {"success": False, "error": "Forbidden"}
            try:
                if not isinstance(data, dict) or "alert_id" not in data:
                    logger.error(
                        "Invalid data format received in save_alert_by_id event"
                    )
                    return {
                        "success": False,
                        "error": "Invalid data format: alert_id required",
                    }

                alert_id = data["alert_id"]

                # Initialize the alert state manager if not already done
                alertutils.initialize_alert_state()

                # Save the alert by ID
                success = alertutils.alert_state_manager.save_alert_by_id(alert_id)

                if success:
                    logger.debug("Successfully saved alert %s", alert_id)
                    return {"success": True}
                else:
                    logger.error(f"Failed to save alert {alert_id}")
                    return {"success": False, "error": "Failed to save alert"}

            except Exception as e:
                logger.error(f"Error saving alert by ID: {str(e)}", exc_info=True)
                return {"success": False, "error": str(e)}

        @self.socketio.on("get_stored_alerts")
        @self._hub_alert_state_serialized
        def handle_get_stored_alerts(data=None):
            """
            Handle get_stored_alerts websocket event to retrieve completed/stored alerts

            Returns:
                dict: Dictionary of stored alerts
            """
            try:
                # Initialize the alert state manager if not already done
                alertutils.initialize_alert_state()

                # Get stored alerts
                result = alertutils.alert_state_manager.get_stored_alerts()
                logger.debug("Returning %s stored alerts", len(result))

                return result
            except Exception as e:
                logger.error(f"Error getting stored alerts: {str(e)}", exc_info=True)
                return {}

    def _register_service_data_events(self) -> None:
        """Twitch API calls for overlays, PlayStation and Steam data."""

        @self.socketio.on("twitch_api_proxy")
        def handle_twitch_api_proxy(data):
            """
            Handle twitch_api_proxy websocket event.
            Allows client to make generic calls to the Twitch API.

            Args:
                data (dict): Dictionary containing:
                    - url (str): The full Twitch API URL to call.
                    - method (str, optional): HTTP method (GET, POST, etc.). Defaults to "GET".
                    - params (dict, optional): Query parameters.
                    - json_data (dict, optional): JSON body for the request.
            """
            # Store the client session ID before entering the thread
            client_sid = request.sid
            logger.debug("Received twitch_api_proxy request: %s", data)
            try:
                if not isinstance(data, dict) or "url" not in data:
                    logger.error(
                        "Invalid data format for twitch_api_proxy: 'url' is required."
                    )
                    self.safe_emit(
                        "twitch_api_proxy_response",
                        {
                            "error": "Invalid data format: 'url' is required.",
                            "success": False,
                        },
                        to=client_sid,
                    )
                    return

                url = data["url"]
                if not _is_twitch_helix_url(url):
                    self.safe_emit(
                        "twitch_api_proxy_response",
                        {
                            "error": "url must be https://api.twitch.tv/…",
                            "success": False,
                        },
                        to=client_sid,
                    )
                    return
                method = str(data.get("method") or "GET").upper()
                params = data.get("params")
                json_payload = data.get(
                    "json_data"
                )  # Renamed to avoid conflict with aiohttp's 'json' parameter if passed directly

                async def handle_request():
                    try:
                        if not twitch.twitch_api:
                            logger.error(
                                "Twitch API module not initialized or twitch_api instance not found."
                            )
                            self.safe_emit(
                                "twitch_api_proxy_response",
                                {
                                    "error": "Twitch API not initialized.",
                                    "success": False,
                                },
                                to=client_sid,
                            )
                            return

                        from .dataobjects import state_manager

                        twitch_data = state_manager.get_twitch_data()

                        if (
                            not twitch_data
                            or not twitch_data.auth_token
                            or not twitch_data.client_id
                        ):
                            logger.warning(
                                "Twitch API not authenticated - no valid tokens in state manager"
                            )
                            self.safe_emit(
                                "twitch_api_proxy_response",
                                {
                                    "error": "Twitch authentication required.",
                                    "success": False,
                                },
                                to=client_sid,
                            )
                            return

                        if (
                            twitch.twitch_api.auth_token != twitch_data.auth_token
                            or twitch.twitch_api.client_id != twitch_data.client_id
                            or twitch.twitch_api.client_secret
                            != twitch_data.client_secret
                            or twitch.twitch_api.refresh_token
                            != twitch_data.refresh_token
                        ):
                            logger.debug(
                                "Updating Twitch API instance with current state manager data for proxy call"
                            )
                            twitch.twitch_api.auth_token = twitch_data.auth_token
                            twitch.twitch_api.client_id = twitch_data.client_id
                            twitch.twitch_api.client_secret = twitch_data.client_secret
                            twitch.twitch_api.refresh_token = twitch_data.refresh_token
                            if twitch_data.token_expiry:
                                try:
                                    twitch.twitch_api.token_expiry = (
                                        datetime.fromisoformat(twitch_data.token_expiry)
                                    )
                                except ValueError:
                                    logger.warning(
                                        "Invalid token expiry format in state manager: %s",
                                        twitch_data.token_expiry,
                                    )
                                    twitch.twitch_api.token_expiry = None

                        original_auth_token = twitch.twitch_api.auth_token
                        original_refresh_token = twitch.twitch_api.refresh_token

                        api_response = await twitch.twitch_api.generic_api_call(
                            url=url,
                            method=method,
                            params=params,
                            json_data=json_payload,
                        )

                        if (
                            twitch.twitch_api.auth_token != original_auth_token
                            or twitch.twitch_api.refresh_token != original_refresh_token
                        ):
                            logger.info(
                                "Tokens were refreshed during API proxy call - syncing to state manager"
                            )
                            try:
                                refreshed_twitch_data = {
                                    "client_id": twitch.twitch_api.client_id,
                                    "client_secret": twitch.twitch_api.client_secret,
                                    "auth_token": twitch.twitch_api.auth_token,
                                    "refresh_token": twitch.twitch_api.refresh_token,
                                    "user_id": twitch.twitch_api.user_id,
                                    "token_expiry": (
                                        twitch.twitch_api.token_expiry.isoformat()
                                        if twitch.twitch_api.token_expiry
                                        else ""
                                    ),
                                    "current_category": twitch_data.current_category,
                                }
                                state_manager.set_twitch_data(refreshed_twitch_data)
                                save_success = state_manager.save_changes()
                                if save_success:
                                    logger.info(
                                        "Successfully synced refreshed tokens from API proxy call to state manager"
                                    )
                                else:
                                    logger.warning(
                                        "Failed to save refreshed tokens from API proxy call to state manager"
                                    )
                            except Exception as sync_error:
                                logger.error(
                                    "Error syncing refreshed tokens from API proxy call: %s",
                                    sync_error,
                                    exc_info=True,
                                )

                        logger.debug(
                            "Twitch API proxy call successful for URL: %s", url
                        )
                        self.safe_emit(
                            "twitch_api_proxy_response",
                            {"success": True, "data": api_response},
                            to=client_sid,
                        )

                    except Exception as e:
                        logger.error(
                            "Error in async twitch_api_proxy handler: %s",
                            e,
                            exc_info=True,
                        )
                        self.safe_emit(
                            "twitch_api_proxy_response",
                            {"error": str(e), "success": False},
                            to=client_sid,
                        )

                self._submit_twitch_api_coro(handle_request())

            except Exception as e:
                logger.error(f"Error in twitch_api_proxy: {str(e)}", exc_info=True)
                self.safe_emit(
                    "twitch_api_proxy_response",
                    {"error": str(e), "success": False},
                    to=client_sid,
                )

        @self.socketio.on("get_psn_data")
        def handle_get_psn_data(
            data=None,
        ):  # data arg can be used for future specific requests
            """
            Handle get_psn_data websocket event.
            Retrieves the latest PSN data from StateManager and sends it to the client.
            """
            client_sid = request.sid
            psn_debug = logger.isEnabledFor(logging.DEBUG)
            logger.debug(
                "=== WEB ENGINE: Received get_psn_data request from %s ===", client_sid
            )
            logger.debug("Request data: %s", data)
            logger.debug("Request timestamp: %s", datetime.now().isoformat())

            try:
                logger.debug("Attempting to get live PSN data from state manager...")
                live_psn_data = state_manager.get_live_psn_data()
                if psn_debug:
                    logger.debug("Live PSN data retrieved: %s", live_psn_data)

                if live_psn_data:
                    from .psn_service import _public_psn_payload

                    psn_data_dict = _public_psn_payload(live_psn_data)
                    if psn_debug:
                        logger.debug("PSN data converted to dict: %s", psn_data_dict)
                        logger.debug("PSN data dict keys: %s", list(psn_data_dict.keys()))

                        # Log specific fields that the template is looking for
                        logger.debug("=== PSN Data Fields for Trophies Template ===")
                        logger.debug(
                            "  - current_game_name: %s", psn_data_dict.get('current_game_name')
                        )
                        logger.debug(
                            "  - current_game_art_url: %s", psn_data_dict.get('current_game_art_url')
                        )
                        logger.debug(
                            "  - current_game_trophies: %s", psn_data_dict.get('current_game_trophies')
                        )
                        logger.debug(
                            "  - trophy_counts: %s", psn_data_dict.get('trophy_counts')
                        )
                        logger.debug(
                            "  - current_game_progress: %s", psn_data_dict.get('current_game_progress')
                        )

                    self.socketio.emit("psn_data_update", psn_data_dict, to=client_sid)
                    logger.debug("Successfully sent psn_data_update to %s", client_sid)
                    logger.debug(
                        "Data sent - Current game: %s", live_psn_data.current_game_name
                    )
                else:
                    logger.warning("No live PSN data available - sending default data")
                    # Send a default/empty state if no data is available
                    from .psn_service import _public_psn_payload

                    default_data_dict = _public_psn_payload(PSNData())
                    if psn_debug:
                        logger.debug("Default PSN data dict: %s", default_data_dict)
                    self.socketio.emit(
                        "psn_data_update", default_data_dict, to=client_sid
                    )
                    logger.debug(
                        "Sent default psn_data_update to %s as no live data was available.", client_sid
                    )

                logger.debug("=== WEB ENGINE: get_psn_data handling complete ===")
                return True  # Acknowledge successful handling
            except Exception as e:
                logger.error(f"=== WEB ENGINE: Error handling get_psn_data ===")
                logger.error(f"Error details: {str(e)}", exc_info=True)
                logger.error(f"Client: {client_sid}")
                logger.error(f"Timestamp: {datetime.now().isoformat()}")
                # Optionally emit an error event back to the client
                self.socketio.emit("psn_data_error", {"error": str(e)}, to=client_sid)
                return False

        @self.socketio.on("get_steam_data")
        def handle_get_steam_data(data=None):
            """Send the latest Steam state (profile, game, achievements) to the requesting overlay."""
            client_sid = request.sid
            try:
                from .steam_data import SteamData
                from .steamapi import public_payload

                live = state_manager.get_live_steam_data() or SteamData()
                self.socketio.emit("steam_data_update", public_payload(live), to=client_sid)
                return True
            except Exception as e:
                logger.error("Error handling get_steam_data: %s", e, exc_info=True)
                self.socketio.emit("steam_data_error", {"error": str(e)}, to=client_sid)
                return False

    def _register_overlay_state_events(self) -> None:
        """Pause and mute, and the current state for overlays that just loaded."""

        @self.socketio.on("pause-loaded")
        def handle_pause_loaded():
            """
            Handle pause-loaded websocket event.
            Emitted by pausedalerts template when it loads.
            """
            client_sid = request.sid
            logger.debug("Pause alerts template loaded from %s", client_sid)
            # Send current pause status to the newly loaded template
            global ALERTS_PAUSED
            self.socketio.emit(
                "pause_status_update", {"paused": ALERTS_PAUSED}, to=client_sid
            )

        @self.socketio.on("get_pause_status")
        def handle_get_pause_status():
            """
            Handle get_pause_status websocket event.
            Returns the current pause status to the requesting client.
            """
            client_sid = request.sid
            global ALERTS_PAUSED
            logger.debug("Received get_pause_status request from %s", client_sid)
            self.socketio.emit(
                "pause_status_update", {"paused": ALERTS_PAUSED}, to=client_sid
            )
            return {"paused": ALERTS_PAUSED}

        @self.socketio.on("archipelago_request_backlog")
        def handle_archipelago_request_backlog(data=None):
            """Replay the Archipelago feed's recent lines and status to a refreshed overlay."""
            client_sid = request.sid
            try:
                from .archipelago_service import get_archipelago_service

                svc = get_archipelago_service()
                payload = {"messages": svc.get_backlog(), "status": svc.snapshot()}
                self.safe_emit("archipelago_backlog", payload, to=client_sid)
                return payload
            except Exception as e:
                logger.debug("archipelago_request_backlog failed: %s", e)
                return {}

        @self.socketio.on("giveaway_request_state")
        def handle_giveaway_request_state(data=None):
            """Replay current giveaway overlay state on connect/refresh."""
            client_sid = request.sid
            try:
                from .giveaway_manager import get_giveaway_manager

                snapshot = get_giveaway_manager().get_overlay_state()
                self.safe_emit("giveaway_sync", snapshot, to=client_sid)
                return snapshot
            except Exception as e:
                logger.debug("giveaway_request_state failed: %s", e)
                return {}

        @self.socketio.on("game_tracker_request_games")
        def handle_game_tracker_request_games(data=None):
            """Send the asking overlay its games (with goals) as one game_tracker_games.

            ``data``: ``{"mode": "selected" | "backlog" | "current", "keys": ["psn:NPWR..._00", "steam:<app ID>"]}``.
            """
            client_sid = request.sid
            try:
                from .game_tracker.service import get_service

                data = data if isinstance(data, dict) else {}
                mode = str(data.get("mode") or "selected").lower()
                keys = data.get("keys") or []
                if isinstance(keys, str):
                    keys = keys.replace("\n", ",").split(",")
                keys = [str(k).strip() for k in keys if str(k).strip()][:50]
                games = self._run_off_hub(get_service().games_payload, mode, keys)
                self.safe_emit("game_tracker_games", {"mode": mode, "keys": keys, "games": games}, to=client_sid)
                return True
            except Exception as e:
                logger.debug("game_tracker_request_games failed: %s", e)
                return False

        @self.socketio.on("twitch_goal_request_state")
        def handle_twitch_goal_request_state(data=None):
            """Send the asking overlay one twitch_goal_sync per active Twitch goal."""
            try:
                from .twitch_goals import send_state

                send_state(request.sid)
                return True
            except Exception as e:
                logger.debug("twitch_goal_request_state failed: %s", e)
                return False

        @self.socketio.on("hype_train_request_state")
        def handle_hype_train_request_state(data=None):
            """Send the running hype train (or that none runs) to a train meter that just loaded."""
            try:
                state = self._hype_train.current()
                self.safe_emit("hype_train_sync", state, to=request.sid)
                return state
            except Exception as e:
                logger.debug("hype_train_request_state failed: %s", e)
                return {}

        @self.socketio.on("poll_request_state")
        def handle_poll_request_state(data=None):
            """Replay the poll snapshot for the overlay's template."""
            client_sid = request.sid
            template = ""
            if isinstance(data, dict):
                template = str(data.get("template") or "").strip()
            try:
                from .poll_manager import get_poll_manager

                snapshot = get_poll_manager().get_overlay_state(template)
                self.safe_emit("poll_sync", snapshot, to=client_sid)
                return snapshot
            except Exception as e:
                logger.debug("poll_request_state failed: %s", e)
                return {}

        @self.socketio.on("prediction_request_state")
        def handle_prediction_request_state(data=None):
            """Replay the prediction snapshot for the overlay's template."""
            client_sid = request.sid
            template = ""
            if isinstance(data, dict):
                template = str(data.get("template") or "").strip()
            try:
                from .prediction_manager import get_prediction_manager

                snapshot = get_prediction_manager().get_overlay_state(template)
                self.safe_emit("prediction_sync", snapshot, to=client_sid)
                return snapshot
            except Exception as e:
                logger.debug("prediction_request_state failed: %s", e)
                return {}

        @self.socketio.on("set_pause_status")
        def handle_set_pause_status(data):
            """
            Handle set_pause_status websocket event.
            Allows clients to set the pause status.

            Args:
                data (dict): Dictionary containing:
                    - paused (bool): Whether alerts should be paused
            """
            global ALERTS_PAUSED
            logger.debug("set_pause_status called")
            if _reject_non_localhost_socket():
                return {"success": False, "error": "forbidden"}
            try:
                if not isinstance(data, dict) or "paused" not in data:
                    logger.error(
                        "Invalid data format received in set_pause_status event"
                    )
                    return {
                        "success": False,
                        "error": "Invalid data format: paused boolean required",
                    }

                new_status = bool(data["paused"])
                old_status = ALERTS_PAUSED
                set_alerts_paused(new_status)
                logger.debug("ALERTS_PAUSED set to %s", ALERTS_PAUSED)

                logger.debug(
                    "Pause status changed from %s to %s by %s", old_status, new_status, request.sid
                )

                # Broadcast the status change to all connected clients
                if new_status:
                    self.socketio.emit("alerts_paused", {"paused": True})
                else:
                    self.socketio.emit("alerts_resumed", {"paused": False})
                # Also send the general status update
                self.socketio.emit("pause_status_update", {"paused": new_status})
                return {"success": True, "paused": new_status}
            except Exception as e:
                logger.error(f"Error setting pause status: {str(e)}", exc_info=True)
                return {"success": False, "error": str(e)}

        @self.socketio.on("get_mute_status")
        def handle_get_mute_status():
            """Return the current mute status to the requesting client."""
            client_sid = request.sid
            global ALERTS_MUTED
            logger.debug("Received get_mute_status request from %s", client_sid)
            self.socketio.emit(
                "mute_status_update", {"muted": ALERTS_MUTED}, to=client_sid
            )
            return {"muted": ALERTS_MUTED}

        @self.socketio.on("set_mute_status")
        def handle_set_mute_status(data):
            """Allow clients to set the alert audio mute status."""
            global ALERTS_MUTED
            if _reject_non_localhost_socket():
                return {"success": False, "error": "forbidden"}
            try:
                if not isinstance(data, dict) or "muted" not in data:
                    logger.error(
                        "Invalid data format received in set_mute_status event"
                    )
                    return {
                        "success": False,
                        "error": "Invalid data format: muted boolean required",
                    }

                new_status = bool(data["muted"])
                old_status = ALERTS_MUTED
                ALERTS_MUTED = new_status
                logger.debug(
                    "Mute status changed from %s to %s by %s", old_status, new_status, request.sid
                )

                self.socketio.emit("mute_status_update", {"muted": new_status})
                _sync_mute_button_state()
                broadcast_alert_queue_state()
                return {"success": True, "muted": new_status}
            except Exception as e:
                logger.error(f"Error setting mute status: {str(e)}", exc_info=True)
                return {"success": False, "error": str(e)}

    def _register_spotify_events(self) -> None:
        """Spotify data, sign-in and settings."""

        @self.socketio.on("get_spotify_data")
        def handle_get_spotify_data(data=None):
            """
            Handle get_spotify_data websocket event.
            Retrieves the current Spotify data from StateManager and sends it to the client.
            """
            logger.debug("Received get_spotify_data request from %s", request.sid)
            try:
                from .system_media import get_system_media

                # Spotify, or another player on this computer (Settings > Now Playing).
                spotify_data_dict = get_system_media().payload()
                self.socketio.emit(
                    "spotify_data_update", spotify_data_dict, to=request.sid
                )
                logger.debug(
                    "Sent spotify_data_update to %s: %s", request.sid, spotify_data_dict.get("track_name")
                )
                return True
            except Exception as e:
                logger.error(
                    f"Error handling get_spotify_data: {str(e)}", exc_info=True
                )
                self.socketio.emit(
                    "spotify_data_error", {"error": str(e)}, to=request.sid
                )
                return False

        @self.socketio.on("spotify_oauth_start")
        def handle_spotify_oauth_start(data=None):
            """
            Handle spotify_oauth_start websocket event.
            Starts the Spotify OAuth flow and returns the authorization URL.
            """
            logger.debug("Received spotify_oauth_start request from %s", request.sid)
            try:
                from . import spotify

                auth_url = spotify.trigger_oauth_flow()
                if auth_url:
                    self.socketio.emit(
                        "spotify_oauth_url", {"url": auth_url}, to=request.sid
                    )
                    logger.debug("Sent Spotify OAuth URL to %s", request.sid)
                    return {"success": True, "url": auth_url}
                else:
                    self.socketio.emit(
                        "spotify_oauth_error",
                        {"error": "Failed to generate OAuth URL"},
                        to=request.sid,
                    )
                    return {"success": False, "error": "Failed to generate OAuth URL"}
            except Exception as e:
                logger.error(
                    f"Error handling spotify_oauth_start: {str(e)}", exc_info=True
                )
                self.socketio.emit(
                    "spotify_oauth_error", {"error": str(e)}, to=request.sid
                )
                return {"success": False, "error": str(e)}

        @self.socketio.on("spotify_oauth_complete")
        def handle_spotify_oauth_complete(data):
            """
            Handle spotify_oauth_complete websocket event.
            Completes the Spotify OAuth flow with the provided authorization code.

            Args:
                data (dict): Dictionary containing:
                    - code (str): The authorization code from Spotify
            """
            logger.debug("Received spotify_oauth_complete request from %s", request.sid)
            try:
                if not isinstance(data, dict) or "code" not in data:
                    logger.error(
                        "Invalid data format received in spotify_oauth_complete event"
                    )
                    self.socketio.emit(
                        "spotify_oauth_error",
                        {"error": "Invalid data format: code required"},
                        to=request.sid,
                    )
                    return {
                        "success": False,
                        "error": "Invalid data format: code required",
                    }

                from . import spotify

                success = spotify.complete_oauth_with_code(data["code"])
                if success:
                    self.socketio.emit(
                        "spotify_oauth_success",
                        {"message": "Successfully connected to Spotify"},
                        to=request.sid,
                    )
                    logger.info(
                        f"Spotify OAuth completed successfully for {request.sid}"
                    )
                    return {"success": True}
                else:
                    self.socketio.emit(
                        "spotify_oauth_error",
                        {"error": "Failed to complete OAuth flow"},
                        to=request.sid,
                    )
                    return {"success": False, "error": "Failed to complete OAuth flow"}
            except Exception as e:
                logger.error(
                    f"Error handling spotify_oauth_complete: {str(e)}", exc_info=True
                )
                self.socketio.emit(
                    "spotify_oauth_error", {"error": str(e)}, to=request.sid
                )
                return {"success": False, "error": str(e)}

        @self.socketio.on("update_spotify_settings")
        def handle_update_spotify_settings(data):
            """
            Handle update_spotify_settings websocket event.
            Updates Spotify settings through the Spotify module.

            Args:
                data (dict): Dictionary containing Spotify settings to update
            """
            logger.debug("Received update_spotify_settings request from %s", request.sid)
            try:
                if not isinstance(data, dict):
                    logger.error(
                        "Invalid data format received in update_spotify_settings event"
                    )
                    return {
                        "success": False,
                        "error": "Invalid data format: dictionary required",
                    }

                from . import spotify

                # Extract settings
                client_id = data.get("client_id", "")
                client_secret = data.get("client_secret", "")

                # Update settings
                spotify.update_spotify_settings(
                    client_id=client_id, client_secret=client_secret
                )

                logger.debug("Updated Spotify settings for %s", request.sid)
                return {"success": True}
            except Exception as e:
                logger.error(
                    f"Error handling update_spotify_settings: {str(e)}", exc_info=True
                )
                return {"success": False, "error": str(e)}

        @self.socketio.on("get_spotify_status")
        def handle_get_spotify_status(data=None):
            """
            Handle get_spotify_status websocket event.
            Returns the current Spotify connection status.
            """
            logger.debug("Received get_spotify_status request from %s", request.sid)
            try:
                from . import spotify

                # Connectivity probes can block for seconds: off the hub.
                status = self._run_off_hub(spotify.get_spotify_status)
                self.socketio.emit("spotify_status_update", status, to=request.sid)
                logger.debug(
                    "Sent Spotify status to %s: %s", request.sid, status['status']
                )
                return status
            except Exception as e:
                logger.error(
                    f"Error handling get_spotify_status: {str(e)}", exc_info=True
                )
                self.socketio.emit(
                    "spotify_status_error", {"error": str(e)}, to=request.sid
                )
                return {"success": False, "error": str(e)}

    def _register_activity_feed_events(self) -> None:
        """Twitch data and the activity feed dock."""

        @self.socketio.on("get_twitch_data")
        def handle_get_twitch_data(data=None):
            """
            Handle get_twitch_data websocket event.
            Retrieves the current Twitch data from StateManager and sends it to the client.
            """
            logger.debug("Received get_twitch_data request from %s", request.sid)
            try:
                from .dataobjects import state_manager

                # Get current Twitch data from state manager
                twitch_data = state_manager.get_twitch_data()

                if twitch_data:
                    # Convert dataclass to dict for JSON serialization
                    import dataclasses

                    twitch_data_dict = dataclasses.asdict(twitch_data)
                    # Remove sensitive fields before sending
                    sensitive_fields = ["auth_token", "refresh_token", "client_secret"]
                    for field in sensitive_fields:
                        if field in twitch_data_dict:
                            twitch_data_dict[field] = ""

                    self.socketio.emit(
                        "twitch_data_update", twitch_data_dict, to=request.sid
                    )
                    logger.debug(
                        "Sent twitch_data_update to %s: Current category %s", request.sid, twitch_data.current_category
                    )
                else:
                    # Send empty data if no data is available
                    import dataclasses

                    from .dataobjects import TwitchData

                    default_data_dict = dataclasses.asdict(TwitchData())
                    self.socketio.emit(
                        "twitch_data_update", default_data_dict, to=request.sid
                    )
                    logger.debug("Sent default twitch_data_update to %s", request.sid)
                return True
            except Exception as e:
                logger.error(f"Error handling get_twitch_data: {str(e)}", exc_info=True)
                self.socketio.emit(
                    "twitch_data_error", {"error": str(e)}, to=request.sid
                )
                return False

        @self.socketio.on("activity_feed_person_events")
        def handle_activity_feed_person_events(data):
            """Rows behind one By person card, for the dock's person dialog."""
            try:
                user = str((data or {}).get("user") or "") if isinstance(data, dict) else ""
                from .uiwindows.activity_feed import _json_ready, person_rows_payload

                # Stored-alert scan: off the hub, like get_condensed_view_alerts (WE-42).
                return _json_ready(self._run_off_hub(person_rows_payload, user))
            except Exception as e:
                logger.error("Error handling activity_feed_person_events: %s", e, exc_info=True)
                return {"success": False, "user": "", "rows": [], "error": str(e)}

        @self.socketio.on("get_condensed_view_alerts")
        def handle_get_condensed_view_alerts(data):
            """
            Handle get_condensed_view_alerts websocket event.
            Returns already-grouped condensed lines for the overlay.

            Args:
                data (dict): Dictionary containing:
                    - hours (int|str): Number of hours to look back
                    - filters (dict, optional): Overlay filter checkbox state
            """
            logger.debug(
                "Received get_condensed_view_alerts request from %s", request.sid
            )
            hours = 12
            try:
                if not isinstance(data, dict):
                    logger.error(
                        "Invalid data format received in get_condensed_view_alerts event"
                    )
                    return {
                        "success": False,
                        "error": "Invalid data format: dictionary required",
                        "groups": [],
                        "historical_count": 0,
                        "hours": hours,
                    }

                from modules.uiwindows.activity_feed import (
                    build_condensed_overlay_payload,
                    normalize_filter_state,
                    parse_condensed_historical_hours,
                    view_manager,
                )

                raw_hours = data.get("hours")
                # No hours from the dock: App Settings → Activity Feed → "By person" window.
                hours = parse_condensed_historical_hours(raw_hours) if raw_hours not in (None, "") else None
                raw_filters = data.get("filters")
                if isinstance(raw_filters, dict):
                    filters = normalize_filter_state(raw_filters)
                else:
                    filters = self._run_off_hub(view_manager.load)["filters"]
                search = data.get("search")
                if search is not None:
                    search = str(search)

                logger.debug(
                    "Loading condensed view groups for past %s hours", hours
                )

                # Uncached database scan + grouping: keep it off the gevent hub.
                response = self._run_off_hub(
                    functools.partial(
                        build_condensed_overlay_payload,
                        hours=hours,
                        filter_state=filters,
                        search=search,
                    )
                )
                hours = response.get("hours", hours)

                self.socketio.emit("condensed_view_alerts", response, to=request.sid)
                logger.debug(
                    "Sent %s condensed groups (%s alerts) to %s",
                    response.get("user_count", 0),
                    response.get("alert_count", 0),
                    request.sid,
                )
                return response

            except Exception as e:
                logger.error(
                    f"Error handling get_condensed_view_alerts: {str(e)}", exc_info=True
                )
                error_response = {
                    "success": False,
                    "error": str(e),
                    "groups": [],
                    "historical_count": 0,
                    "hours": hours,
                }
                self.socketio.emit(
                    "condensed_view_alerts", error_response, to=request.sid
                )
                return error_response

        @self.socketio.on("get_activity_feed_view")
        def handle_get_activity_feed_view(data=None):
            """Send the shared activity-feed view and the alerts that belong on it."""
            sid = request.sid
            logger.debug("Received get_activity_feed_view from %s", sid)
            try:
                from modules.uiwindows.activity_feed import publish_activity_feed_view

                # Loads stored alerts from the database on first use and takes
                # native locks: run it on a worker thread, never on the hub.
                snapshot = self._run_off_hub(
                    functools.partial(publish_activity_feed_view, to=sid)
                )
                return {"success": True, "view": snapshot}
            except Exception as exc:
                logger.error(
                    "Error handling get_activity_feed_view: %s", exc, exc_info=True
                )
                self.socketio.emit(
                    "activity_feed_view",
                    {"success": False, "error": str(exc)},
                    to=request.sid,
                )
                return {"success": False, "error": str(exc)}

        @self.socketio.on("set_activity_feed_view")
        def handle_set_activity_feed_view(data):
            """Apply a display change from the overlay to both feeds."""
            logger.debug("Received set_activity_feed_view from %s", request.sid)
            if _reject_non_localhost_socket():
                return {"success": False, "error": "forbidden"}
            try:
                if not isinstance(data, dict):
                    return {
                        "success": False,
                        "error": "Invalid data format: dictionary required",
                    }
                from modules.uiwindows.activity_feed import view_manager

                # update() loads and saves the view (a database write): off the hub (WE-42).
                snapshot = self._run_off_hub(view_manager.update, data)
                return {"success": True, "view": snapshot}
            except Exception as exc:
                logger.error(
                    "Error handling set_activity_feed_view: %s", exc, exc_info=True
                )
                return {"success": False, "error": str(exc)}

        @self.socketio.on("get_activity_feed_settings")
        def handle_get_activity_feed_settings(data=None):
            """Feed look settings (App Settings → Activity Feed) for a dock that connected."""
            try:
                from modules.uiwindows.activity_feed import broadcast_feed_settings

                return {"success": True, "settings": broadcast_feed_settings(to=request.sid)}
            except Exception as exc:
                logger.error("Error handling get_activity_feed_settings: %s", exc, exc_info=True)
                return {"success": False, "error": str(exc)}

        @self.socketio.on("activity_feed_open_settings")
        def handle_activity_feed_open_settings(data=None):
            """Dock "Open in Mycelian": show Settings → App Settings → Activity Feed."""
            if _reject_non_localhost_socket():
                return {"success": False, "error": "forbidden"}
            try:
                from modules.uiwindows.activity_feed import open_feed_settings

                open_feed_settings()
                return {"success": True}
            except Exception as exc:
                logger.error("Error handling activity_feed_open_settings: %s", exc, exc_info=True)
                return {"success": False, "error": str(exc)}

        @self.socketio.on("activity_feed_replay_alert")
        @self._hub_alert_state_serialized
        def handle_activity_feed_replay_alert(data):
            """Replay a stored alert (dock row click). Returns alertutils.replay_alert's
            {ok, reason, new_alert_id} plus legacy "success"/"error"."""
            if _reject_non_localhost_socket():
                return {"ok": False, "success": False, "reason": "forbidden", "error": "forbidden"}
            alert_id = data.get("alert_id") if isinstance(data, dict) else None
            try:
                from modules import alertutils

                result = dict(alertutils.replay_alert(alert_id))
            except Exception as e:
                logger.error(
                    "Error handling activity_feed_replay_alert: %s", e, exc_info=True
                )
                result = {"ok": False, "reason": "error", "new_alert_id": None}
            result["success"] = bool(result.get("ok"))
            if not result["success"]:
                result["error"] = result.get("reason") or "error"
            logger.info(
                "Activity feed replay %s: %s", alert_id, result.get("reason")
            )
            return result

        @self.socketio.on("skip_alert")
        def handle_skip_alert(data=None):
            """Skip control from overlays / Spore Studio (skip_alert action)."""
            if _reject_non_localhost_socket():
                return {"ok": False, "success": False, "reason": "forbidden"}
            try:
                return skip_alert_from_payload(data, source="skip_alert")
            except Exception as e:
                logger.error("Error handling skip_alert: %s", e, exc_info=True)
                return {"ok": False, "success": False, "reason": "error"}

    def _register_stream_tool_events(self) -> None:
        """Q&A, songs, games, bingo, queue, ads and the other stream tools."""

        @self.socketio.on("qa_request_state")
        def handle_qa_request_state(data=None):
            """Replay the Q&A overlay state (qa_update) to an overlay that just loaded."""
            client_sid = request.sid
            try:
                from .qa_queue import get_qa_queue

                state = get_qa_queue().overlay_state()
                self.safe_emit("qa_update", state, to=client_sid)
                return state
            except Exception as e:
                logger.debug("qa_request_state failed: %s", e)
                return {}

        @self.socketio.on("qa_control")
        def handle_qa_control(data=None):
            """Q&A from Source Controls / Stream Deck: {op: next | hide | approve_next | clear_queue}."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            op = (data or {}).get("op") if isinstance(data, dict) else data
            if self._is_second_copy_press("qa_control", op):
                return {"ok": False, "reason": "double_press"}
            try:
                from .qa_queue import get_qa_queue

                return get_qa_queue().control(str(op or ""))
            except Exception as e:
                logger.error("Error handling qa_control: %s", e, exc_info=True)
                return {"ok": False, "reason": "error"}

        @self.socketio.on("obs_switch_scene")
        def handle_obs_switch_scene(data=None):
            """A countdown reached zero with "Switch OBS scene at zero" set: {scene: name}."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            scene = str((data or {}).get("scene") or "").strip() if isinstance(data, dict) else ""
            if not scene or len(scene) > 256:
                return {"ok": False, "reason": "no scene"}
            if self._is_preview_page(request.sid):
                return {"ok": False, "reason": "preview"}
            if self._is_second_copy_press("obs_switch_scene", scene):
                return {"ok": True}
            try:
                from .obs_service import obs_service

                if not obs_service.is_connected():
                    logger.info("Countdown wanted OBS scene %r, but OBS is not connected", scene)
                    return {"ok": False, "reason": "obs not connected"}
                obs_service.enqueue_obs_request("set_program_scene", {"scene_name": scene})
                logger.info("Countdown finished: switching OBS to scene %r", scene)
                return {"ok": True}
            except Exception as e:
                logger.error("Error switching OBS scene: %s", e, exc_info=True)
                return {"ok": False, "reason": "error"}

        @self.socketio.on("song_requests_request_state")
        def handle_song_requests_request_state(data=None):
            """Replay the song request overlay state (song_requests_update) to an overlay that just loaded."""
            client_sid = request.sid
            try:
                from .song_requests import get_song_requests

                state = get_song_requests().overlay_state()
                self.safe_emit("song_requests_update", state, to=client_sid)
                return state
            except Exception as e:
                logger.debug("song_requests_request_state failed: %s", e)
                return {}

        @self.socketio.on("spotify_control")
        def handle_spotify_control(data=None):
            """Spotify / song requests from Source Controls and Stream Deck:
            {op: play | pause | toggle | next | previous | sr_skip | sr_clear}."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            op = str((data or {}).get("op") or "") if isinstance(data, dict) else str(data or "")
            if self._is_second_copy_press("spotify_control", op):
                return {"ok": False, "reason": "double_press"}

            def run_op() -> None:
                try:
                    if op in ("sr_skip", "sr_clear"):
                        from .song_requests import get_song_requests

                        result = get_song_requests().control("skip" if op == "sr_skip" else "clear_queue")
                    else:
                        from .spotify import spotify_control

                        ok, message, _info = spotify_control(op)
                        result = {"ok": ok, "message": message}
                    if not result.get("ok"):
                        logger.warning("Spotify control %s failed: %s", op, result.get("message") or result.get("reason"))
                except Exception:
                    logger.error("Spotify control %s failed", op, exc_info=True)

            threading.Thread(target=run_op, name="SpotifyControl", daemon=True).start()
            return {"ok": True}

        @self.socketio.on("stream_health_request")
        def handle_stream_health_request(data=None):
            """The stream-health dock polls this; the answer is the cached snapshot."""
            try:
                from .stream_health import get_stream_health

                return get_stream_health().request()
            except Exception as e:
                logger.debug("stream_health_request failed: %s", e)
                return {}

        @self.socketio.on("instant_replay_request")
        def handle_instant_replay_request(data=None):
            """Instant replay from Source Controls / Stream Deck: {mode: save | last}."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            mode = str((data or {}).get("mode") or "save") if isinstance(data, dict) else "save"
            if self._is_second_copy_press("instant_replay_request", mode):
                return {"ok": False, "reason": "double_press"}
            try:
                from . import instant_replay

                instant_replay.trigger_in_background(mode)
                return {"ok": True}
            except Exception as e:
                logger.error("Error starting instant replay: %s", e, exc_info=True)
                return {"ok": False, "reason": "error"}

        @self.socketio.on("minigame_request_state")
        def handle_minigame_request_state(data=None):
            """Replay the mini-game overlay state (minigame_update) to an overlay that just loaded."""
            client_sid = request.sid
            try:
                from .minigames import get_minigames

                state = get_minigames().overlay_state()
                self.safe_emit("minigame_update", state, to=client_sid)
                return state
            except Exception as e:
                logger.debug("minigame_request_state failed: %s", e)
                return {}

        @self.socketio.on("bingo_request_state")
        def handle_bingo_request_state(data=None):
            """Send the bingo board (bingo_state) to an overlay that just loaded."""
            client_sid = request.sid
            try:
                from .bingo import get_bingo

                state = get_bingo().state()
                self.safe_emit("bingo_state", state, to=client_sid)
                return state
            except Exception as e:
                logger.debug("bingo_request_state failed: %s", e)
                return {}

        @self.socketio.on("livesplit_request_state")
        def handle_livesplit_request_state(data=None):
            """Send the speedrun (livesplit_state) to an overlay that just loaded."""
            client_sid = request.sid
            try:
                from .livesplit_service import get_livesplit_service

                state = get_livesplit_service().state()
                self.safe_emit("livesplit_state", state, to=client_sid)
                return state
            except Exception as e:
                logger.debug("livesplit_request_state failed: %s", e)
                return {}

        def _answer_twitch_data(event, data, look_up):
            """Look something up on Twitch in the background and send it to the overlay that asked."""
            client_sid = request.sid
            request_id = str((data or {}).get("request_id") or "")[:100] if isinstance(data, dict) else ""

            def work():
                try:
                    self.safe_emit(event, {**look_up(), "request_id": request_id}, to=client_sid)
                except Exception as e:
                    logger.debug("%s could not be sent: %s", event, e)

            threading.Thread(target=work, name="OverlayTwitchData", daemon=True).start()

        @self.socketio.on("stream_schedule_request")
        def handle_stream_schedule_request(data=None):
            """The Twitch schedule for a Stream schedule block (stream_schedule_update)."""
            from . import twitch_overlay_data

            fresh = isinstance(data, dict) and data.get("fresh") is True
            _answer_twitch_data("stream_schedule_update", data, lambda: twitch_overlay_data.schedule(fresh))

        @self.socketio.on("clip_list_request")
        def handle_clip_list_request(data=None):
            """The clips a Clip player block asks for (clip_list)."""
            from . import twitch_overlay_data

            _answer_twitch_data("clip_list", data, lambda: twitch_overlay_data.clips(data))

        @self.socketio.on("viewer_pictures_request")
        def handle_viewer_pictures_request(data=None):
            """Profile pictures for the chatters a Chat avatars block shows (viewer_pictures)."""
            from . import alert_images

            data = data if isinstance(data, dict) else {}
            platform = str(data.get("platform") or "").lower()
            _answer_twitch_data("viewer_pictures", data, lambda: {
                "platform": platform, "pictures": alert_images.viewer_pictures(platform, data.get("names"))})

        @self.socketio.on("chat_badges_request")
        def handle_chat_badges_request(data=None):
            """The pictures of Twitch's chat badges for a Chat box block (chat_badges)."""
            from . import alert_images

            _answer_twitch_data("chat_badges", data, lambda: {"badges": alert_images.chat_badges()})

        @self.socketio.on("chat_session_request")
        def handle_chat_session_request(data=None):
            """May a chat overlay put its old lines back (chat_session)? See chat_session.py."""
            client_sid = request.sid
            from_obs = "OBS/" in (request.headers.get("User-Agent") or "")

            def work():
                self.safe_emit("chat_session", chat_session.get_chat_session().answer(data, from_obs), to=client_sid)

            threading.Thread(target=work, name="ChatSessionAnswer", daemon=True).start()

        @self.socketio.on("clip_video_request")
        def handle_clip_video_request(data=None):
            """A video link for one of the streamer's own clips (clip_video), "" when there is none."""
            from . import twitch_overlay_data

            wanted = data.get("clip_id") if isinstance(data, dict) else ""
            _answer_twitch_data("clip_video", data, lambda: {"url": twitch_overlay_data.video_url(wanted)})

        @self.socketio.on("minigame_control")
        def handle_minigame_control(data=None):
            """Mini-games from Source Controls / Stream Deck: {op: trivia | marble_race | bar_race | stop | skip}."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            op = (data or {}).get("op") if isinstance(data, dict) else data
            if self._is_second_copy_press("minigame_control", op):
                return {"ok": False, "reason": "double_press"}
            try:
                from .minigames import get_minigames

                return get_minigames().control(str(op or ""))
            except Exception as e:
                logger.error("Error handling minigame_control: %s", e, exc_info=True)
                return {"ok": False, "reason": "error"}

        @self.socketio.on("viewer_queue_request_state")
        def handle_viewer_queue_request_state(data=None):
            """Replay the viewer queue (viewer_queue_update) to an overlay or dock that just loaded."""
            try:
                from .viewer_queue import get_viewer_queue

                state = get_viewer_queue().state()
                self.safe_emit("viewer_queue_update", state, to=request.sid)
                return state
            except Exception as e:
                logger.debug("viewer_queue_request_state failed: %s", e)
                return {}

        @self.socketio.on("viewer_queue_control")
        def handle_viewer_queue_control(data=None):
            """Viewer queue from the dock / Source Controls / Stream Deck: {op, name?}."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            data = data if isinstance(data, dict) else {"op": data}
            if self._is_second_copy_press("viewer_queue_control", data.get("op"), data.get("name")):
                return {"ok": False, "reason": "double_press"}
            try:
                from .viewer_queue import get_viewer_queue

                return get_viewer_queue().control(str(data.get("op") or ""), data.get("name"))
            except Exception as e:
                logger.error("Error handling viewer_queue_control: %s", e, exc_info=True)
                return {"ok": False, "reason": "error"}

        @self.socketio.on("ad_manager_request")
        def handle_ad_manager_request(data=None):
            """The ad dock and Ad countdown blocks ask for the current ad state."""
            try:
                from .ad_manager import get_ad_manager

                state = get_ad_manager().snapshot()
                self.safe_emit("ad_schedule_update", state, to=request.sid)
                return state
            except Exception as e:
                logger.debug("ad_manager_request failed: %s", e)
                return {}

        @self.socketio.on("ad_manager_control")
        def handle_ad_manager_control(data=None):
            """Snooze the next ad or run one now: {op: snooze | run, length?}."""
            if _reject_non_localhost_socket():
                return {"ok": False, "reason": "forbidden"}
            data = data if isinstance(data, dict) else {"op": data}
            if self._is_second_copy_press("ad_manager_control", data.get("op")):
                return {"ok": False, "reason": "double_press"}
            try:
                from .ad_manager import get_ad_manager

                return get_ad_manager().control(str(data.get("op") or ""), data.get("length"))
            except Exception as e:
                logger.error("Error handling ad_manager_control: %s", e, exc_info=True)
                return {"ok": False, "reason": "error"}

    def _register_live_value_events(self) -> None:
        """Overlays asking what the stream, OBS, the channel and the user's variables are right now."""

        @self.socketio.on("stream_state_request")
        def handle_stream_state_request(data=None):
            """Live or not, the OBS scene, recording and mutes (stream_state)."""
            from . import stream_state

            self.safe_emit("stream_state", stream_state.answer(data), to=request.sid)

        @self.socketio.on("channel_numbers_request")
        def handle_channel_numbers_request(data=None):
            """Followers, viewers, title... (channel_numbers). Asked again every minute while a page shows them."""
            from .overlay_numbers import get_channel_numbers

            names = data.get("names") if isinstance(data, dict) else None
            self.safe_emit("channel_numbers", get_channel_numbers().request(names), to=request.sid)

        @self.socketio.on("overlay_variables_request")
        def handle_overlay_variables_request(data=None):
            """The user's own variables a page shows (overlay_variables), then overlay_variable per change."""
            from . import overlay_numbers

            client_sid = request.sid
            self.safe_emit("overlay_variables", self._run_off_hub(overlay_numbers.variables, data), to=client_sid)

    def _register_queue_and_route_events(self) -> None:
        """The alert queue and overlay route checks."""

        @self.socketio.on("activity_feed_skip_alert")
        def handle_activity_feed_skip_alert(data=None):
            """Dock Skip: {alert_id} skips that alert (playing or queued); no id / type
            "current" skips the playing one. Returns skip_current_alert's result."""
            if _reject_non_localhost_socket():
                return {"ok": False, "success": False, "reason": "forbidden"}
            try:
                return skip_alert_from_payload(data, source="activity_feed")
            except Exception as e:
                logger.error(
                    "Error handling activity_feed_skip_alert: %s", e, exc_info=True
                )
                return {"ok": False, "success": False, "reason": "error"}

        @self.socketio.on("get_alert_queue_state")
        def handle_get_alert_queue_state(data=None):
            state = get_alert_queue_state()
            try:
                self.socketio.emit(ALERT_QUEUE_STATE_EVENT, state, to=request.sid)
            except Exception as e:
                logger.debug("get_alert_queue_state emit failed: %s", e)
            return state

        @self.socketio.on("alert_started")
        def handle_alert_started(data=None):
            """Overlay-reported run time of the playing alert ({queue_seq, duration_ms})."""
            if not isinstance(data, dict):
                return
            try:
                seq = int(data.get("queue_seq"))
            except (TypeError, ValueError):
                return
            if seq < 0 or self._is_preview_page(request.sid):
                return
            from .alert_processor import note_current_alert_duration

            note_current_alert_duration(seq, data.get("duration_ms"))

        @self.socketio.on("get_route_info")
        def handle_get_route_info(data=None):
            """
            Handle get_route_info websocket event.
            Returns detailed information about registered template routes.
            """
            logger.debug("Received get_route_info request from %s", request.sid)
            try:
                route_info = self.get_registered_template_routes()
                self.socketio.emit("route_info_update", route_info, to=request.sid)
                logger.debug(
                    "Sent route info to %s: %s routes", request.sid, route_info['total_routes']
                )
                return route_info
            except Exception as e:
                logger.error(f"Error handling get_route_info: {str(e)}", exc_info=True)
                error_response = {"success": False, "error": str(e)}
                self.socketio.emit("route_info_error", error_response, to=request.sid)
                return error_response

        @self.socketio.on("force_route_resync")
        def handle_force_route_resync(data=None):
            """
            Handle force_route_resync websocket event.
            Forces a complete resynchronization of template routes.
            """
            if _reject_non_localhost_socket():
                return {"success": False, "error": "Forbidden"}
            logger.debug("Received force_route_resync request from %s", request.sid)
            try:
                logger.info("Force route resync triggered by client")

                success = self.force_route_resync()

                if success:
                    # Get updated route info
                    route_info = self.get_registered_template_routes()

                    # Notify all clients about the resync
                    resync_data = {
                        "timestamp": datetime.now().isoformat(),
                        "manual_resync": True,
                        "route_info": route_info,
                    }

                    self.socketio.emit("route_resync_completed", resync_data)

                    logger.info("Force route resync completed successfully")
                    return {
                        "success": True,
                        "message": "Route resynchronization completed",
                        "route_info": route_info,
                    }
                else:
                    return {"success": False, "error": "Route resynchronization failed"}
            except Exception as e:
                logger.error(
                    f"Error handling force_route_resync: {str(e)}", exc_info=True
                )
                return {"success": False, "error": str(e)}

    def _register_template_events(self) -> None:
        """Chat banner, streamer info, template statistics and logs, Stream Deck template actions."""

        # Chat-specific handlers
        @self.socketio.on("chat_banner_request")
        def handle_chat_banner_request(data=None):
            """Relay a template banner request to every chat overlay."""
            from .chat_banner import emit_chat_banner

            if not isinstance(data, dict):
                data = {}
            if not data.get("source"):
                data = dict(data)
                data["source"] = "template"
            emit_chat_banner(payload=data)

        @self.socketio.on("get-streamer-info")
        def handle_get_streamer_info():
            """
            Handle get-streamer-info websocket event.
            Returns the current streamer information for chat templates.
            """
            client_sid = request.sid
            logger.debug("Received get-streamer-info request from %s", client_sid)
            try:
                from .dataobjects import state_manager

                # Get current Twitch data from state manager
                twitch_data = state_manager.get_twitch_data()
                app_settings = state_manager.get_app_settings()

                if twitch_data and twitch_data.user_id:
                    streamer_info = {
                        "user_id": twitch_data.user_id,
                        "streamer_name": (
                            app_settings.streamer_name
                            if app_settings
                            else "Unknown Streamer"
                        ),
                        "current_category": twitch_data.current_category
                        or "No Category",
                    }
                    try:
                        from . import twitch as twitch_module

                        # GQL/Helix round trip (up to ~15 s offline): wait on a
                        # native worker so other overlays keep being served.
                        icon_urls = self._run_off_hub(
                            twitch_module.fetch_channel_points_currency_icon,
                            str(twitch_data.user_id),
                        )
                        if icon_urls:
                            streamer_info["channel_points_icon"] = icon_urls
                    except Exception as icon_err:
                        logger.debug(
                            "Channel points icon not available for streamer-info: %s",
                            icon_err,
                        )
                    self.socketio.emit("streamer-info", streamer_info, to=client_sid)
                    logger.debug(
                        "Sent streamer info to %s: %s", client_sid, streamer_info['user_id']
                    )
                else:
                    # Send default/empty data if no streamer data is available
                    default_info = {
                        "user_id": None,
                        "streamer_name": (
                            app_settings.streamer_name
                            if app_settings
                            else "Unknown Streamer"
                        ),
                        "current_category": "No Category",
                    }
                    self.socketio.emit("streamer-info", default_info, to=client_sid)
                    logger.debug("Sent default streamer info to %s", client_sid)
                return True
            except Exception as e:
                logger.error(
                    f"Error handling get-streamer-info: {str(e)}", exc_info=True
                )
                self.socketio.emit(
                    "streamer-info-error", {"error": str(e)}, to=client_sid
                )
                return False

        @self.socketio.on("twitch-api-request")
        def handle_twitch_api_request(data):
            """
            Handle twitch-api-request websocket event.
            Proxies Twitch Helix requests for templates.

            Payload:
                - endpoint (str): Full URL, must be https://api.twitch.tv/...
                - method (str, optional): HTTP method (default GET).
                - requestId (str): Client correlation id for twitch-api-response.
                - params (dict, optional): URL query parameters.
                - json_data or json (dict, optional): JSON body for POST/PATCH/PUT.
            """
            client_sid = request.sid
            logger.debug("Received twitch-api-request from %s: %s", client_sid, data)
            request_id = (
                data.get("requestId", "unknown") if isinstance(data, dict) else "unknown"
            )
            try:
                if (
                    not isinstance(data, dict)
                    or "endpoint" not in data
                    or "requestId" not in data
                ):
                    logger.error("Invalid data format for twitch-api-request")
                    response_data = {
                        "success": False,
                        "error": "Invalid data format: endpoint and requestId required",
                        "requestId": request_id,
                    }
                    self.safe_emit(
                        "twitch-api-response", response_data, to=client_sid
                    )
                    return

                request_id = data["requestId"]
                endpoint = str(data["endpoint"]).strip()
                method = str(data.get("method") or "GET").upper()

                if not _is_twitch_helix_url(endpoint):
                    self.safe_emit(
                        "twitch-api-response",
                        {
                            "success": False,
                            "error": "endpoint must be https://api.twitch.tv/…",
                            "requestId": request_id,
                        },
                        to=client_sid,
                    )
                    return

                params = data.get("params")
                if params is not None and not isinstance(params, dict):
                    self.safe_emit(
                        "twitch-api-response",
                        {
                            "success": False,
                            "error": "params must be an object when provided",
                            "requestId": request_id,
                        },
                        to=client_sid,
                    )
                    return
                json_data = data.get("json_data")
                if json_data is None:
                    json_data = data.get("json")
                if json_data is not None and not isinstance(json_data, dict):
                    self.safe_emit(
                        "twitch-api-response",
                        {
                            "success": False,
                            "error": "json_data (or json) must be an object when provided",
                            "requestId": request_id,
                        },
                        to=client_sid,
                    )
                    return
                if not twitch.twitch_api:
                    logger.debug(
                        "Twitch API not initialized yet for API request "
                        "(requestId=%s)",
                        request_id,
                    )
                    response_data = {
                        "success": False,
                        "error": "Twitch API not initialized",
                        "requestId": request_id,
                    }
                    self.safe_emit(
                        "twitch-api-response", response_data, to=client_sid
                    )
                    return

                # Get current Twitch authentication data from state manager
                from .dataobjects import state_manager

                twitch_data = state_manager.get_twitch_data()

                # Check if we have valid authentication credentials from state manager
                if (
                    not twitch_data
                    or not twitch_data.auth_token
                    or not twitch_data.client_id
                ):
                    logger.warning(
                        "Twitch API not authenticated - no valid tokens in state manager"
                    )
                    response_data = {
                        "success": False,
                        "error": "Twitch authentication required",
                        "requestId": request_id,
                    }
                    self.safe_emit(
                        "twitch-api-response", response_data, to=client_sid
                    )
                    return

                # Update the twitch API instance with current state manager data if needed (thread-safe)
                with self._auth_lock:
                    if (
                        twitch.twitch_api.auth_token != twitch_data.auth_token
                        or twitch.twitch_api.client_id != twitch_data.client_id
                        or twitch.twitch_api.client_secret != twitch_data.client_secret
                        or twitch.twitch_api.refresh_token != twitch_data.refresh_token
                    ):
                        logger.debug(
                            "Updating Twitch API instance with current state manager data"
                        )
                        twitch.twitch_api.auth_token = twitch_data.auth_token
                        twitch.twitch_api.client_id = twitch_data.client_id
                        twitch.twitch_api.client_secret = twitch_data.client_secret
                        twitch.twitch_api.refresh_token = twitch_data.refresh_token
                        if twitch_data.token_expiry:
                            try:
                                twitch.twitch_api.token_expiry = datetime.fromisoformat(
                                    twitch_data.token_expiry
                                )
                            except ValueError:
                                pass

                from .twitch import parse_helix_users_login, twitch_user_lookup_allowed

                users_login = parse_helix_users_login(endpoint, params)
                if users_login is not None and not twitch_user_lookup_allowed(
                    users_login
                ):
                    logger.debug(
                        "Skipping twitch-api-request helix/users for login=%r",
                        users_login,
                    )
                    self.safe_emit(
                        "twitch-api-response",
                        {
                            "success": False,
                            "error": "User lookup skipped (anonymous or invalid login)",
                            "requestId": request_id,
                        },
                        to=client_sid,
                    )
                    return

                received_at = time.monotonic()

                async def handle_request():
                    started_at = time.monotonic()
                    try:
                        api_response = await twitch.twitch_api.generic_api_call(
                            url=endpoint,
                            method=method,
                            params=params,
                            json_data=json_data,
                        )
                        response_data = {
                            "success": True,
                            "data": api_response,
                            "requestId": request_id,
                        }
                        self.safe_emit(
                            "twitch-api-response", response_data, to=client_sid
                        )
                        logger.debug("Twitch API request successful for %s", endpoint)
                        self._note_slow_twitch_api_reply(
                            endpoint, received_at, started_at
                        )
                    except Exception as e:
                        err = str(e)
                        if err.startswith(
                            ("Authentication required", "Authentication failed")
                        ):
                            logger.warning(
                                "Twitch API request skipped (%s): %s",
                                endpoint,
                                err,
                            )
                        elif "User lookup skipped" in err:
                            logger.debug(
                                "Twitch API user lookup skipped (%s): %s",
                                endpoint,
                                err,
                            )
                        elif "Network error during API call" in err:
                            try:
                                from .connection_monitor import (
                                    is_internet_available,
                                )

                                offline = not is_internet_available()
                            except Exception:
                                offline = False
                            if offline:
                                logger.warning(
                                    "Twitch API request failed while offline (%s): %s",
                                    endpoint,
                                    err,
                                )
                            else:
                                logger.error(
                                    "Error in async twitch-api-request handler: %s",
                                    e,
                                    exc_info=True,
                                )
                        else:
                            logger.error(
                                "Error in async twitch-api-request handler: %s",
                                e,
                                exc_info=True,
                            )
                        response_data = {
                            "success": False,
                            "error": err,
                            "requestId": request_id,
                        }
                        self.safe_emit(
                            "twitch-api-response", response_data, to=client_sid
                        )

                self._submit_twitch_api_coro(handle_request())

            except Exception as e:
                logger.error(
                    f"Error handling twitch-api-request: {str(e)}", exc_info=True
                )
                response_data = {
                    "success": False,
                    "error": str(e),
                    "requestId": request_id,
                }
                self.safe_emit("twitch-api-response", response_data, to=client_sid)

        @self.socketio.on("debug_psn_data")
        def handle_debug_psn_data(data=None):
            """
            Handle debug_psn_data websocket event for testing PSN data flow.
            """
            if not _dev_debug_endpoints_enabled():
                return {"error": "Not found"}
            client_sid = request.sid
            logger.debug(
                "=== WEB ENGINE: Debug PSN data request from %s ===", client_sid
            )
            try:
                # Get PSN data from state manager
                live_psn_data = state_manager.get_live_psn_data()

                from .psn_service import _public_psn_payload

                public = _public_psn_payload(live_psn_data) if live_psn_data else None
                debug_info = {
                    "timestamp": datetime.now().isoformat(),
                    "client_sid": client_sid,
                    "psn_data_available": live_psn_data is not None,
                    "psn_data_type": str(type(live_psn_data)),
                    "psn_data_fields": list(public.keys()) if public else [],
                    "psn_data_content": public,
                }

                # Send debug info back to client
                self.socketio.emit("debug_psn_response", debug_info, to=client_sid)
                logger.debug("Sent debug PSN response to %s", client_sid)

                return debug_info
            except Exception as e:
                logger.error(f"Error in debug_psn_data: {str(e)}", exc_info=True)
                error_info = {
                    "error": str(e),
                    "timestamp": datetime.now().isoformat(),
                    "client_sid": client_sid,
                }
                self.socketio.emit("debug_psn_response", error_info, to=client_sid)
                return error_info

        @self.socketio.on("submit_template_stat")
        def handle_submit_template_stat(data):
            """
            Handle submit_template_stat websocket event.
            Allows HTML templates to submit custom statistics.

            Args:
                data (dict): Dictionary containing:
                    - template_name (str): Name of the template submitting the stat
                    - stat_name (str): Name of the statistic
                    - stat_value (any): Value of the statistic
                    - increment (bool, optional): Whether to increment existing value (default: False)
            """
            client_sid = request.sid
            logger.debug("Received submit_template_stat from %s: %s", client_sid, data)

            try:
                if not isinstance(data, dict):
                    logger.error(
                        "Invalid data format for submit_template_stat: must be a dictionary"
                    )
                    self.socketio.emit(
                        "template_stat_response",
                        {
                            "success": False,
                            "error": "Invalid data format: must be a dictionary",
                        },
                        to=client_sid,
                    )
                    return

                # Validate required fields
                required_fields = ["template_name", "stat_name", "stat_value"]
                missing_fields = [
                    field for field in required_fields if field not in data
                ]

                if missing_fields:
                    logger.error(
                        f"Missing required fields in submit_template_stat: {missing_fields}"
                    )
                    self.socketio.emit(
                        "template_stat_response",
                        {
                            "success": False,
                            "error": f"Missing required fields: {', '.join(missing_fields)}",
                        },
                        to=client_sid,
                    )
                    return

                template_name = data["template_name"]
                stat_name = data["stat_name"]
                stat_value = data["stat_value"]
                increment = data.get("increment", False)

                # Get the statistics manager and submit the stat
                if self._is_pretend_page(client_sid):
                    success = True
                else:
                    stats_manager = statistics_manager.get_statistics_manager()
                    success = stats_manager.submit_template_stat(
                        template_name=template_name,
                        stat_name=stat_name,
                        stat_value=stat_value,
                        increment=increment,
                    )

                if success:
                    response = {
                        "success": True,
                        "template_name": template_name,
                        "stat_name": stat_name,
                        "stat_value": stat_value,
                        "increment": increment,
                    }
                    logger.debug(
                        "Successfully submitted template stat: %s.%s = %s", template_name, stat_name, stat_value
                    )
                else:
                    response = {
                        "success": False,
                        "error": "Failed to submit template statistic",
                        "template_name": template_name,
                        "stat_name": stat_name,
                    }
                    logger.error(
                        f"Failed to submit template stat: {template_name}.{stat_name}"
                    )

                # Send response back to client
                self.socketio.emit("template_stat_response", response, to=client_sid)

            except Exception as e:
                logger.error(
                    f"Error handling submit_template_stat: {str(e)}", exc_info=True
                )
                error_response = {
                    "success": False,
                    "error": str(e),
                }
                self.socketio.emit(
                    "template_stat_response", error_response, to=client_sid
                )

        @self.socketio.on("template_log")
        def handle_template_log(data):
            """Forward client-side template log events to mycelian.log."""
            client_sid = request.sid
            client_key = f"sid:{client_sid}"
            try:
                process_template_log(
                    data,
                    client_key,
                    self._template_log_rate_limiter,
                )
            except Exception as e:
                logger.error(
                    "Error handling template_log from %s: %s",
                    client_sid,
                    e,
                    exc_info=True,
                )

        @self.socketio.on("get_template_configs_for_streamdeck")
        def handle_get_template_configs_for_streamdeck(data=None):
            """
            Handle get_template_configs_for_streamdeck websocket event.
            Returns template configurations for Stream Deck integration.

            Args:
                data (dict, optional): Optional parameters for filtering
            """
            client_sid = request.sid
            logger.debug(
                "Received get_template_configs_for_streamdeck from %s", client_sid
            )

            try:
                # Get template configurations with Stream Deck options
                streamdeck_configs = (
                    self.template_config_parser.get_streamdeck_configs()
                )

                # Also include templates with dynamic controls as fallback
                dynamic_configs = {}
                all_configs = self.template_config_parser.get_config_files()

                for config_name in all_configs:
                    if config_name not in streamdeck_configs:
                        try:
                            config = self.template_config_parser.load_config(
                                config_name, include_dynamic_controls=True
                            )
                            if (
                                isinstance(config, dict)
                                and "dynamic_controls" in config
                            ):
                                dynamic_configs[config_name] = config
                                logger.debug(
                                    "Included template with dynamic controls: %s", config_name
                                )
                        except Exception as e:
                            logger.warning(
                                f"Error loading dynamic controls for {config_name}: {str(e)}"
                            )

                # Merge both types of configs
                all_template_configs = {**streamdeck_configs, **dynamic_configs}

                response = {
                    "event": "template_configs_response",
                    "data": all_template_configs,
                    "count": len(all_template_configs),
                }

                self.socketio.emit("template_configs_response", response, to=client_sid)
                logger.debug(
                    "Sent %s template configs to Stream Deck client", len(all_template_configs)
                )

            except Exception as e:
                logger.error(
                    f"Error handling get_template_configs_for_streamdeck: {str(e)}",
                    exc_info=True,
                )
                error_response = {
                    "event": "template_configs_response",
                    "error": str(e),
                    "data": {},
                    "count": 0,
                }
                self.socketio.emit(
                    "template_configs_response", error_response, to=client_sid
                )

        @self.socketio.on("streamdeck_template_action")
        def handle_streamdeck_template_action(data):
            """
            Handle streamdeck_template_action websocket event.
            Executes a template action triggered from Stream Deck.

            Args:
                data (dict): Dictionary containing:
                    - templateName (str): Name of the template
                    - actionName (str): Name of the action to execute
                    - actionData (dict, optional): Additional data for the action
            """
            client_sid = request.sid
            logger.debug(
                "Received streamdeck_template_action from %s: %s", client_sid, data
            )

            try:
                if not isinstance(data, dict):
                    logger.error("Invalid data format for streamdeck_template_action")
                    err = {"success": False, "error": "Invalid data format"}
                    self.socketio.emit(
                        "streamdeck_action_response",
                        err,
                        to=client_sid,
                    )
                    return

                template_name = data.get("templateName")
                action_name = data.get("actionName")
                # Spore Studio's "Forward Stream Deck action" names it "data".
                coerced = _coerce_streamdeck_action_data(data.get("actionData", data.get("data", {})))

                if not template_name or not action_name:
                    logger.error(
                        "Missing templateName or actionName in streamdeck_template_action"
                    )
                    err = {
                        "success": False,
                        "error": "Missing templateName or actionName",
                    }
                    self.socketio.emit("streamdeck_action_response", err, to=client_sid)
                    if isinstance(data, dict) and data.get("requestId") is not None:
                        self.socketio.emit(
                            "response",
                            {**err, "requestId": data["requestId"]},
                            to=client_sid,
                        )
                    return

                if is_alert_skip_template_action(template_name, action_name):
                    result = skip_current_alert(None, source="streamdeck")
                    response = {
                        "success": True,
                        "templateName": template_name,
                        "actionName": action_name,
                        "skip": result,
                        "message": f"Executed {template_name}.{action_name}",
                    }
                    self.socketio.emit(
                        "streamdeck_action_response", response, to=client_sid
                    )
                    if data.get("requestId") is not None:
                        self.socketio.emit(
                            "response",
                            {**response, "requestId": data["requestId"]},
                            to=client_sid,
                        )
                    return

                event_name_req = (
                    data.get("eventName", action_name)
                    if isinstance(data, dict)
                    else action_name
                )
                compat_action_key = action_name
                final_broadcast_ad = coerced
                final_broadcast_event = event_name_req

                # Load template configuration
                template_config = self.template_config_parser.load_config(
                    template_name,
                    include_dynamic_controls=True,
                    include_streamdeck_options=True,
                )

                if not template_config:
                    logger.error(f"Template configuration not found: {template_name}")
                    err = {
                        "success": False,
                        "error": f"Template not found: {template_name}",
                    }
                    self.socketio.emit("streamdeck_action_response", err, to=client_sid)
                    if isinstance(data, dict) and data.get("requestId") is not None:
                        self.socketio.emit(
                            "response",
                            {**err, "requestId": data["requestId"]},
                            to=client_sid,
                        )
                    return

                # Try to find the action in streamdeck_options first
                action_found = from_options = False
                if (
                    "streamdeck_options" in template_config
                    and "actions" in template_config["streamdeck_options"]
                ):
                    streamdeck_actions = template_config["streamdeck_options"][
                        "actions"
                    ]
                    action_config, sd_key = self._resolve_streamdeck_options_action(
                        streamdeck_actions, action_name
                    )
                    if action_config is not None:
                        action_found = True
                        compat_action_key = sd_key or action_name
                        logger.debug(
                            "Found Stream Deck action: %s.%s (key=%s)",
                            template_name,
                            action_name,
                            compat_action_key,
                        )

                        final_broadcast_ad = _merged_streamdeck_options_payload(
                            action_config, coerced
                        )
                        final_broadcast_event = action_config.get(
                            "event", f"{template_name}_{compat_action_key}"
                        )
                        if not isinstance(final_broadcast_event, str):
                            final_broadcast_event = str(final_broadcast_event)

                        from_options = True

                # Fallback to dynamic_controls or connector_actions
                if not action_found:
                    if (
                        "dynamic_controls" in template_config
                        and "elements" in template_config["dynamic_controls"]
                    ):
                        elements = template_config["dynamic_controls"]["elements"]
                        for element in elements:
                            if isinstance(element, dict):
                                element_action = element.get("action")
                                if element_action == action_name:
                                    action_found = True
                                    logger.debug(
                                        "Found dynamic control action: %s.%s", template_name, action_name
                                    )
                                    self._execute_dynamic_control_action(
                                        template_name, element, coerced
                                    )
                                    break

                    elif "connector_actions" in template_config:
                        connector_actions = template_config["connector_actions"]
                        if action_name in connector_actions:
                            action_found = True
                            logger.debug(
                                "Found connector action: %s.%s", template_name, action_name
                            )
                            self._execute_connector_action(
                                template_name,
                                action_name,
                                connector_actions[action_name],
                                coerced,
                            )

                if not action_found:
                    logger.error(
                        "Action not found: %s.%s (streamdeck_options keys: %s)",
                        template_name,
                        action_name,
                        list(
                            (template_config.get("streamdeck_options") or {})
                            .get("actions", {})
                            .keys()
                        )
                        if isinstance(template_config.get("streamdeck_options"), dict)
                        else [],
                    )
                    err = {
                        "success": False,
                        "error": f"Action not found: {action_name}",
                    }
                    self.socketio.emit("streamdeck_action_response", err, to=client_sid)
                    if isinstance(data, dict) and data.get("requestId") is not None:
                        self.socketio.emit(
                            "response",
                            {**err, "requestId": data["requestId"]},
                            to=client_sid,
                        )
                    return

                if not from_options:
                    # Sent above; older clients listen for this one.
                    self.safe_emit(
                        "streamdeck_template_action",
                        {
                            "templateName": template_name,
                            "actionName": compat_action_key,
                            "eventName": final_broadcast_event,
                            "actionData": final_broadcast_ad,
                        },
                    )
                elif is_alert_skip_template_action(template_name, compat_action_key, final_broadcast_event):
                    skip_current_alert(None, source="streamdeck")
                else:
                    self._emit_streamdeck_template_events(
                        template_name, compat_action_key, final_broadcast_event, final_broadcast_ad
                    )

                # Send success response
                response = {
                    "success": True,
                    "templateName": template_name,
                    "actionName": compat_action_key,
                    "eventName": final_broadcast_event,
                    "message": f"Executed {template_name}.{compat_action_key}",
                }
                self.socketio.emit(
                    "streamdeck_action_response", response, to=client_sid
                )
                if isinstance(data, dict) and data.get("requestId") is not None:
                    self.socketio.emit(
                        "response",
                        {**response, "requestId": data["requestId"]},
                        to=client_sid,
                    )
                logger.info(
                    f"Stream Deck action executed: {template_name}.{compat_action_key}"
                )

            except Exception as e:
                logger.error(
                    f"Error handling streamdeck_template_action: {str(e)}",
                    exc_info=True,
                )
                error_response = {"success": False, "error": str(e)}
                self.socketio.emit(
                    "streamdeck_action_response", error_response, to=client_sid
                )
                if isinstance(data, dict) and data.get("requestId") is not None:
                    self.socketio.emit(
                        "response",
                        {**error_response, "requestId": data["requestId"]},
                        to=client_sid,
                    )

    def _template_exists(self, template_name: Any) -> bool:
        """True when the overlay's page or its settings are there."""
        if not isinstance(template_name, str) or not re.fullmatch(r"[^/\\\0]{1,200}", template_name):
            return False
        return (os.path.isfile(os.path.join(self.template_dir, f"{template_name}.html"))
                or os.path.isfile(self.template_config_parser.get_config_path(template_name)))

    def _streamdeck_key_removed(self, template_name: str, action_name: str) -> bool:
        """The button still asks for a key that was deleted from the template."""
        if is_alert_skip_template_action(template_name, action_name):
            return False
        return action_was_removed(self._load_streamdeck_template_config(template_name), template_name, action_name)

    def _load_streamdeck_template_config(self, template_name: str) -> Dict[str, Any]:
        """Load template config with mtime-keyed cache for Stream Deck presses."""
        config_path = self.template_config_parser.get_config_path(template_name)
        try:
            mtime = (
                os.path.getmtime(config_path) if os.path.exists(config_path) else 0.0
            )
        except OSError:
            mtime = 0.0
        cached = self._streamdeck_config_cache.get(template_name)
        if cached and cached.get("mtime") == mtime:
            cfg = cached.get("cfg")
            return cfg if isinstance(cfg, dict) else {}
        cfg = self.template_config_parser.load_config(
            template_name,
            include_dynamic_controls=True,
            include_streamdeck_options=True,
            copy_result=False,
        )
        self._streamdeck_config_cache[template_name] = {
            "mtime": mtime,
            "cfg": cfg if isinstance(cfg, dict) else {},
        }
        return self._streamdeck_config_cache[template_name]["cfg"]

    def _emit_streamdeck_template_events(
        self,
        template_name: str,
        compat_key: str,
        resolved_event: str,
        merged_ad: Any,
    ) -> None:
        """Emit primary socket event plus legacy streamdeck_template_action."""
        self.safe_emit(resolved_event, merged_ad)
        self.safe_emit(
            "streamdeck_template_action",
            {
                "templateName": template_name,
                "actionName": compat_key,
                "eventName": resolved_event,
                "actionData": merged_ad,
            },
        )
        compat_emit = f"{template_name}_{compat_key}"
        if compat_emit != resolved_event:
            # Overlays that listen to both names can tell that this is the same press.
            again = {**merged_ad, "also_sent_as": resolved_event} if isinstance(merged_ad, dict) else merged_ad
            self.safe_emit(compat_emit, again)

    def _streamdeck_http_dispatch_emits(
        self,
        template_name: str,
        action_name: str,
        event_name_req: str,
        action_data_raw: Any,
        *,
        use_client_event_name: bool = False,
    ) -> Tuple[str, str]:
        """
        Shared logic for HTTP ``/api/streamdeck/template_action`` and deeplink
        ``template_action``: coerce payload, resolve ``streamdeck_options``,
        emit named event(s) with merged ``actionData``.
        """
        cfg = self._load_streamdeck_template_config(template_name)
        compat_key, resolved_event, merged_ad = plan_streamdeck_template_action_emit(
            template_name=template_name,
            action_name=action_name,
            event_name_req=event_name_req,
            action_data_raw=action_data_raw,
            template_config=cfg if cfg else None,
            use_client_event_name=use_client_event_name,
        )
        if is_alert_skip_template_action(template_name, compat_key, resolved_event):
            # Skip goes through the queue (abort once, overlays get the seq).
            result = skip_current_alert(None, source="streamdeck")
            logger.info(
                "Stream Deck: %s.%s -> skip (%s)",
                template_name,
                compat_key,
                result.get("reason"),
            )
            return compat_key, resolved_event
        merged_ad = self._with_toggle_state(template_name, resolved_event, merged_ad, cfg)
        self._emit_streamdeck_template_events(
            template_name, compat_key, resolved_event, merged_ad
        )
        logger.info(
            "Stream Deck: dispatched %s.%s (requested=%s, event=%s)",
            template_name,
            compat_key,
            action_name,
            resolved_event,
        )
        return compat_key, resolved_event

    def _with_toggle_state(self, template_name: str, event: str, data: Any, config: Any) -> Any:
        """A Stream Deck press on a toggle control switches it: add the new state and save it.

        Source Controls sends ``{"enabled": bool}``. A key can't know the state, so the
        server flips the saved one (or, for a toggle that isn't saved, the last one sent).
        """
        prefix = f"{template_name}_"
        payload = dict(data) if isinstance(data, dict) else {}
        if not event.startswith(prefix) or isinstance(payload.get("enabled"), bool):
            return data
        action = event[len(prefix):]
        controls = resolve_dynamic_control_values_from_elements(config).get("elements") or []
        toggles = [el for el in controls
                   if isinstance(el, dict) and el.get("type") == "toggle" and el.get("action") == action]
        if not toggles:
            # A button that saves a fixed value brings it in its "data" (title: Clear Custom Title).
            button = next((el for el in controls if isinstance(el, dict) and el.get("type") == "button"
                           and el.get("action") == action and isinstance(el.get("persist"), dict)), None)
            if button is None:
                return data
            payload = {**(button.get("data") or {}), **payload}
            self.persist_template_control_change(template_name, action, payload)
            return payload
        control_id = payload.get("control_id")
        toggle = next((el for el in toggles if control_id and el.get("id") == control_id), toggles[0])
        key = (template_name, str(toggle.get("id") or action))
        saved = isinstance(toggle.get("persist"), dict)
        now_on = bool(toggle.get("value")) if saved else self._toggle_states.get(key, bool(toggle.get("value")))
        payload["enabled"] = not now_on
        self._toggle_states[key] = not now_on
        self.persist_template_control_change(template_name, action, payload)
        return payload

    def _resolve_streamdeck_options_action(
        self, streamdeck_actions: dict, action_name: str
    ) -> tuple:
        """Delegate to :func:`streamdeck_template_dispatch.resolve_streamdeck_options_action`."""
        return _resolve_streamdeck_options_action_fn(streamdeck_actions, action_name)

    def _execute_dynamic_control_action(
        self, template_name: str, element_config: dict, action_data: dict
    ):
        """Execute a dynamic control action using namespaced events (HTTP Stream Deck shape)."""
        try:
            action = str(element_config.get("action") or "")
            payload = dict(action_data) if isinstance(action_data, dict) else {}
            if element_config.get("type") == "counter_control":
                defaults = _dynamic_counter_control_default_data(element_config)
                merged = dict(defaults)
                merged.update(payload)
                payload = merged
            event_name = (
                f"{template_name}_{action}"
                if action
                else f"{template_name}_counter_update"
            )
            self.safe_emit(event_name, payload)
            logger.debug("Emitted dynamic control event: %s", event_name)

        except Exception as e:
            logger.error(
                f"Error executing dynamic control action for {template_name}: {str(e)}",
                exc_info=True,
            )

    def _execute_connector_action(
        self,
        template_name: str,
        action_name: str,
        action_config: dict,
        action_data: dict,
    ):
        """Execute a connector action"""
        try:
            trigger = action_config.get("trigger", action_name)

            # Create the event data
            event_data = {
                "action": trigger,
                "template": template_name,
                "data": action_data,
            }

            # Emit the connector event
            self.safe_emit(f"connector_{trigger}", event_data)
            logger.debug("Emitted connector event: connector_%s", trigger)

        except Exception as e:
            logger.error(
                f"Error executing connector action {template_name}.{action_name}: {str(e)}",
                exc_info=True,
            )

    def toggle_alerts(self):
        old_status = ALERTS_PAUSED
        set_alerts_paused(not ALERTS_PAUSED)

        logger.info(f"Toggling ALERTS_PAUSED from {old_status} to {ALERTS_PAUSED}")

        # Broadcast to all connected clients to ensure synchronization
        self.pause_status_update()

    def toggle_mute(self):
        global ALERTS_MUTED
        old_status = ALERTS_MUTED
        ALERTS_MUTED = not ALERTS_MUTED

        logger.info(f"Toggling ALERTS_MUTED from {old_status} to {ALERTS_MUTED}")
        self.mute_status_update()

    def register_dynamic_control_handlers(self):
        """Register websocket handlers for dynamic template controls"""
        # This method now calls register_additional_control_handlers to do the actual work
        self.register_additional_control_handlers()

    def register_additional_control_handlers(self):
        """Register additional websocket handlers for any new dynamic controls"""
        try:
            # Skip if template_config_parser is not available to avoid import delays
            try:
                from . import template_config_parser
            except ImportError:
                logger.debug(
                    "Template config parser not available, skipping dynamic control handlers"
                )
                return

            # Initialize template config parser with timeout protection
            try:
                config_parser = template_config_parser.get_shared_parser()
                config_files = config_parser.get_config_files()
            except Exception as e:
                logger.warning(f"Could not load template config files: {str(e)}")
                return

            # Skip if no config files to avoid unnecessary processing
            if not config_files:
                logger.debug(
                    "No template config files found, skipping dynamic control handlers"
                )
                return

            # Keep track of registered handlers to avoid duplicates
            if not hasattr(self, "_registered_dynamic_handlers"):
                self._registered_dynamic_handlers = set()

            logger.debug(
                "Scanning %s config files for dynamic controls", len(config_files)
            )

            # Limit the number of config files processed to avoid startup delays
            max_configs = 50  # Process at most 50 config files during startup
            processed_count = 0

            for config_name in config_files:
                if processed_count >= max_configs:
                    logger.debug(
                        "Reached maximum config file limit (%s), skipping remaining files", max_configs
                    )
                    break

                try:
                    # Read-only scan (handlers only read their element config).
                    config = config_parser.load_config(
                        config_name, include_dynamic_controls=True, copy_result=False
                    )

                    if isinstance(config, dict) and "dynamic_controls" in config:
                        dynamic_controls = config["dynamic_controls"]
                        elements = dynamic_controls.get("elements", [])

                        logger.debug(
                            "Found %s dynamic control elements in %s", len(elements), config_name
                        )

                        for element in elements:
                            if isinstance(element, dict):
                                self._register_element_handler(config_name, element)

                    processed_count += 1

                except Exception as e:
                    logger.warning(
                        f"Error registering handlers for {config_name}: {str(e)}"
                    )
                    # Don't log full traceback to avoid spam during startup

        except Exception as e:
            logger.warning(f"Error in register_additional_control_handlers: {str(e)}")
            # Don't log full traceback to avoid spam during startup

    def _register_controls_of(self, template_name: Any) -> None:
        """Register the control events of one overlay (its settings file has to exist)."""
        parser = self.template_config_parser
        if not isinstance(template_name, str) or template_name not in parser.get_config_files():
            return
        config = parser.load_config(template_name, include_dynamic_controls=True, copy_result=False)
        controls = config.get("dynamic_controls") if isinstance(config, dict) else None
        for element in (controls or {}).get("elements") or []:
            if isinstance(element, dict):
                self._register_element_handler(template_name, element)

    def _register_element_handler(self, template_name, element):
        """Register a websocket handler for a specific element"""
        try:
            element_type = element.get("type", "")
            element_id = element.get("id", "")

            # Handle different types of controls and their actions
            actions_to_register = []

            if element_type == "counter_control":
                if element.get("target_counter_id") and element.get("action"):
                    actions_to_register.append(element.get("action"))
                else:
                    actions_to_register.extend(
                        [
                            element.get("action_increment", "counter_increment"),
                            element.get("action_decrement", "counter_decrement"),
                            element.get("action_reset", "counter_reset"),
                        ]
                    )
            elif element_type == "timer_control":
                # Same events the app tab and the OBS dock send:
                # {slug(target_timer_id)}_{start|pause|reset}.
                target_timer_id = element.get("target_timer_id")
                if target_timer_id:
                    from .spore_studio.spore_data_codegen import timer_control_event

                    actions_to_register.extend(
                        timer_control_event(str(target_timer_id), op)
                        for op in ("start", "pause", "reset")
                    )
            elif element_type in [
                "button",
                "spin_control",
                "toggle",
                "text_input",
                "number_input",
                "slider",
                "banner_control",
            ]:
                # Single action controls
                action = element.get("action", "")
                if action:
                    actions_to_register.append(action)

            # Register handlers for each action
            for action in actions_to_register:
                if not action:
                    continue

                event_name = f"{template_name}_{action}"

                # Check if handler already registered
                if event_name in self._registered_dynamic_handlers:
                    continue

                # Create and register the handler
                handler_func = self._create_dynamic_handler(
                    template_name, action, element_type, element
                )
                self.socketio.on(event_name)(handler_func)
                self._registered_dynamic_handlers.add(event_name)
                logger.debug(
                    "Registered dynamic handler for %s (type: %s)", event_name, element_type
                )

        except Exception as e:
            logger.error(
                f"Error registering handler for {template_name}.{element.get('id', 'unknown')}: {str(e)}",
                exc_info=True,
            )

    def _create_dynamic_handler(
        self, template_name, action, element_type, element_config
    ):
        """Create a dynamic websocket handler function"""

        def handler(data=None):
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug(
                    "Dynamic control event: %s_%s (type: %s) with data: %s", template_name, action, element_type, data
                )

            try:
                # Durable controls (those with a "persist" block) write their new
                # value back to the template config so the setting survives an
                # overlay refresh and stays in sync with the Source Controls UI.
                self.persist_template_control_change(template_name, action, data)

                # Handle different control types with specific logic
                if element_type == "counter_control":
                    self._handle_counter_control(template_name, action, data)
                elif element_type == "spin_control":
                    self._handle_spin_control(template_name, action, data)
                elif element_type == "button":
                    self._handle_button_control(
                        template_name, action, data, element_config
                    )
                elif element_type == "text_input":
                    self._handle_text_input_control(template_name, action, data)
                elif element_type == "number_input":
                    self._handle_number_input_control(template_name, action, data)
                elif element_type == "slider":
                    self._handle_slider_control(template_name, action, data)
                elif element_type == "toggle":
                    self._handle_toggle_control(template_name, action, data)
                else:
                    # Generic fallback - just forward the event
                    self.socketio.emit(f"{template_name}_{action}", data or {})

                return True
            except Exception as e:
                logger.error(
                    f"Error handling dynamic control event {template_name}_{action}: {str(e)}",
                    exc_info=True,
                )
                return False

        return handler

    def _handle_counter_control(self, template_name, action, data):
        """Handle counter control actions"""
        if template_name == "counter":
            if (
                action.endswith("_increment")
                or action == "counter_increment"
                or action == "increment"
            ):
                self.socketio.emit("counter_update", {"action": "increment"})
            elif (
                action.endswith("_decrement")
                or action == "counter_decrement"
                or action == "decrement"
            ):
                self.socketio.emit("counter_update", {"action": "decrement"})
            elif (
                action.endswith("_reset")
                or action == "counter_reset"
                or action == "reset"
            ):
                self.socketio.emit("counter_update", {"action": "reset"})
            elif action == "counter_message":
                if data and "text" in data:
                    self.socketio.emit("counter_message", {"message": data["text"]})
            elif action == "counter_update":
                if data and "value" in data:
                    self.socketio.emit(
                        "counter_update", {"action": "set", "value": data["value"]}
                    )
        elif action in ("increment", "decrement", "reset"):
            self.socketio.emit(f"{template_name}_{action}", data or {})

    def _handle_spin_control(self, template_name, action, data):
        """Handle spin control actions"""
        if action == "spin":
            self.socketio.emit("spin-wheel", data or {})
        else:
            self.socketio.emit(f"{template_name}_{action}", data or {})

    def _handle_button_control(self, template_name, action, data, element_config):
        """Handle button control actions"""
        # Check for specific template actions
        # if template_name == 'roulette':
        #     if action == 'reset':
        #         self.socketio.emit('roulette_update', {'action': 'reset'})
        #     elif action == 'clear_options':
        #         self.socketio.emit('roulette_update', {'action': 'clear_options'})
        #     else:
        #         self.socketio.emit(f"roulette_{action}", data or {})
        # elif template_name == 'ttimer':
        #     if action in ['reset', 'start', 'pause']:
        #         self.socketio.emit(f"timer_{action}", data or {})
        #     else:
        #         self.socketio.emit(f"ttimer_{action}", data or {})
        # elif template_name == 'memecalc':
        #     if action == 'reset':
        #         self.socketio.emit('memecalc_reset', data or {})
        #     else:
        #         self.socketio.emit(f"memecalc_{action}", data or {})
        # elif template_name == 'combobar':
        #     # Fix double prefix issue: actions already contain template prefix
        #     if action == 'reset_combobar':
        #         self.socketio.emit('combobar_reset', data or {})
        #     elif action == 'test_levelup':
        #         self.socketio.emit('combobar_test_levelup', data or {})
        #     elif action == 'add_test_exp':
        #         self.socketio.emit('combobar_add_exp', data or {})
        #     elif action == 'toggle_bonus':
        #         self.socketio.emit('combobar_bonus_toggle', data or {})
        #     elif action.startswith('combobar_'):
        #         # Actions already contain the template prefix, emit as-is
        #         self.socketio.emit(action, data or {})
        #     else:
        #         # Fallback for actions without prefix
        #         self.socketio.emit(f"combobar_{action}", data or {})
        # else:
        #     # Generic button action
        self.socketio.emit(f"{template_name}_{action}", data or {})

    def _handle_text_input_control(self, template_name, action, data):
        """Handle text input control actions"""
        if template_name == "roulette" and action == "add_option":
            if data and "text" in data:
                self.socketio.emit(
                    "roulette_update", {"action": "add_option", "option": data["text"]}
                )
        elif template_name == "counter" and action == "counter_message":
            if data and "text" in data:
                self.socketio.emit("counter_message", {"message": data["text"]})
        else:
            # Generic text input
            self.socketio.emit(f"{template_name}_{action}", data or {})

    def _handle_number_input_control(self, template_name, action, data):
        """Handle number input control actions"""
        if template_name == "counter" and action == "counter_update":
            if data and "value" in data:
                self.socketio.emit(
                    "counter_update", {"action": "set", "value": data["value"]}
                )
        elif template_name == "ttimer" and action == "set":
            if data and "value" in data:
                self.socketio.emit("timer_set", {"value": data["value"]})
        elif template_name == "memecalc":
            if action == "update" and data and "value" in data:
                self.socketio.emit(
                    "memecalc_update", {"action": "set", "value": data["value"]}
                )
            elif action == "add_bits" and data and "value" in data:
                self.socketio.emit(
                    "memecalc_update", {"action": "add", "value": data["value"]}
                )
            else:
                self.socketio.emit(f"memecalc_{action}", data or {})
        elif template_name == "combobar":
            # Fix double prefix issue: actions already contain template prefix
            if action.startswith("combobar_"):
                # Actions already contain the template prefix, emit as-is
                self.socketio.emit(action, data or {})
            else:
                # Fallback for actions without prefix
                self.socketio.emit(f"combobar_{action}", data or {})
        else:
            # Generic number input
            self.socketio.emit(f"{template_name}_{action}", data or {})

    def _handle_slider_control(self, template_name, action, data):
        """Handle slider control actions"""
        self.socketio.emit(f"{template_name}_{action}", data or {})

    def _handle_toggle_control(self, template_name, action, data):
        """Handle toggle control actions"""
        if template_name == "combobar":
            # Fix double prefix issue: actions already contain template prefix
            if action.startswith("combobar_"):
                # Actions already contain the template prefix, emit as-is
                self.socketio.emit(action, data or {})
            else:
                # Fallback for actions without prefix
                self.socketio.emit(f"combobar_{action}", data or {})
        else:
            self.socketio.emit(f"{template_name}_{action}", data or {})

    def _broadcast_template_control_event(
        self, event_name: str, event_data: Dict[str, Any], enqueued_at: float = 0.0
    ) -> None:
        """Emit on the Web Engine Socket.IO stack (same path as source_controls_relay)."""
        try:
            with self.app.app_context():
                self.socketio.emit(event_name, event_data)
            if enqueued_at > 0:
                lag_ms = (time.monotonic() - enqueued_at) * 1000.0
                with self._overload_lock:
                    self._emit_delivery_lags_ms.append(lag_ms)
        except Exception as e:
            self._record_event_timestamp(self._socket_emit_error_times)
            raise

    def safe_emit(self, event: str, data: Any = None, to: Optional[str] = None) -> bool:
        """Broadcast a Socket.IO event safely from any thread.

        On the server (gevent hub) thread this emits directly. From any other
        OS thread the event is enqueued and delivered by the gevent drain
        worker, because touching gevent primitives from a foreign thread is
        not thread-safe (lost wakeups, hub corruption -> frozen overlays).

        Returns True if the event was emitted or enqueued.
        """
        if not event:
            return False
        if to is None and event in chat_session.EVENTS:
            chat_session.get_chat_session().note(event, data)
        ident = self._server_thread_ident
        if ident is not None and threading.get_ident() == ident:
            if to is None and event not in _SAFE_EMIT_PRIORITY_EVENTS and self._safe_emit_queue.qsize():
                # What other threads sent earlier goes first: a chat message must not
                # show up after the "clear chat" that was meant to remove it.
                self._drain_safe_emit_queue()
            try:
                if data is None:
                    self.socketio.emit(event, to=to)
                else:
                    self.socketio.emit(event, data, to=to)
                return True
            except Exception as e:
                self._record_event_timestamp(self._socket_emit_error_times)
                logger.error("safe_emit failed for %s: %s", event, e, exc_info=True)
                return False
        item = (time.monotonic(), event, data, to)
        target_queue = (
            self._safe_emit_priority_queue
            if event in _SAFE_EMIT_PRIORITY_EVENTS
            else self._safe_emit_queue
        )
        key = (event, to) if event in _SAFE_EMIT_LATEST_WINS_EVENTS else None
        dropped = target_queue.put(item, key=key, on_full=self._safe_emit_full_mode)
        if dropped is not None:
            self._record_event_timestamp(self._socket_emit_error_times)
            self._log_emit_queue_full(dropped[1], target_queue)
        self._signal_emit_wake()
        return True

    def _safe_emit_drain_live(self) -> bool:
        """True while the gevent drain worker is running and recently ticked."""
        return bool(
            self.is_running
            and self._template_control_worker_alive
            and (time.monotonic() - self._emit_drain_last_tick)
            < _SAFE_EMIT_DRAIN_STALL_SEC
        )

    def _safe_emit_full_mode(self) -> str:
        """Full-queue policy for the calling producer thread.

        Plain threads wait for room while the drain is alive (backpressure, no
        loss). Event-loop threads (NiceGUI, Twitch EventSub, ...) must never
        stall, so they append past the soft limit; the drain is still
        delivering. With no live drain nothing is deliverable now, so the
        oldest entry makes room instead of hanging the caller forever.
        """
        if not self._safe_emit_drain_live():
            return _EMIT_FULL_DROP_OLDEST
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return _EMIT_FULL_WAIT
        return _EMIT_FULL_OVERFLOW

    # High-frequency producers (game hooks emit several times a second) mean a queue
    # that cannot drain — an unbound overlay port, say — would otherwise log this
    # thousands of times an hour and churn straight through the log size cap.
    _EMIT_QUEUE_FULL_LOG_INTERVAL_SEC = 30.0

    def _log_emit_queue_full(self, event: str, target_queue: Any = None) -> None:
        depth = (target_queue or self._safe_emit_queue).qsize()
        now = time.monotonic()
        last = getattr(self, "_emit_queue_full_last_log", 0.0)
        suppressed = getattr(self, "_emit_queue_full_suppressed", 0)
        if last and (now - last) < self._EMIT_QUEUE_FULL_LOG_INTERVAL_SEC:
            self._emit_queue_full_suppressed = suppressed + 1
            return

        self._emit_queue_full_last_log = now
        self._emit_queue_full_suppressed = 0
        if suppressed:
            logger.warning(
                "safe_emit queue full (%s) with no live drain; dropping oldest %s "
                "(%d more dropped in the last %.0fs)",
                depth,
                event,
                suppressed,
                self._EMIT_QUEUE_FULL_LOG_INTERVAL_SEC,
            )
        else:
            logger.warning(
                "safe_emit queue full (%s) with no live drain; dropping oldest %s",
                depth,
                event,
            )

    _DRAIN_YIELD_EVERY = 50

    def _drain_safe_emit_queue(self, gen: Optional[int] = None) -> int:
        """Emit everything foreign threads queued via safe_emit (gevent worker).

        Alert events drain before hooks/chat so a burst cannot stall next_alert.
        A drain from a superseded run (``gen``) stops instead of emitting into
        sockets owned by the new hub.
        """
        emitted = 0
        while True:
            if gen is not None and gen != self._run_generation:
                return emitted
            try:
                enqueued_at, event_name, event_data, to = (
                    self._safe_emit_priority_queue.get_nowait()
                )
            except queue.Empty:
                try:
                    enqueued_at, event_name, event_data, to = (
                        self._safe_emit_queue.get_nowait()
                    )
                except queue.Empty:
                    return emitted
            try:
                with self.app.app_context():
                    if event_data is None:
                        self.socketio.emit(event_name, to=to)
                    else:
                        self.socketio.emit(event_name, event_data, to=to)
                if enqueued_at > 0:
                    lag_ms = (time.monotonic() - enqueued_at) * 1000.0
                    with self._overload_lock:
                        self._emit_delivery_lags_ms.append(lag_ms)
                emitted += 1
                # A long burst (chat flood, game hooks) must not hold the hub: let
                # requests and other greenlets run between batches (WE-49).
                if emitted % self._DRAIN_YIELD_EVERY == 0 and (
                    threading.get_ident() == getattr(self, "_server_thread_ident", None)
                ):
                    self._yield_sleep(0)
            except Exception as e:
                self._record_event_timestamp(self._socket_emit_error_times)
                logger.error(
                    "safe_emit drain failed for %s: %s", event_name, e, exc_info=True
                )

    def _open_emit_wake_pipe(self) -> None:
        """Self-pipe so a foreign thread can wake the gevent drain without polling.

        A socket pair rather than ``os.pipe()``: on Windows gevent (libuv) can
        only poll sockets, and a pipe fd made every idle wait fall back to a
        full 1 s sleep (WE-20).
        """
        try:
            read_sock, write_sock = socket.socketpair()
            read_sock.setblocking(False)
            write_sock.setblocking(False)
        except OSError as exc:
            logger.debug("Emit wake pipe unavailable: %s", exc)
            self._emit_wake_read = None
            self._emit_wake_write = None
            return
        self._emit_wake_read = read_sock
        self._emit_wake_write = write_sock

    def _close_emit_wake_pipe(self) -> None:
        for name in ("_emit_wake_read", "_emit_wake_write"):
            sock = getattr(self, name, None)
            if sock is None:
                continue
            try:
                sock.close()
            except OSError:
                pass
            setattr(self, name, None)

    def _signal_emit_wake(self) -> None:
        """Ask the overlay drain to run. Safe from any thread. Never blocks."""
        write_sock = getattr(self, "_emit_wake_write", None)
        if write_sock is None:
            return
        try:
            write_sock.send(b"\x00")
        except (BlockingIOError, OSError):
            return

    def _drain_emit_wake_pipe(self) -> None:
        read_sock = getattr(self, "_emit_wake_read", None)
        if read_sock is None:
            return
        try:
            while read_sock.recv(1024):
                pass
        except (BlockingIOError, InterruptedError, OSError):
            return

    def _wait_for_emit_wake(self, timeout: float) -> bool:
        """Cooperative wait on the wake pipe. Returns True if a wake byte arrived."""
        read_sock = getattr(self, "_emit_wake_read", None)
        if read_sock is None:
            self.socketio.sleep(timeout)
            return False
        try:
            from gevent.select import select as hub_select
        except Exception:
            hub_select = None
        if hub_select is None:
            self.socketio.sleep(timeout)
            return False
        try:
            ready, _, _ = hub_select([read_sock], [], [], timeout)
        except Exception as exc:
            if not getattr(self, "_emit_wake_fallback_logged", False):
                self._emit_wake_fallback_logged = True
                logger.warning(
                    "Emit wake wait unavailable (%s); falling back to %.1fs polling",
                    exc,
                    timeout,
                )
            self.socketio.sleep(timeout)
            return False
        if not ready:
            return False
        self._drain_emit_wake_pipe()
        return True

    def ensure_template_control_emit_worker(self) -> None:
        """Start the gevent worker that drains cross-thread template control emits."""
        with self._template_control_emit_worker_lock:
            if self._template_control_emit_worker_started:
                return
            self._template_control_emit_worker_started = True
        try:
            self.socketio.start_background_task(self._template_control_emit_loop)
        except Exception as exc:
            with self._template_control_emit_worker_lock:
                self._template_control_emit_worker_started = False
            logger.warning(
                "Could not start template control emit worker: %s", exc, exc_info=True
            )

    def _template_control_emit_loop(self) -> None:
        """Drain NiceGUI-thread enqueues and broadcast on the Socket.IO/gevent stack."""
        gen = self._hub_run_generation()
        if not self._run_is_current(gen):
            return
        self._template_control_worker_alive = True
        q = self._template_control_queue
        try:
            while self._run_is_current(gen):
                self._emit_drain_last_tick = time.monotonic()
                safe_emitted = self._drain_safe_emit_queue(gen)

                batch: List[Tuple[float, str, Dict[str, Any]]] = []
                try:
                    while True:
                        batch.append(q.get_nowait())
                except queue.Empty:
                    pass

                if batch:
                    with self._queue_metrics_lock:
                        for _ in batch:
                            if self._tc_enqueue_times:
                                self._tc_enqueue_times.popleft()
                    # Preserve order; coalesce text/slider SET only (typing).
                    emits: List[Tuple[float, str, Dict[str, Any]]] = []
                    pending: Dict[str, Tuple[float, str, Dict[str, Any]]] = {}
                    pending_order: List[str] = []

                    def _flush_pending_sets() -> None:
                        for name in pending_order:
                            emits.append(pending[name])
                        pending.clear()
                        pending_order.clear()

                    for enqueued_at, event_name, event_data in batch:
                        if _template_control_should_coalesce(event_name, event_data):
                            if event_name not in pending:
                                pending_order.append(event_name)
                            pending[event_name] = (
                                enqueued_at,
                                event_name,
                                event_data,
                            )
                        else:
                            _flush_pending_sets()
                            emits.append((enqueued_at, event_name, event_data))
                    _flush_pending_sets()
                    max_lag_ms = 0.0
                    for enqueued_at, event_name, event_data in emits:
                        if enqueued_at > 0:
                            max_lag_ms = max(
                                max_lag_ms, (time.monotonic() - enqueued_at) * 1000.0
                            )
                        try:
                            self._broadcast_template_control_event(
                                event_name, event_data, enqueued_at
                            )
                        except Exception as e:
                            logger.error(
                                "emit_template_control_event failed for %s: %s",
                                event_name,
                                e,
                                exc_info=True,
                            )
                    _bottleneck_print(
                        f"tc_drain batch={len(batch)} coalesced={len(emits)} "
                        f"max_lag={max_lag_ms:.0f}ms"
                    )

                try:
                    busy = bool(batch) or safe_emitted > 0
                    if busy:
                        self.socketio.sleep(0.016)
                    else:
                        self._wait_for_emit_wake(1.0)
                except Exception as exc:
                    if not self._run_is_current(gen):
                        break
                    logger.warning("template control emit loop sleep failed: %s", exc)
                    try:
                        self.socketio.sleep(0.1)
                    except Exception:
                        break
        finally:
            # A superseded run's worker must not clear the new run's state.
            if gen == self._run_generation:
                self._template_control_worker_alive = False
                with self._template_control_emit_worker_lock:
                    self._template_control_emit_worker_started = False
                if self.is_running:
                    logger.warning(
                        "Template control emit worker exited unexpectedly; restarting"
                    )
                    try:
                        self.ensure_template_control_emit_worker()
                    except Exception as restart_exc:
                        logger.warning(
                            "Could not restart template control emit worker: %s",
                            restart_exc,
                        )

    def emit_template_control_event(
        self,
        template_name: str,
        action: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Broadcast a template control event to all Socket.IO clients (overlays).

        Enqueues from any thread; a Socket.IO background task on the Web Engine
        gevent loop drains the queue (same delivery stack as source_controls_relay).
        """
        if not template_name or not action:
            return
        event_name = f"{template_name}_{action}"
        event_data = data if isinstance(data, dict) else ({} if data is None else {})

        # Same durable-value write as the Socket.IO handler path; controls with no
        # "persist" block return immediately.
        self.persist_template_control_change(template_name, action, event_data)

        enqueued_at = time.monotonic()
        try:
            with self._queue_metrics_lock:
                self._tc_enqueue_times.append(enqueued_at)
            self._template_control_queue.put_nowait(
                (enqueued_at, event_name, event_data)
            )
            self._signal_emit_wake()
            oldest_ms = self._queue_oldest_age_ms(self._tc_enqueue_times)
            _bottleneck_print(
                f"tc_enqueue event={event_name} depth={self._template_control_queue.qsize()} "
                f"oldest_age={oldest_ms:.0f}ms"
            )
        except queue.Full:
            # The newest value is the one that counts (a slider's last position): drop the oldest.
            dropped = event_name
            try:
                dropped = self._template_control_queue.get_nowait()[1]
                self._template_control_queue.put_nowait((enqueued_at, event_name, event_data))
            except (queue.Empty, queue.Full):
                pass
            with self._queue_metrics_lock:
                while len(self._tc_enqueue_times) > self._template_control_queue.qsize():
                    self._tc_enqueue_times.popleft()
            self._record_event_timestamp(self._tc_drop_times)
            logger.warning(
                "Template control queue full (%s); dropping %s",
                self._template_control_queue.qsize(),
                dropped,
            )
            self._signal_emit_wake()
            _bottleneck_print(
                f"tc_drop event={event_name} depth={self._template_control_queue.qsize()}"
            )

    def persist_template_control_change(
        self, template_name: str, action: str, data: Optional[Dict[str, Any]]
    ) -> None:
        """
        Persist template config JSON when source controls change durable values.

        In each template's ``dynamic_controls.elements`` entry, optional::

            "persist": {
                "target_element_id": "CurrentSubs",
                "value_key": "value",
                "value_type": "int_nonneg",
                "sync_dynamic_value": true,
                "runtime_database_path": "MyTemplate/state",
                "runtime_state_key": "current"
            }

        ``value_key`` defaults to ``value`` (use ``text`` for text inputs, ``enabled`` for toggles).
        ``value_type``: int_nonneg, int_min1, int, float, str, bool, any (no coercion).
        Optional ``runtime_database_path`` + ``runtime_state_key`` load initial Source
        Controls values from ``database_manager.get_data`` when that document contains
        the key (e.g. templates that ``set_data`` live state).
        """
        if not template_name or not action:
            return
        with self._persist_lock:  # read, change, write: two controls at once would undo each other
            self._persist_template_control_change(template_name, action, data or {})

    def _persist_template_control_change(self, template_name: str, action: str, data: Dict[str, Any]) -> None:
        try:
            parser = self.template_config_parser
            config_path = parser.get_config_path(template_name)
            try:
                config_mtime = os.path.getmtime(config_path)
            except OSError:
                config_mtime = 0.0
            absence_key = (template_name, action)
            absence = self._persist_absence_cache.get(absence_key)
            if absence and absence[0] == config_mtime and absence[1] is False:
                return
            # Every part of the file: it is written back whole below.
            config = parser.load_config(
                template_name, include_dynamic_controls=True, include_streamdeck_options=True, copy_result=False
            )
            ctrl = self._dynamic_control_element_for_action(config, action)
            if not ctrl:
                return
            persist = ctrl.get("persist") if isinstance(ctrl, dict) else None
            if not isinstance(persist, dict):
                self._persist_absence_cache[absence_key] = (config_mtime, False)
                return
            config = copy.deepcopy(config)
            ctrl = self._dynamic_control_element_for_action(config, action)
            persist = ctrl.get("persist") if isinstance(ctrl, dict) else None
            if not isinstance(persist, dict):
                self._persist_absence_cache[absence_key] = (config_mtime, False)
                return
            target_id = persist.get("target_element_id")
            if not target_id:
                return
            value_key = persist.get("value_key", "value")
            if value_key not in data:
                return
            raw = data[value_key]
            if raw is None:
                return
            value_type = persist.get("value_type", "int")
            coerced = self._coerce_persisted_control_value(raw, value_type)
            main_elements = config.get("elements", [])
            updated = False
            for el in main_elements:
                if isinstance(el, dict) and el.get("id") == target_id:
                    el["value"] = coerced
                    updated = True
                    break
            if not updated:
                logger.warning(
                    "Persist: no template element with id %r in %s",
                    target_id,
                    template_name,
                )
                return
            if persist.get("sync_dynamic_value", True):
                ctrl["value"] = coerced
            if not parser.save_config(template_name, config):
                self._notify_control_persist_failed(
                    template_name, "save_config returned False (see the log for the file error)"
                )
                return
            self._persist_absence_cache.pop(absence_key, None)
            self.invalidate_all_template_configs_cache()
            self._emit_source_controls_state_update(
                reason="persisted_control_change",
                template_names=[template_name],
                action=action,
                data=data,
            )
            logger.debug(
                "Persisted template %s action=%s -> elements[%r]",
                template_name,
                action,
                target_id,
            )
        except Exception as e:
            logger.error(
                "Error persisting template control %s %s: %s",
                template_name,
                action,
                e,
                exc_info=True,
            )
            self._notify_control_persist_failed(template_name, f"{type(e).__name__}: {e}")

    @staticmethod
    def _notify_control_persist_failed(template_name: str, details: str) -> None:
        """A Source Controls / Stream Deck value change took effect but wasn't saved."""
        try:
            from .notification_engine import nav_actions_main_tab, notify

            notify(
                "The overlay shows the new value, but it goes back to the old one when the overlay reloads.",
                type="warning",
                source="source_controls",
                title=f"Couldn't save the “{template_name}” control change",
                hint="Check that the Mycelian templates folder isn't read-only or full, then change the control again.",
                details=f"{template_name}: {details}",
                dedupe_key=f"source_controls:persist:{template_name}",
                dedupe_cooldown_sec=600.0,
                actions=nav_actions_main_tab("Source Controls"),
            )
        except Exception:
            logger.debug("Control persist notice failed", exc_info=True)

    def _overlay_html_cache_key(self, template: str):
        try:
            html_mtime = os.path.getmtime(
                os.path.join(self.template_dir, f"{template}.html")
            )
        except OSError:
            html_mtime = 0.0
        try:
            config_mtime = os.path.getmtime(
                self.template_config_parser.get_config_path(template)
            )
        except OSError:
            config_mtime = 0.0
        return (
            html_mtime,
            config_mtime,
            getattr(self, "_template_config_generation", 0),
            _embed_cache_variant(),
        )

    # Served overlay pages kept in memory (least recently used dropped first).
    _OVERLAY_HTML_CACHE_MAX = 96

    @staticmethod
    def _overlay_html_slot(template: str, key) -> Any:
        """Cache slot: one per template and embed variant (WE-47).

        A template shown both as an OBS source and inside a container (or at two
        volumes) used to share one slot and replace itself on every load.
        """
        variant = key[-1] if isinstance(key, tuple) and key and isinstance(key[-1], tuple) else ()
        return template if not variant else (template, variant)

    def _cached_overlay_html(self, template: str, key=None):
        cache = getattr(self, "_overlay_html_cache", None)
        if not isinstance(cache, dict):
            return None
        if key is None:
            key = self._overlay_html_cache_key(template)
        slot = self._overlay_html_slot(template, key)
        cached = cache.get(slot)
        if not cached:
            return None
        if cached[0] != key:
            return None
        if cache.pop(slot, None) is not None:  # another thread may have cleared it
            cache[slot] = cached  # most recently used
        return cached[1]

    def _store_overlay_html(self, template: str, html: str, key=None) -> None:
        cache = getattr(self, "_overlay_html_cache", None)
        if not isinstance(cache, dict):
            return
        if key is None:
            key = self._overlay_html_cache_key(template)
        slot = self._overlay_html_slot(template, key)
        cache.pop(slot, None)
        while len(cache) >= self._OVERLAY_HTML_CACHE_MAX:
            cache.pop(next(iter(cache)))
        cache[slot] = (key, html)

    def _runtime_path_index(self) -> Dict[str, List[str]]:
        """Map runtime database paths to templates that mirror them."""
        generation = getattr(self, "_template_config_generation", 0)
        cached = getattr(self, "_runtime_path_index_cache", None)
        if cached and cached[0] == generation:
            return cached[1]
        index: Dict[str, List[str]] = {}
        parser = self.template_config_parser
        for config_name in parser.get_config_files():
            config = parser.load_config(
                config_name, include_dynamic_controls=True, copy_result=False
            )
            dynamic_controls = (config or {}).get("dynamic_controls") or {}
            for element in dynamic_controls.get("elements", []):
                if not isinstance(element, dict):
                    continue
                persist = element.get("persist")
                if not isinstance(persist, dict):
                    continue
                path = persist.get("runtime_database_path")
                if isinstance(path, str) and path:
                    index.setdefault(path, []).append(config_name)
                    break
        self._runtime_path_index_cache = (generation, index)
        return index

    def _source_control_templates_for_runtime_path(self, db_path: str) -> List[str]:
        """Return template names whose dynamic controls mirror the given runtime DB path."""
        if not db_path or not isinstance(db_path, str):
            return []
        try:
            return list(self._runtime_path_index().get(db_path, ()))
        except Exception as e:
            logger.debug(
                "Unable to resolve source-control templates for %s: %s", db_path, e
            )
            return []

    def _emit_source_controls_state_update(
        self,
        *,
        reason: str,
        template_names: Optional[List[str]] = None,
        db_path: Optional[str] = None,
        action: Optional[str] = None,
        event_name: Optional[str] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Broadcast a lightweight signal so source-control UIs can reload live values."""
        payload = {
            "reason": reason,
            "template_names": template_names or [],
            "db_path": db_path,
            "action": action,
            "event_name": event_name,
            "data": data or {},
            "timestamp": int(time.time() * 1000),
        }
        # Called from both the gevent hub (socket handlers) and foreign threads
        # (NiceGUI persist path), so use the thread-safe emit.
        self.safe_emit("source_controls_state_update", payload)
        try:
            from .uiwindows import sourcecontrols

            sourcecontrols.mark_source_controls_dirty(payload)
        except Exception as e:
            logger.debug("Unable to notify NiceGUI source controls: %s", e)

    def _broadcast_source_control_runtime_path_update(
        self, db_path: str, state: Optional[Dict[str, Any]]
    ) -> None:
        """Broadcast runtime DB writes that affect source-control values."""
        template_names = self._source_control_templates_for_runtime_path(db_path)
        if not template_names:
            return
        # /api/template-configs embeds these runtime values: drop it before
        # telling Source Controls to reload.
        with self._dynamic_controls_cache_lock:
            self._dynamic_controls_cache = None
        self._emit_source_controls_state_update(
            reason="runtime_db_update",
            template_names=template_names,
            db_path=db_path,
            data=state if isinstance(state, dict) else {},
        )

    @staticmethod
    def _dynamic_control_element_for_action(
        config: Dict[str, Any], action: str
    ) -> Optional[Dict[str, Any]]:
        """Return the dynamic_controls element whose action (or counter action) matches."""
        dc = config.get("dynamic_controls") or {}
        for el in dc.get("elements", []):
            if not isinstance(el, dict):
                continue
            candidates = []
            if el.get("action"):
                candidates.append(el["action"])
            for k in ("action_increment", "action_decrement", "action_reset"):
                if el.get(k):
                    candidates.append(el[k])
            if action in candidates:
                return el
        return None

    @staticmethod
    def _coerce_persisted_control_value(raw: Any, value_type: str) -> Any:
        vt = (value_type or "str").strip().lower()
        if vt in ("any", "raw", "json"):
            return raw
        if vt in ("int_nonneg", "uint", "nonneg_int"):
            return max(0, int(float(raw)))
        if vt in ("int_min1", "positive_int"):
            return max(1, int(float(raw)))
        if vt in ("int", "integer"):
            return int(float(raw))
        if vt in ("float", "number", "double"):
            return float(raw)
        if vt in ("bool", "boolean"):
            if isinstance(raw, bool):
                return raw
            if isinstance(raw, str):
                return raw.strip().lower() in ("1", "true", "yes", "on")
            return bool(raw)
        if vt in ("str", "string", "text"):
            return str(raw)
        logger.warning("Unknown persist value_type %r, storing as string", value_type)
        return str(raw)

    def register_standalone_template_relay_handlers(self):
        """Register a generic WebSocket relay handler for standalone source_controls template"""
        try:

            @self.socketio.on("source_controls_relay")
            def handle_source_controls_relay(data):
                """
                Generic relay handler for source controls events

                Args:
                    data (dict): Dictionary containing:
                        - event_name (str): The WebSocket event name to emit
                        - target_template (str): The target template name (for logging)
                        - event_data (dict): The data to send with the event
                """
                if _reject_non_localhost_socket():
                    return {"success": False, "error": "Forbidden"}
                try:
                    if not isinstance(data, dict):
                        logger.error(
                            "Invalid data format for source_controls_relay: must be a dictionary"
                        )
                        return {"success": False, "error": "Invalid data format"}

                    event_name = data.get("event_name")
                    target_template = data.get("target_template", "unknown")
                    event_data = data.get("event_data", {})

                    if not event_name:
                        logger.error("Missing event_name in source_controls_relay")
                        return {"success": False, "error": "Missing event_name"}
                    if not isinstance(event_name, str) or not _RELAY_EVENT_NAME_RE.match(
                        event_name
                    ):
                        logger.warning(
                            "Rejected source_controls_relay event_name %r", event_name
                        )
                        return {"success": False, "error": "Invalid event_name"}
                    catalog = getattr(self, "_registered_dynamic_handlers", None)
                    if catalog and event_name not in catalog:
                        # An overlay made since the last scan, or one past the scan's limit.
                        self._register_controls_of(target_template)
                    if catalog and event_name not in catalog:
                        logger.warning(
                            "Rejected source_controls_relay unknown event %s",
                            event_name,
                        )
                        return {"success": False, "error": "Unknown event_name"}

                    # Log the relay
                    logger.debug(
                        "Source controls relay: %s -> %s with data: %s", event_name, target_template, event_data
                    )

                    prefix = f"{target_template}_"
                    if event_name.startswith(prefix):
                        action = event_name[len(prefix):]
                        # Controls that are saved with the overlay, as in the app's own tab.
                        self.persist_template_control_change(
                            target_template, action, event_data if isinstance(event_data, dict) else {}
                        )
                    else:
                        action = event_name.split("_", 1)[1] if "_" in event_name else None

                    # Emit the event to all connected clients
                    self.socketio.emit(event_name, event_data)
                    self._emit_source_controls_state_update(
                        reason="relay_event",
                        template_names=[target_template] if target_template else [],
                        action=action,
                        event_name=event_name,
                        data=event_data if isinstance(event_data, dict) else {},
                    )

                    return {
                        "success": True,
                        "event_name": event_name,
                        "target_template": target_template,
                    }

                except Exception as e:
                    logger.error(
                        f"Error in source_controls_relay handler: {str(e)}",
                        exc_info=True,
                    )
                    return {"success": False, "error": str(e)}

            logger.debug("Registered generic source controls relay handler")

        except Exception as e:
            logger.error(
                f"Error registering source controls relay handler: {str(e)}",
                exc_info=True,
            )

    def register_template_output_relay(self):
        """
        Re-broadcast events that templates publish as outputs.

        Templates emit results such as ``roulette_result`` or ``wheel_result``
        to the server, which previously dropped them. This catch-all handler
        (it only fires for events with no dedicated handler) forwards any event
        that template discovery lists as an output, so other overlays and
        Spore Studio data feeds can react to it:

        * ``template_output`` envelope ``{template, event, data}`` to everyone
          (including the emitter, so a template can react to its own widgets);
        * the raw event name to everyone else, for plain event bindings.

        A result of a pretend page (_is_preview_page) goes to pretend pages only: a test in the
        preview must not add time to a live subathon timer. A result that every open copy of an
        overlay sends is passed on once.
        """
        from .spore_studio import template_outputs as _to

        try:

            @self.socketio.on("*")
            def handle_template_output(event, *args):
                if not _to.is_relayable_event(event):
                    return
                if _reject_save_from_other_computer():
                    return
                try:
                    known = _to.known_output_events()
                    if event not in known:
                        return
                    payload = args[0] if args else {}
                    if not isinstance(payload, dict):
                        payload = {"value": payload}
                    try:
                        if len(fast_json.dumps(payload, default=str)) > 65536:
                            logger.warning("Dropped oversized template output %s", event)
                            return
                    except (TypeError, ValueError):
                        return
                    template = _to.resolve_emitter(event, payload, known)
                    sid = request.sid
                    pretend = self._is_pretend_page(sid)
                    repeated, pretend_had_it = self._is_repeated_output(template, event, payload, pretend)
                    if repeated:
                        return
                    envelope = {"template": template, "event": event, "data": payload}
                    pages = self._pretend_page_sids() if pretend or pretend_had_it else None
                    if pretend and pages is not None:
                        if pages:  # an empty list would send it to everyone
                            self.socketio.emit("template_output", envelope, to=pages)
                            self.socketio.emit(event, payload, to=pages, skip_sid=sid)
                        return
                    skip = pages or []
                    self.socketio.emit("template_output", envelope, skip_sid=skip)
                    self.socketio.emit(event, payload, skip_sid=[sid, *skip])
                    if pretend:
                        return  # a simulation: the overlays may react, connectors don't
                    try:
                        from .connector_integration import emit_template_output

                        emit_template_output(template, event, payload)
                    except Exception:
                        logger.debug("Template result connector event skipped", exc_info=True)
                except Exception as e:
                    logger.error("Template output relay error for %s: %s", event, e)

            @self.socketio.on("wheel_pick")
            def handle_wheel_pick(data=None):
                return self._pick_wheel(data)

            logger.debug("Registered template output relay")
        except Exception as e:
            logger.error("Error registering template output relay: %s", e, exc_info=True)

    def get_registered_dynamic_handlers(self):
        """Get a list of all registered dynamic control handlers"""
        if hasattr(self, "_registered_dynamic_handlers"):
            return sorted(list(self._registered_dynamic_handlers))
        return []

    def clear_dynamic_handlers(self):
        """Clear all registered dynamic handlers (useful for reloading)"""
        if hasattr(self, "_registered_dynamic_handlers"):
            self._registered_dynamic_handlers.clear()
            logger.debug("Cleared all registered dynamic handlers")

    def get_registered_template_routes(self):
        """Get detailed information about registered template routes"""
        try:
            routes_info = {
                "template_routes": sorted(list(self._registered_template_routes)),
                "total_routes": len(self._registered_template_routes),
                "flask_rules": [],
                "template_files_on_disk": [],
            }

            # Get Flask URL rules for template routes
            for rule in self.app.url_map.iter_rules():
                if rule.endpoint.startswith("route_"):
                    routes_info["flask_rules"].append(
                        {
                            "rule": str(rule.rule),
                            "endpoint": rule.endpoint,
                            "methods": sorted(rule.methods),
                        }
                    )

            # Get actual template files on disk
            if os.path.exists(self.template_dir):
                html_files = glob.glob(os.path.join(self.template_dir, "*.html"))
                routes_info["template_files_on_disk"] = sorted(
                    [os.path.basename(f).replace(".html", "") for f in html_files]
                )

            # Check for discrepancies
            registered_set = set(routes_info["template_routes"])
            on_disk_set = set(routes_info["template_files_on_disk"])

            routes_info["discrepancies"] = {
                "registered_but_missing_file": sorted(registered_set - on_disk_set),
                "file_exists_but_not_registered": sorted(on_disk_set - registered_set),
            }

            return routes_info

        except Exception as e:
            logger.error(
                f"Error getting registered template routes: {str(e)}", exc_info=True
            )
            return {
                "error": str(e),
                "template_routes": [],
                "total_routes": 0,
                "flask_rules": [],
                "template_files_on_disk": [],
            }

    def force_route_resync(self):
        """Force a complete resynchronization of template routes"""
        try:
            logger.info("Forcing complete route resynchronization...")

            # Clear tracking
            self._registered_template_routes.clear()

            # Rebuild URL map
            if not self._rebuild_url_map():
                logger.error("Route resynchronization failed: URL map was not rebuilt")
                return False

            logger.info("Route resynchronization completed")
            return True

        except Exception as e:
            logger.error(
                f"Error during route resynchronization: {str(e)}", exc_info=True
            )
            return False

    # The broadcast helpers below are called from native threads (alert
    # processor, Twitch EventSub, chatbot, PSN, NiceGUI), so they must go
    # through safe_emit -- never self.socketio.emit directly.

    def _resend_interrupted_alert(self, sid: str, route: str) -> None:
        """An overlay that was refreshed in the middle of an alert gets that alert again."""
        from . import alert_images, alert_processor
        from .alert_playback_session import get_session

        session = get_session()
        if session is None or session.finished or self._is_preview_page(sid):
            return
        payload, newly_finished = session.note_returned(sid, route)
        _apply_playback_session_finished(newly_finished)
        if payload is None:
            return
        logger.info("Alert seq=%s plays again: '%s' was refreshed while it played", session.seq, route)
        alert_processor.note_current_alert_restarted(session.seq)
        self.safe_emit("next_alert", alert_images.remembered(payload), to=sid)

    def next_alert(self, alert_data):
        """
        Trigger a 'next_alert' websocket event

        Args:
            alert_data (dict): Alert data to send as JSON
        """
        from . import alert_images
        from .alert_playback_session import keep_payload

        alert_data = alert_images.remembered(alert_data)
        keep_payload(alert_data)
        ok = self.safe_emit("next_alert", alert_data)
        if ok and logger.isEnabledFor(logging.DEBUG):
            logger.debug("Sent next_alert: %s", alert_data)
        return ok

    def _emit_logged(self, event: str, data: Any, label: str = "") -> bool:
        """safe_emit, plus a debug line with what was sent."""
        ok = self.safe_emit(event, data)
        if ok and logger.isEnabledFor(logging.DEBUG):
            logger.debug("Sent %s: %s", label or event, data)
        return ok

    def activity_feed_alert(self, alert_data):
        """
        Trigger an 'activity_feed_alert' websocket event specifically for the activity feed

        Args:
            alert_data (dict): Alert data to send as JSON to activity feed

        The chat overlay writes a line for every ``activity_feed_alert``. Events that only
        belong in the feed (``alertutils.FEED_ROW_ONLY_TYPES``) go out as ``activity_feed_row``,
        which only the feed listens to.
        """
        badge = str((alert_data or {}).get("badge_type") or "").lower() if isinstance(alert_data, dict) else ""
        event = "activity_feed_row" if badge in alertutils.FEED_ROW_ONLY_TYPES else "activity_feed_alert"
        return self._emit_logged(event, alert_data)

    def instant_alert(self, alert_data):
        """
        Trigger an 'instant_alert' websocket event for immediate alert notifications

        Args:
            alert_data (dict): Alert data to send as JSON for instant alerts
        """
        from .alert_payloads import with_common_names

        alert_data = self._with_alert_images(self._with_alert_media(with_common_names(alert_data)))
        ok = self.safe_emit("instant_alert", alert_data)
        if ok and logger.isEnabledFor(logging.DEBUG):
            logger.debug("Sent instant_alert: %s", alert_data)
        return ok

    @staticmethod
    def _with_alert_media(alert_data):
        """Add ``alert_media`` (``gif_dir`` / ``gif_name``): the picture set for this alert.

        Read from the stored alert, so it is the alert that was picked for this event; an alert
        with a random picture folder picks one here, so the queued alert can show another. A
        failed lookup never holds up the alert.
        """
        if not isinstance(alert_data, dict) or "alert_media" in alert_data:
            return alert_data
        try:
            media = None
            alert_id = str(alert_data.get("alert_id") or "")
            manager = getattr(alertutils, "alert_state_manager", None)
            stored = manager.get_stored_alert_by_id(alert_id) if alert_id and manager is not None else None
            if isinstance(stored, dict):
                from . import alert_rules

                alert_rules.pick_random_visual(stored)
                if stored.get("gif_name"):
                    media = {"gif_dir": stored.get("gif_dir") or "", "gif_name": stored["gif_name"]}
            if not media:
                media = alertutils.resolve_chat_alert_media(alert_data)
            if isinstance(media, dict) and media.get("gif_name"):
                return {**alert_data, "alert_media": {
                    "gif_dir": str(media.get("gif_dir") or ""), "gif_name": str(media["gif_name"])}}
        except Exception as e:
            logger.debug("No alert media for instant_alert: %s", e)
        return alert_data

    def _with_alert_images(self, alert_data, to: Optional[str] = None, avatar_name: str = ""):
        """Add ``images``: the service's own picture links (avatar, cheermote, badge...).

        Links that have to be looked up first follow in an ``alert_images`` event.
        """
        from . import alert_images

        return alert_images.attach(
            alert_data,
            lambda alert_id, images: self.safe_emit(
                "alert_images", {"alert_id": alert_id, "images": images}, to=to),
            avatar_name=avatar_name)

    def _preview_alert(self, event: str, body: Any, sid: str) -> Any:
        """A preview button's alert with real pictures: the channel's art and the streamer's avatar."""
        if event not in ("instant_alert", "next_alert") or not isinstance(body, dict):
            return body
        try:
            from . import twitch

            name = str(getattr(getattr(twitch.get_twitch_api(), "user", None), "login", "") or "")
            if not name:  # nobody signed in: never look up a made-up viewer
                return body
            alert_id = body.get("alert_id") or f"preview-{time.time_ns()}"
            return self._with_alert_images({**body, "alert_id": alert_id}, sid, name)
        except Exception as e:
            logger.debug("No pictures for a preview alert: %s", e)
            return body

    def giftsub_duration_update(self, alert_id: str, duration_months: int) -> bool:
        """Tell overlays how many months an already shown gift covers (Twitch says it late)."""
        return self.safe_emit("giftsub_duration_update", {
            "alert_id": str(alert_id or ""), "duration_months": int(duration_months or 0)})

    def new_message(self, message_data):
        """
        Trigger a 'new_message' websocket event

        Args:
            message_data (dict): Message data to send as JSON
        """
        from .chat_emotes import with_parts

        return self._emit_logged("new-message", with_parts(message_data))

    def broadcast_overlay_recovery(
        self, service: str = "twitch", reason: str = "reconnected"
    ) -> bool:
        """Tell overlay browser sources to re-sync after a service reconnects."""
        payload = {"service": service, "reason": reason}
        ok = self.safe_emit("overlay-recovery", payload)
        if ok:
            logger.info("Broadcast overlay-recovery for %s (%s)", service, reason)
        return ok

    def message_moderation(self, moderation_data):
        """
        Trigger a 'message_moderation' websocket event

        Args:
            moderation_data (dict): Moderation data to send as JSON
        """
        return self._emit_logged("message_moderation", moderation_data)

    def state(self, state_data):
        """
        Trigger a 'state' websocket event

        Args:
            state_data (dict): State data to send as JSON
        """
        return self._emit_logged("state", state_data, "state update")

    def pause_status_update(self):
        """
        Broadcast pause status update to all connected clients
        """
        try:
            global ALERTS_PAUSED

            logger.info(f"Broadcasting pause status update: paused={ALERTS_PAUSED}")

            # Send specific pause/resume events (for backward compatibility)
            if ALERTS_PAUSED:
                self.safe_emit("alerts_paused", {"paused": True})
            else:
                self.safe_emit("alerts_resumed", {"paused": False})

            # Send general status update (primary event)
            self.safe_emit("pause_status_update", {"paused": ALERTS_PAUSED})

            # Also emit legacy pause_alerts event for any templates that only listen for this
            self.safe_emit("pause_alerts", {"paused": ALERTS_PAUSED})

            logger.info(
                f"Successfully broadcasted pause status update: paused={ALERTS_PAUSED}"
            )
            return True
        except Exception as e:
            logger.error(
                f"Error broadcasting pause status update: {str(e)}", exc_info=True
            )
            return False

    def mute_status_update(self):
        """Broadcast mute status update to all connected clients."""
        try:
            global ALERTS_MUTED

            logger.info(f"Broadcasting mute status update: muted={ALERTS_MUTED}")
            self.safe_emit("mute_status_update", {"muted": ALERTS_MUTED})
            _sync_mute_button_state()
            broadcast_alert_queue_state()
            logger.info(
                f"Successfully broadcasted mute status update: muted={ALERTS_MUTED}"
            )
            return True
        except Exception as e:
            logger.error(
                f"Error broadcasting mute status update: {str(e)}", exc_info=True
            )
            return False

    def hype_train_status_update(self, is_active, hype_train_data=None):
        """
        Broadcast hype train status update to all connected clients

        Args:
            is_active (bool): Whether the hype train is currently active
            hype_train_data (dict, optional): Additional hype train data
        """
        try:
            status_data = {"active": is_active, "timestamp": datetime.now().isoformat()}

            # Add additional hype train data if provided
            if hype_train_data:
                status_data.update(hype_train_data)

            self.safe_emit("hype_train_active", self._hype_train.note(status_data))
            logger.debug("Emitted hype_train_active event: active=%s", is_active)

            return True
        except Exception as e:
            logger.error(
                f"Error broadcasting hype train status update: {str(e)}", exc_info=True
            )
            return False

    def register_streamdeck_websocket_handlers(self):
        """Register WebSocket event handlers for Stream Deck communication"""
        logger.info("Registering Stream Deck WebSocket handlers")

        @self.socketio.on("streamdeck_toggle_alerts")
        def handle_streamdeck_toggle_alerts(data=None):
            """Handle SocketIO event to toggle alert pause/resume status"""
            try:
                old_status = ALERTS_PAUSED
                set_alerts_paused(not ALERTS_PAUSED)

                logger.info(
                    f"Stream Deck: Alerts paused status changed from {old_status} to {ALERTS_PAUSED}"
                )

                # Emit appropriate events to all connected templates
                if ALERTS_PAUSED:
                    self.socketio.emit("alerts_paused", {"paused": True})
                else:
                    self.socketio.emit("alerts_resumed", {"paused": False})

                # Also emit the general status update
                self.socketio.emit("pause_status_update", {"paused": ALERTS_PAUSED})

                # Send response back to Stream Deck
                response = {
                    "success": True,
                    "paused": ALERTS_PAUSED,
                    "message": f"Alerts {'paused' if ALERTS_PAUSED else 'resumed'}",
                }

                # Handle SocketIO client response format
                if data and isinstance(data, dict) and "requestId" in data:
                    # Send response back to the specific client via the 'response' event
                    self.socketio.emit(
                        "response",
                        {**response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                    # Also emit connection status update for UI
                    self.socketio.emit(
                        "connection_status_update",
                        {"connected": response.get("connected", True)},
                        to=request.sid,
                    )
                else:
                    # Return for direct handler response
                    return response

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error toggling alerts: {str(e)}", exc_info=True
                )
                error_response = {
                    "success": False,
                    "error": str(e),
                    "message": "Failed to toggle alerts",
                }

                # Handle SocketIO client error response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**error_response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return error_response

        @self.socketio.on("streamdeck_get_pause_status")
        def handle_streamdeck_get_pause_status(data=None):
            """Handle SocketIO event to get current alert pause status"""
            try:
                global ALERTS_PAUSED

                response = {
                    "success": True,
                    "paused": ALERTS_PAUSED,
                    "message": f"Alerts are currently {'paused' if ALERTS_PAUSED else 'active'}",
                }

                # Handle SocketIO client response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return response

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error getting pause status: {str(e)}", exc_info=True
                )
                error_response = {
                    "success": False,
                    "error": str(e),
                    "message": "Failed to get pause status",
                }

                # Handle SocketIO client error response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**error_response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return error_response

        @self.socketio.on("streamdeck_get_template_actions")
        def handle_streamdeck_get_template_actions(data=None):
            """Handle SocketIO event to get available template actions from template configurations"""
            try:
                logger.info("Stream Deck: SocketIO get_template_actions event received")
                actions_list = []
                template_configs = self.template_config_parser.get_config_files()
                logger.debug(
                    "Stream Deck: Found %s template configs", len(template_configs)
                )

                for template_name in template_configs:
                    try:
                        # Load template configuration with Stream Deck options and dynamic controls
                        config = self.template_config_parser.load_config(
                            template_name,
                            include_dynamic_controls=True,
                            include_streamdeck_options=True,
                        )

                        if isinstance(config, dict) and "streamdeck_options" in config:
                            streamdeck_options = config["streamdeck_options"]

                            if "actions" in streamdeck_options:
                                template_actions = streamdeck_options["actions"]

                                for (
                                    action_key,
                                    action_config,
                                ) in template_actions.items():
                                    if isinstance(action_config, dict):
                                        action_info = {
                                            "template_name": template_name,
                                            "action_key": action_key,
                                            "action_name": action_config.get(
                                                "name", action_key
                                            ),
                                            "description": action_config.get(
                                                "description", ""
                                            ),
                                            "event": action_config.get(
                                                "event", f"{template_name}_{action_key}"
                                            ),
                                            "default_data": action_config.get(
                                                "default_data", {}
                                            ),
                                            "template_description": streamdeck_options.get(
                                                "description", ""
                                            ),
                                            "category": "streamdeck_action",
                                        }

                                        actions_list.append(action_info)

                        # Also check for dynamic controls that can be used as actions
                        if isinstance(config, dict) and "dynamic_controls" in config:
                            dynamic_controls = config["dynamic_controls"]

                            if "elements" in dynamic_controls:
                                for element in dynamic_controls["elements"]:
                                    if (
                                        isinstance(element, dict)
                                        and "action" in element
                                    ):
                                        element_type = element.get("type", "")
                                        action_name = element.get("action", "")

                                        # Create action info for dynamic controls
                                        action_info = {
                                            "template_name": template_name,
                                            "action_key": f"{template_name}_{action_name}",
                                            "action_name": element.get(
                                                "label", action_name
                                            ),
                                            "description": element.get(
                                                "description", ""
                                            ),
                                            "event": f"{template_name}_{action_name}",
                                            "default_data": {},
                                            "element_type": element_type,
                                            "category": "dynamic_control",
                                        }

                                        # Add type-specific data based on element configuration
                                        if element_type == "counter_control":
                                            action_info["default_data"] = (
                                                _dynamic_counter_control_default_data(
                                                    element
                                                )
                                            )
                                        elif element_type in [
                                            "number_input",
                                            "text_input",
                                        ]:
                                            if "value" in element:
                                                if element_type == "number_input":
                                                    action_info["default_data"] = {
                                                        "value": element.get("value", 0)
                                                    }
                                                else:
                                                    action_info["default_data"] = {
                                                        "text": element.get("value", "")
                                                    }
                                        elif element_type == "button":
                                            action_info["default_data"] = {}

                                        _finish_dynamic_control_action(action_info, element, actions_list)
                                        actions_list.append(action_info)

                    except Exception as e:
                        logger.warning(
                            f"Error processing template {template_name}: {str(e)}"
                        )
                        continue

                logger.debug(
                    "Stream Deck: Found %s template actions across %s templates", len(actions_list), len(template_configs)
                )

                response = {
                    "success": True,
                    "actions": actions_list,
                    "count": len(actions_list),
                    "templates_count": len(template_configs),
                    "message": f"Found {len(actions_list)} actions from {len(template_configs)} templates",
                }

                # Handle SocketIO client response format
                if logger.isEnabledFor(logging.DEBUG):
                    logger.debug(
                        "Stream Deck: Sending template actions response to SID %s: %s", request.sid, response
                    )
                if data and isinstance(data, dict) and "requestId" in data:
                    # Emit specific response event for template actions list
                    self.socketio.emit(
                        "streamdeck_template_actions_response", response, to=request.sid
                    )
                    self.socketio.emit(
                        "response",
                        {**response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return response

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error getting template actions: {str(e)}",
                    exc_info=True,
                )
                error_response = {
                    "success": False,
                    "error": str(e),
                    "actions": [],
                    "count": 0,
                    "message": "Failed to load template actions",
                }

                # Handle SocketIO client error response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**error_response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return error_response

        @self.socketio.on("streamdeck_check_connection")
        def handle_streamdeck_check_connection(data=None):
            """Handle SocketIO event to check server connection and status"""
            try:
                global ALERTS_PAUSED
                global web_engine_running

                response = {
                    "success": True,
                    "connected": True,
                    "server_running": web_engine_running,
                    "alerts_paused": ALERTS_PAUSED,
                    "timestamp": datetime.now().isoformat(),
                    "message": "Mycelian server is running and responsive",
                }

                # Handle SocketIO client response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return response

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error in connection check: {str(e)}", exc_info=True
                )
                error_response = {
                    "success": False,
                    "connected": False,
                    "error": str(e),
                    "message": "Server error occurred",
                }

                # Handle SocketIO client error response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**error_response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return error_response

        @self.socketio.on("streamdeck_get_template_configs")
        def handle_streamdeck_get_template_configs(data=None):
            """Handle SocketIO event to get template configurations for Stream Deck integration"""
            try:
                # Get template configurations with Stream Deck options
                streamdeck_configs = (
                    self.template_config_parser.get_streamdeck_configs()
                )

                # Also include templates with dynamic controls as fallback
                dynamic_configs = {}
                all_configs = self.template_config_parser.get_config_files()

                for config_name in all_configs:
                    if config_name not in streamdeck_configs:
                        try:
                            config = self.template_config_parser.load_config(
                                config_name, include_dynamic_controls=True
                            )
                            if (
                                isinstance(config, dict)
                                and "dynamic_controls" in config
                            ):
                                dynamic_configs[config_name] = config
                                logger.debug(
                                    "Included template with dynamic controls: %s", config_name
                                )
                        except Exception as e:
                            logger.warning(
                                f"Error loading dynamic controls for {config_name}: {str(e)}"
                            )

                # Merge both types of configs
                all_template_configs = {**streamdeck_configs, **dynamic_configs}

                response = {
                    "success": True,
                    "data": all_template_configs,
                    "count": len(all_template_configs),
                }

                # Handle SocketIO client response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return response

            except Exception as e:
                logger.error(
                    f"Stream Deck: Error getting template configs: {str(e)}",
                    exc_info=True,
                )
                error_response = {
                    "success": False,
                    "error": str(e),
                    "data": {},
                    "count": 0,
                }

                # Handle SocketIO client error response format
                if data and isinstance(data, dict) and "requestId" in data:
                    self.socketio.emit(
                        "response",
                        {**error_response, "requestId": data["requestId"]},
                        to=request.sid,
                    )
                else:
                    return error_response

        # Add response handler for SocketIO client responses
        @self.socketio.on("response")
        def handle_response(data):
            """Handle response events from SocketIO clients"""
            # This handler is mainly for logging - responses are handled by the specific handlers
            logger.debug("Received response event: %s", data)

        logger.info("Stream Deck WebSocket handlers registered successfully")

    def run(self):
        """Run the Flask server"""
        global web_engine_running
        run_error: Optional[BaseException] = None
        with _RUN_GENERATION_LOCK:
            gen = self._run_generation + 1
            self._run_generation = gen
            gens = self.__dict__.setdefault("_run_thread_generations", {})
            gens[threading.get_ident()] = gen
        self._server_started_at = time.monotonic()
        try:
            logger.info("Starting WebEngine server on %s:%s", self.host, self.port)
            self.is_running = True
            web_engine_running = True
            self._last_run_error = None
            self._server_thread_ident = threading.get_ident()
            self._size_hub_threadpool()
            # This thread gets a fresh gevent hub, so greenlets armed by an
            # earlier run (e.g. one whose bind failed while a foreign process
            # held the port) never run here: re-arm them for this hub (TH-02).
            with self._heartbeat_lock:
                self._heartbeat_task_started = False
            with self._startup_client_sync_lock:
                self._startup_client_sync_started = False
            with self._template_control_emit_worker_lock:
                self._template_control_emit_worker_started = False
            self._template_control_worker_alive = False
            if gen > 1:
                try:
                    self._drop_old_connections()
                except Exception as exc:
                    logger.warning("Old overlay connections could not be closed: %s", exc, exc_info=True)
                # The Spore assets poller greenlet lived on the previous hub.
                try:
                    from .spore_studio import assets_watcher as _aw

                    with _aw._poller_lock:
                        _aw._poller_started = False
                except Exception as exc:
                    logger.debug("Spore assets poller re-arm skipped: %s", exc)
            self._maybe_enable_gevent_blocking_monitor()
            # Arm the heartbeat/watchdog and emit drain worker now instead of on
            # the first request, so a freeze (or queued cross-thread emits)
            # before any client connects is still detected/serviced. The
            # greenlets are spawned on this thread's gevent hub and start
            # running as soon as socketio.run enters the event loop.
            try:
                self.ensure_web_engine_heartbeat()
                self.ensure_startup_client_sync()
                self.ensure_overlay_keeper()
                self.ensure_template_control_emit_worker()
            except Exception as exc:
                logger.debug("WebEngine startup worker arm failed: %s", exc)
            # Enable debug mode for template reloading, but disable the reloader to avoid conflicts with our threading
            self.socketio.run(
                self.app,
                host=self.host,
                port=self.port,
                debug=False,
                use_reloader=False,
                **self._remember_connections(),
            )
        except Exception as e:
            run_error = e
            logger.error(f"Error running WebEngine server: {str(e)}", exc_info=True)
            # A superseded run (frozen hub that unblocked after a restart) must
            # not mark the new server stopped or schedule another restart.
            if gen == self._run_generation:
                self._last_run_error = str(e)
                self.is_running = False
                web_engine_running = False
                if _is_addr_in_use(e):
                    self._log_port_holder_hint()
                    # Foreign holder (e.g. macOS AirPlay): wait/retry on 5000 without
                    # consuming auto-restart attempts. Own leftover with health still
                    # serving goes through the normal restart path.
                    if self._probe_health_endpoint():
                        try:
                            self.request_restart(f"server exited with error: {e}")
                        except Exception as restart_exc:
                            logger.debug(
                                "WebEngine post-crash restart scheduling failed: %s",
                                restart_exc,
                            )
                    else:
                        try:
                            self._schedule_foreign_port_wait()
                        except Exception as wait_exc:
                            logger.debug(
                                "WebEngine foreign port wait scheduling failed: %s",
                                wait_exc,
                            )
                else:
                    # Schedule recovery immediately instead of waiting for the next
                    # supervisor poll (cooldown/attempt-gated inside request_restart).
                    try:
                        self.request_restart(f"server exited with error: {e}")
                    except Exception as restart_exc:
                        logger.debug(
                            "WebEngine post-crash restart scheduling failed: %s",
                            restart_exc,
                        )
        finally:
            gens = getattr(self, "_run_thread_generations", None)
            if gens is not None:
                gens.pop(threading.get_ident(), None)
            superseded = gen != self._run_generation
            if not superseded:
                self.is_running = False
                web_engine_running = False
                self._server_thread_ident = None
                if run_error is not None and self._last_run_error is None:
                    self._last_run_error = str(run_error)
            thread_alive = self._thread_alive()
            logger.warning(
                "WebEngine server stopped (host=%s port=%s connected_clients=%s "
                "thread_alive=%s error=%s%s)",
                self.host,
                self.port,
                self._get_socket_connected_count(),
                thread_alive,
                run_error,
                "; superseded by a newer run" if superseded else "",
            )

    def start(self):
        """Start the WebEngine server in a separate thread"""
        global web_engine_running, web_engine_instance
        if self.server_thread is None or not self.server_thread.is_alive():
            chat_session.get_chat_session().start(get_data_path("data/chat_session.json"))
            self.server_thread = threading.Thread(target=self.run)
            self.server_thread.daemon = True
            self.server_thread.start()
            logger.debug("WebEngine server thread started")
            # Wait a moment for the server to start
            time.sleep(1)
            web_engine_running = self.is_running
            web_engine_instance = self  # Set global instance

            # Spore Studio asset hot-reload poller is scheduled from the first
            # Socket.IO connect (see handle_connect) so emits run on gevent.
        else:
            logger.warning("WebEngine server thread already running")

    def stop(self):
        """Stop the WebEngine server"""
        global web_engine_running
        self._stop_twitch_api_worker()
        port_open = self._port_is_open()
        if not self.is_running and not self._thread_alive() and not port_open:
            logger.debug("WebEngine stop: already stopped")
            return

        if self.is_running:
            logger.debug("Stopping WebEngine server")
        elif port_open or self._thread_alive():
            logger.debug(
                "Stopping WebEngine server (zombie: is_running=%s thread_alive=%s "
                "port_open=%s)",
                self.is_running,
                self._thread_alive(),
                port_open,
            )

        try:
            def stop_server():
                try:
                    in_request_context = False
                    try:
                        from flask import has_request_context

                        in_request_context = has_request_context()
                    except Exception:
                        in_request_context = False

                    if not in_request_context:
                        wsgi_server = getattr(self.socketio, "wsgi_server", None)
                        server_alive = self._thread_alive()
                        if wsgi_server is not None or server_alive:
                            self.socketio.stop()
                    self._close_listener()
                except AttributeError as e:
                    logger.debug("socketio.stop() no-op during shutdown: %s", e)
                except Exception as e:
                    logger.error("Error stopping socketio: %s", e)

            stop_thread = threading.Thread(target=stop_server, name="WebEngineStop")
            stop_thread.daemon = True
            stop_thread.start()
            stop_thread.join(timeout=3.0)
        except Exception as e:
            logger.error("Error stopping WebEngine server: %s", e, exc_info=True)
        finally:
            self.is_running = False
            web_engine_running = False
            self._close_listener()
            logger.debug("WebEngine server stopped")

    def is_alive(self):
        """Check if the web server is running"""
        return (
            self.is_running
            and self.server_thread is not None
            and self.server_thread.is_alive()
        )

    _DYNAMIC_CONTROL_ELEMENT_TYPES = frozenset(
        {
            "button",
            "slider",
            "toggle",
            "counter_control",
            "spin_control",
            "text_input",
            "number_input",
        }
    )

    def _get_template_control_count(self, template_name: str) -> int:
        """Count interactive control elements for a template (matches Source Controls tab)."""
        if not getattr(self, "template_config_parser", None):
            return 0
        try:
            config = self.template_config_parser.load_config(
                template_name, include_dynamic_controls=True
            )
            if not isinstance(config, dict):
                return 0
            if "dynamic_controls" in config:
                elements = config["dynamic_controls"].get("elements", [])
                return len(elements) if isinstance(elements, list) else 0
            elements = config.get("elements", [])
            if not isinstance(elements, list):
                return 0
            control_elements = [
                elem
                for elem in elements
                if isinstance(elem, dict)
                and elem.get("type") in self._DYNAMIC_CONTROL_ELEMENT_TYPES
                and (
                    elem.get("action")
                    or elem.get("action_increment")
                    or elem.get("action_decrement")
                    or elem.get("action_reset")
                )
            ]
            return len(control_elements)
        except Exception as e:
            logger.debug("Could not get control count for %s: %s", template_name, e)
            return 0

    def get_available_source_urls(self):
        """Get a list of all available source URLs (excluding hidden templates)"""
        urls = []

        try:
            # Get base URL
            # A wildcard is only a listener address. Local clients use
            # loopback; clients on another PC must replace it with this
            # computer's LAN IPv4 address.
            base_url = f"http://{self._local_connect_host()}:{self.port}"

            # Use our tracked template routes instead of iterating through Flask rules
            for template_name in sorted(self._registered_template_routes):
                # Check if the template is hidden
                if (
                    hasattr(self, "template_config_parser")
                    and self.template_config_parser
                ):
                    if self.template_config_parser.is_config_hidden(template_name):
                        logger.debug("Skipping hidden template: %s", template_name)
                        continue

                url = f"{base_url}/{quote(template_name)}"
                urls.append(
                    {
                        "name": template_name,
                        "url": url,
                        "type": "template",
                        "description": f"HTML template: {template_name}.html",
                    }
                )

            for entry in urls:
                count = self._get_template_control_count(entry["name"])
                if count:
                    entry["type"] = "template_with_controls"
                    entry["description"] = f"HTML template with controls: {entry['name']}.html"
                    entry["has_dynamic_controls"] = True
                    entry["control_count"] = count

            try:
                from .spore_studio.containers import (
                    container_source_record,
                    list_container_models,
                )

                for model in list_container_models():
                    if not model.get("enabled", True):
                        continue
                    urls.append(container_source_record(model, base_url))
            except Exception as exc:
                logger.error("Could not list container source URLs: %s", exc)

            logger.debug(
                "Found %s available source URLs (hidden templates excluded)", len(urls)
            )
            return urls

        except Exception as e:
            logger.error(
                f"Error getting available source URLs: {str(e)}", exc_info=True
            )
            return []

    def broadcast_theme_update(
        self, theme_css: str, theme_name: str, theme_type: str
    ) -> bool:
        """Broadcast a theme update to all connected WebSocket clients.

        Args:
            theme_css: CSS variable string generated by generate_css_variables()
            theme_name: Name of the theme being applied
            theme_type: Theme type ('dark' or 'light')

        Returns:
            True if broadcast was successful, False otherwise
        """
        ok = self.safe_emit(
            "theme_update",
            {
                "css": theme_css,
                "theme_name": theme_name,
                "theme_type": theme_type,
            },
        )
        if ok:
            logger.info(f"Broadcast theme update: {theme_name} ({theme_type})")
        return ok

    def clear_chat(self, platform: str = ""):
        """
        Trigger a 'clear-chat' websocket event to clear all chat messages (of one platform)
        """
        ok = self.safe_emit("clear-chat", {"platform": platform} if platform else None)
        if ok:
            logger.debug("Sent clear-chat event")
        return ok

    def remove_messages(self, message_ids):
        """
        Trigger a 'remove-messages' websocket event to remove specific messages

        Args:
            message_ids (list): List of message IDs to remove
        """
        return self._emit_logged("remove-messages", message_ids)


def broadcast_overlay_recovery(
    service: str = "twitch", reason: str = "reconnected"
) -> bool:
    """Module helper: notify overlay templates that a service recovered."""
    global web_engine_instance
    if web_engine_instance is None:
        return False
    return web_engine_instance.broadcast_overlay_recovery(service, reason)
