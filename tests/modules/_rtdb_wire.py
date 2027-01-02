# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for Firebase's Realtime Database on this computer, reached through the real ``firebase_admin``.

It keeps one tree per project, as Firebase does: empty values are not stored, a child can be read and
written by its own path, and a dict whose keys are 0, 1, 2… comes back as a list.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlsplit


def _stored(value: Any) -> Any:
    """What Firebase keeps of *value*: nothing for {} [] and null, and lists become numbered keys."""
    if isinstance(value, list):
        value = {str(i): v for i, v in enumerate(value)}
    if isinstance(value, dict):
        kept = {k: _stored(v) for k, v in value.items()}
        for key in kept:
            if any(c in key for c in ".$#[]/"):
                raise ValueError(f"invalid key {key}")
        return {k: v for k, v in kept.items() if v is not None} or None
    return value


def _sent(node: Any) -> Any:
    if not isinstance(node, dict):
        return node
    out = {k: _sent(v) for k, v in node.items()}
    if out and sorted(out) == sorted(str(i) for i in range(len(out))):
        return [out[str(i)] for i in range(len(out))]
    return out


class RealtimeDatabase:
    def __init__(self) -> None:
        self.projects: Dict[str, Any] = {}
        self.unreadable: set = set()  # paths that answer with an error
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _answer(self, status: int, data: Any) -> None:
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("ETag", "etag")
                self.end_headers()
                self.wfile.write(body)

            def _handle(self) -> None:
                url = urlsplit(self.path)
                query = parse_qs(url.query)
                project = query["ns"][0]
                parts = [unquote(p) for p in url.path.removesuffix(".json").split("/") if p]
                length = int(self.headers.get("Content-Length") or 0)
                value = json.loads(self.rfile.read(length)) if length else None
                try:
                    if self.command == "GET":
                        if "/".join(parts) in outer.unreadable:
                            return self._answer(401, {"error": "Permission denied"})
                        node = outer.read(project, parts)
                        if query.get("shallow") == ["true"] and isinstance(node, dict):
                            node = {k: True for k in node}
                        return self._answer(200, _sent(node))
                    if self.command == "PATCH":
                        for key, item in value.items():
                            outer.write(project, parts + [p for p in key.split("/") if p], item)
                    else:
                        outer.write(project, parts, value)
                    return self._answer(200, value)
                except ValueError as exc:
                    return self._answer(400, {"error": str(exc)})

            do_GET = do_PUT = do_PATCH = do_DELETE = _handle

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.host = f"127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def read(self, project: str, parts: List[str]) -> Any:
        node = self.projects.get(project)
        for part in parts:
            node = node.get(part) if isinstance(node, dict) else None
        return node

    def write(self, project: str, parts: List[str], value: Any) -> None:
        value = _stored(value)
        tree = self.projects.setdefault(project, {})
        trail = [tree]
        for part in parts[:-1]:
            child = trail[-1].get(part)
            if not isinstance(child, dict):
                child = trail[-1][part] = {}
            trail.append(child)
        if value is None:
            trail[-1].pop(parts[-1], None)
        else:
            trail[-1][parts[-1]] = value
        for depth in range(len(trail) - 1, 0, -1):  # an emptied folder is gone too
            if not trail[depth]:
                trail[depth - 1].pop(parts[depth - 1], None)

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def service_account(folder: Path, project: str, pem: Optional[str] = None) -> Path:
    """A key file like the one from the Firebase console, with a private key made for this test."""
    if pem is None:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        pem = rsa.generate_private_key(65537, 2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    path = folder / f"{project}-key.json"
    path.write_text(json.dumps({
        "type": "service_account", "project_id": project, "private_key_id": f"key-of-{project}", "private_key": pem,
        "client_email": f"admin@{project}.iam.gserviceaccount.com", "client_id": "1",
        "token_uri": "https://oauth2.googleapis.com/token"}), encoding="utf-8")
    return path
