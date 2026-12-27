#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Keep overlay pages connected and current without refreshing them by hand.

Three jobs, all driven by what each page reports in ``overlay_hello``:

- **Pages that never loaded.** OBS opened before Mycelian, so its browser sources
  show an error page and run none of our code. Every time OBS WebSocket connects or
  the overlay server starts, sources with no connected page are refreshed (a few
  tries, only those sources). Without OBS WebSocket the OBS helper script does the
  same from a status file (see ``obs_helper_script``).
- **Pages that are out of date.** Served pages carry a revision of their HTML and
  settings. A page that reconnects with an old one, or whose files change on disk,
  is told once to reload or to read its settings again.
- **Bursts of saves.** Settings saves are grouped, so dragging a slider reloads an
  overlay once and not once per step.

Mixed into ``WebEngine``. State is created on first use.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

# One save burst (slider drags, template + settings saved together) = one event.
CONFIG_QUIET_SEC = 0.4
CONFIG_MAX_WAIT_SEC = 2.0

KEEPER_TICK_SEC = 1.0
FILE_CHECK_EVERY_TICKS = 2
HELPER_WRITE_EVERY_SEC = 5.0

# Open pages reconnect within about 3 s; after this, a silent source never loaded.
OBS_GRACE_SEC = 4.0
# OBS that opens while Mycelian runs is still loading its scenes when it connects.
OBS_JUST_OPENED_GRACE_SEC = 10.0
OBS_ROUND_WAIT_SEC = (12.0, 30.0)
OBS_MAX_ROUNDS = 3
OBS_REQUEST_TIMEOUT_SEC = 60.0
NO_CONTROL_NOTICE_AFTER_SEC = 25.0

_SHARED_SCRIPTS = ("socket.io.min.js", "overlay_recovery.js", "alert_queue.js", "template_logger.js")
_REV_SCRIPT_RE = re.compile(r"<script>window\.__MYCELIAN_REV__=.*?</script>")


def _is_obs_user_agent(user_agent: Any) -> bool:
    """True for OBS browser sources and docks (or when the client sent nothing)."""
    text = str(user_agent or "")
    return not text or "OBS/" in text


def inject_overlay_revision(html: str, revs: Optional[Tuple[str, str]]) -> str:
    """Stamp the page with the HTML and settings revision it was rendered from."""
    if not revs or not isinstance(html, str):
        return html
    tag = (
        "<script>window.__MYCELIAN_REV__="
        + json.dumps({"html": revs[0], "config": revs[1]}, separators=(",", ":"))
        + "</script>"
    )
    if _REV_SCRIPT_RE.search(html):
        return _REV_SCRIPT_RE.sub(lambda _m: tag, html, count=1)
    if "</head>" in html:
        return html.replace("</head>", tag + "\n</head>", 1)
    return html


class _SyncState:
    def __init__(self) -> None:
        self.lock = HubSafeLock()
        self.instance = uuid.uuid4().hex
        # sid -> {route, obs, html, config}: pages that said hello.
        self.clients: Dict[str, Dict[str, Any]] = {}
        # route -> epoch second an OBS source last loaded it from this server run.
        self.served: Dict[str, int] = {}
        # Settings events waiting for a burst to end: template -> (first call, timer).
        self.config_pending: Dict[str, Tuple[float, threading.Timer]] = {}
        # Last settings revision sent out, so the file check doesn't repeat it.
        self.config_sent: Dict[str, str] = {}
        # path -> ((mtime_ns, size), digest)
        self.digests: Dict[str, Tuple[Tuple[int, int], str]] = {}


class OverlaySyncMixin:
    """Overlay presence, revisions and refresh rounds for ``WebEngine``."""

    def _overlay_sync(self) -> _SyncState:
        state = self.__dict__.get("_overlay_sync_state")
        if state is None:
            state = self.__dict__.setdefault("_overlay_sync_state", _SyncState())
        return state

    # --- Revisions -------------------------------------------------------

    def _file_digest(self, path: str) -> str:
        """Short content hash of *path* ("" when missing), re-read only when it changed."""
        state = self._overlay_sync()
        try:
            st = os.stat(path)
        except OSError:
            return ""
        stamp = (st.st_mtime_ns, st.st_size)
        cached = state.digests.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        try:
            with open(path, "rb") as fh:
                digest = hashlib.sha1(fh.read()).hexdigest()[:12]
        except OSError:
            return cached[1] if cached else ""
        state.digests[path] = (stamp, digest)
        return digest

    def _shared_scripts_digest(self) -> str:
        from .path_utils import get_assets_path

        return "".join(
            self._file_digest(get_assets_path(f"default_assets/{name}"))[:4] for name in _SHARED_SCRIPTS
        )

    def overlay_revisions(self, route: str) -> Optional[Tuple[str, str]]:
        """``(html, settings)`` revision of what ``/route`` serves now, or None."""
        name = str(route or "")
        if not name or "/" in name or "\\" in name:
            return None
        try:
            html = self._file_digest(os.path.join(self.template_dir, f"{name}.html"))
            if html:
                config = self._file_digest(str(self.template_config_parser.get_config_path(name)))
                return f"{html}-{self._shared_scripts_digest()}", config
            from .spore_studio.containers import container_path

            scene = self._file_digest(str(container_path(name)))
            if scene:
                return f"{scene}-{self._shared_scripts_digest()}", ""
        except Exception as exc:
            logger.debug("Overlay revision for %s skipped: %s", name, exc)
        return None

    # --- Presence --------------------------------------------------------

    def note_overlay_served(self, route: str, user_agent: Any) -> None:
        """An OBS source loaded ``/route`` from this server."""
        if route and "OBS/" in str(user_agent or ""):
            state = self._overlay_sync()
            with state.lock:
                state.served[route] = int(time.time())

    def _sync_overlay_client(self, sid: str, route: str, data: Any, user_agent: Any) -> None:
        """Remember a page that said hello, and bring it up to date if it is behind."""
        info = data if isinstance(data, dict) else {}
        client = {
            "route": route,
            "obs": _is_obs_user_agent(user_agent) and not info.get("embed"),
            "embed": bool(info.get("embed")),
            "html": str(info.get("html") or ""),
            "config": str(info.get("config") or ""),
        }
        state = self._overlay_sync()
        with state.lock:
            state.clients[str(sid)] = client
        if not client["html"]:
            return
        revs = self.overlay_revisions(route)
        if revs is None:
            return
        if client["html"] != revs[0]:
            self.safe_emit("overlay_reload", {"rev": revs[0]}, to=sid)
        elif client["config"] != revs[1]:
            self.safe_emit("template_config_updated", {"template": route, "config_rev": revs[1]}, to=sid)

    def _forget_overlay_client(self, sid: str) -> None:
        state = self._overlay_sync()
        with state.lock:
            state.clients.pop(str(sid), None)

    def open_overlay_pages(self) -> Dict[str, Dict[str, Any]]:
        """``sid -> {route, embed, reloads}`` for every overlay page open now.

        ``reloads``: the page reloads itself when asked. Previews inside the app don't.
        """
        state = self._overlay_sync()
        with state.lock:
            return {
                sid: {"route": c["route"], "embed": c["embed"], "reloads": bool(c["html"]) and not c["embed"]}
                for sid, c in state.clients.items()
            }

    def reload_overlay_pages(self, reason: str) -> None:
        """Reload every open overlay page once per *reason* (each page waits for a playing alert)."""
        for sid, page in self.open_overlay_pages().items():
            if page["reloads"]:
                self.safe_emit("overlay_reload", {"rev": reason}, to=sid)

    def _reset_overlay_clients(self) -> None:
        state = self._overlay_sync()
        with state.lock:
            state.clients.clear()
            state.served.clear()
            state.instance = uuid.uuid4().hex

    def overlay_status(self) -> Dict[str, Dict[str, int]]:
        """``route -> {open, served}`` for OBS pages (lower-case routes).

        A page from before this Mycelian version sends no revision. It counts as not
        open, so it gets one refresh and then keeps itself current.
        """
        state = self._overlay_sync()
        with state.lock:
            out = {route.lower(): {"open": 0, "served": at} for route, at in state.served.items()}
            for client in state.clients.values():
                if client["obs"] and client["html"]:
                    out.setdefault(client["route"].lower(), {"open": 0, "served": 0})["open"] += 1
        return out

    # --- Settings events --------------------------------------------------

    def broadcast_template_config_updated(self, template_name: str) -> None:
        """Tell overlays a template's settings were saved, once per burst of saves."""
        if not template_name:
            return
        name = str(template_name)
        state = self._overlay_sync()
        now = time.monotonic()
        with state.lock:
            pending = state.config_pending.get(name)
            first = pending[0] if pending else now
            if pending:
                pending[1].cancel()
            delay = max(0.0, min(CONFIG_QUIET_SEC, first + CONFIG_MAX_WAIT_SEC - now))
            timer = threading.Timer(delay, self._send_template_config_updated, args=(name,))
            timer.daemon = True
            state.config_pending[name] = (first, timer)
            timer.start()

    def _send_template_config_updated(self, name: str) -> None:
        state = self._overlay_sync()
        with state.lock:
            state.config_pending.pop(name, None)
        revs = self.overlay_revisions(name)
        payload: Dict[str, Any] = {"template": name}
        if revs is not None:
            payload["config_rev"] = revs[1]
            state.config_sent[name] = revs[1]
        # Runs on a timer thread: must be safe_emit.
        self.safe_emit("template_config_updated", payload)
        if revs is not None:
            with state.lock:
                for client in state.clients.values():
                    if client["route"] == name and client["config"]:
                        client["config"] = revs[1]

    # --- Keeper loop --------------------------------------------------------

    def ensure_overlay_keeper(self) -> None:
        """Start the keeper on the current server hub."""
        self.socketio.start_background_task(self._overlay_keeper_loop)

    def _overlay_keeper_loop(self) -> None:
        gen = self._hub_run_generation()
        keeper = OverlayKeeper(self)
        try:
            from .obs_helper_script import register_in_background

            register_in_background()
        except Exception:
            logger.debug("OBS helper check skipped", exc_info=True)
        while self._run_is_current(gen):
            try:
                self.socketio.sleep(KEEPER_TICK_SEC)
            except Exception:
                return
            if not self._run_is_current(gen):
                return
            keeper.tick(time.monotonic())


class OverlayKeeper:
    """One server run's checks: changed files, sources that never loaded, helper status."""

    def __init__(self, engine: Any, now: Optional[float] = None) -> None:
        self.engine = engine
        self.started = time.monotonic() if now is None else now
        self.ticks = 0
        self.seen: Dict[str, Tuple[str, str]] = {}      # route -> revisions already handled
        self.changing: Dict[str, Tuple[str, str]] = {}  # route -> revisions seen one check ago
        self.obs_session = 0
        self.rounds = OBS_MAX_ROUNDS
        self.due = 0.0
        self.pressed: Dict[str, int] = {}
        self.future: Any = None
        self.future_since = 0.0
        self.helper_written_at = 0.0
        self.helper_payload: Any = None
        self.notice_checked = False

    def tick(self, now: float) -> None:
        self.ticks += 1
        steps = [("obs", self.check_obs), ("helper", self.write_helper_status), ("notice", self.check_notice)]
        if self.ticks % FILE_CHECK_EVERY_TICKS == 0:
            steps.insert(0, ("files", self.check_files))
        for label, step in steps:
            try:
                step(now)
            except Exception:
                logger.debug("Overlay keeper: %s check failed", label, exc_info=True)

    # -- Files changed on disk (edited by hand, synced, replaced by an update) --

    def check_files(self, _now: float) -> None:
        eng = self.engine
        state = eng._overlay_sync()
        with state.lock:
            routes = {client["route"] for client in state.clients.values()}
            pending = set(state.config_pending)
        for gone in set(self.seen) - routes:
            self.seen.pop(gone, None)
            self.changing.pop(gone, None)
        for route in routes:
            revs = eng.overlay_revisions(route)
            if revs is None:
                continue
            before = self.seen.get(route)
            if before is None:
                self.seen[route] = revs
                continue
            if revs == before:
                self.changing.pop(route, None)
                continue
            # Two checks in a row must agree, so a file still being written is left alone.
            if self.changing.get(route) != revs or route in pending:
                self.changing[route] = revs
                continue
            self.changing.pop(route, None)
            self.seen[route] = revs
            if revs[0] != before[0]:
                self.reload_outdated(route, revs[0])
            elif state.config_sent.get(route) != revs[1]:
                eng.invalidate_all_template_configs_cache()
                eng.broadcast_template_config_updated(route)

    def reload_outdated(self, route: str, html_rev: str) -> None:
        eng = self.engine
        state = eng._overlay_sync()
        with state.lock:
            sids = [
                sid
                for sid, client in state.clients.items()
                if client["route"] == route and client["html"] and client["html"] != html_rev
            ]
        for sid in sids:
            eng.safe_emit("overlay_reload", {"rev": html_rev}, to=sid)
        if sids:
            logger.info("Template %s changed: reloading %s open page(s)", route, len(sids))

    # -- Sources that never loaded, over OBS WebSocket --

    def check_obs(self, now: float) -> None:
        from .obs_service import obs_service

        session = obs_service.connection_session() if obs_service.is_connected() else 0
        if not session:
            self.obs_session = 0
            self.future = None
            return
        if session != self.obs_session:
            self.obs_session = session
            self.rounds = 0
            self.pressed = {}
            self.future = None
            opened_later = now - self.started > 30.0
            self.due = now + (OBS_JUST_OPENED_GRACE_SEC if opened_later else OBS_GRACE_SEC)
        if self.future is not None:
            if self.future.done():
                self._finish_round(now, self.future)
                self.future = None
            elif now - self.future_since > OBS_REQUEST_TIMEOUT_SEC:
                self.future = None
                self._next_round(now)
            return
        if self.rounds >= OBS_MAX_ROUNDS or now < self.due:
            return
        routes = self.engine.overlay_source_routes()
        if not routes:
            return
        self.future_since = now
        self.future = obs_service.enqueue_refresh_mycelian_browser_sources(
            self.engine.port, routes, status=self.engine.overlay_status, pressed=self.pressed
        )

    def _next_round(self, now: float) -> None:
        wait = OBS_ROUND_WAIT_SEC[min(self.rounds, len(OBS_ROUND_WAIT_SEC) - 1)]
        self.rounds += 1
        self.due = now + wait

    def _finish_round(self, now: float, future: Any) -> None:
        try:
            result = future.result(timeout=0)
        except Exception as exc:
            logger.debug("Overlay keeper: OBS refresh failed: %s", exc)
            self._next_round(now)
            return
        payload = result[2] if isinstance(result, tuple) and len(result) > 2 else None
        if isinstance(result, tuple) and result and result[0] and isinstance(payload, dict):
            if not payload.get("refreshed"):
                self.rounds = OBS_MAX_ROUNDS  # every open source is connected
                return
        self._next_round(now)

    # -- Without OBS WebSocket: the helper script inside OBS --

    def write_helper_status(self, now: float) -> None:
        from . import obs_helper_script as helper
        from .obs_service import obs_service

        if not helper.is_installed():
            return
        status = self.engine.overlay_status()
        routes = {}
        for route in self.engine.overlay_source_routes():
            key = str(route).lower()
            routes[key] = status.get(key) or {"open": 0, "served": 0}
        payload = {
            "version": 1,
            "instance": self.engine._overlay_sync().instance,
            "port": int(self.engine.port),
            "active": not obs_service.is_connected(),
            "routes": routes,
        }
        if payload == self.helper_payload and now - self.helper_written_at < HELPER_WRITE_EVERY_SEC:
            return
        if helper.write_status({**payload, "time": int(time.time())}):
            self.helper_payload = payload
            self.helper_written_at = now

    # -- Neither: say so once instead of leaving blank sources unexplained --

    def check_notice(self, now: float) -> None:
        if self.notice_checked or now - self.started < NO_CONTROL_NOTICE_AFTER_SEC:
            return
        self.notice_checked = True
        from . import obs_helper_script as helper
        from .obs_browser_docks import obs_process_is_running
        from .obs_service import obs_service

        if obs_service.is_connected() or helper.is_installed() or not obs_process_is_running():
            return
        status = self.engine.overlay_status()
        missing: List[str] = [
            route
            for route in helper.saved_source_routes(self.engine.port, self.engine.overlay_source_routes())
            if not (status.get(str(route).lower()) or {}).get("open")
        ]
        if missing:
            helper.notify_sources_not_loaded(missing)
