# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What stands behind the canvas and Preview in Spore Studio, to see if an overlay reads well on it.

``GET/POST /api/spore-studio/backdrop/picture``  the user's own picture / choose another one
``GET      /api/spore-studio/backdrop/obs``      a picture of what OBS shows now (this computer only)

One picture for all templates, in ``data/spore_studio/backdrop/``. It never gets into an overlay, a
pack or a backup. Uploading answers the same computers as uploading media does.
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
from typing import Any, Dict, Optional, Tuple

from .kept_files import folder, remove_file

logger = logging.getLogger(__name__)

MAX_BYTES = 25 * 1024 * 1024
_FOLDER = "backdrop"
# By content, not by name. No SVG: opened by itself it could run scripts.
_KINDS = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"GIF87a", "gif", "image/gif"),
    (b"GIF89a", "gif", "image/gif"),
    (b"BM", "bmp", "image/bmp"),
)


class BackgroundError(ValueError):
    """The text is for the user."""


def _kind(data: bytes) -> Optional[Tuple[str, str]]:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    for start, ext, mime in _KINDS:
        if data.startswith(start):
            return ext, mime
    return None


def _files() -> Dict[str, str]:
    """``{path: mime}`` of every name the picture can have."""
    mimes = {ext: mime for _start, ext, mime in _KINDS}
    mimes["webp"] = "image/webp"
    return {folder(_FOLDER, f"picture.{ext}"): mime for ext, mime in mimes.items()}


def save_picture(data: bytes) -> None:
    """Keep this picture instead of the one before."""
    if len(data) > MAX_BYTES:
        raise BackgroundError("That picture is larger than 25 MB. Choose a smaller one.")
    kind = _kind(data)
    if kind is None:
        raise BackgroundError("That isn't a picture. Choose a PNG, JPEG, WebP, GIF or BMP file.")
    path = folder(_FOLDER, f"picture.{kind[0]}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        remove_file(tmp)
        raise
    for other in _files():
        if other != path:
            remove_file(other)


def read_picture() -> Optional[Tuple[bytes, str]]:
    for path, mime in _files().items():
        try:
            with open(path, "rb") as fh:
                return fh.read(), mime
        except OSError:
            continue
    return None


def obs_picture() -> Tuple[bytes, str]:
    """What OBS sends out now, as a picture."""
    from ..obs_service import obs_service

    if not obs_service.is_connected():
        raise BackgroundError("OBS isn't connected. Open OBS, then try again.")
    ok, answer = obs_service.program_screenshot_blocking()
    if not ok:
        logger.info("No picture of the OBS scene: %s", answer)
        raise BackgroundError("OBS didn't send a picture of its scene. Try again in a moment.")
    try:
        data = base64.b64decode(str(answer).partition("base64,")[2], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BackgroundError("OBS didn't send a picture of its scene. Try again in a moment.") from exc
    kind = _kind(data)
    if kind is None:
        raise BackgroundError("OBS didn't send a picture of its scene. Try again in a moment.")
    return data, kind[1]


def register(engine: Any) -> None:
    """Add the routes to the overlay server."""
    from flask import request

    from ..web_engine import _is_localhost_remote_addr

    app, off_hub = engine.app, engine._run_off_hub
    json_type = {"Content-Type": "application/json"}

    def refuse(what: str, exc: Exception) -> Any:
        if isinstance(exc, BackgroundError):
            return {"error": str(exc)}, 400, json_type
        logger.error("Spore Studio background (%s): %s", what, exc, exc_info=True)
        return {"error": str(exc)}, 500, json_type

    def show(picture: Tuple[bytes, str]) -> Any:
        return picture[0], 200, {"Content-Type": picture[1], "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

    @app.route("/api/spore-studio/backdrop/picture", methods=["GET", "POST"])
    def spore_studio_backdrop_picture() -> Any:
        try:
            if request.method == "GET":
                picture = off_hub(read_picture)
                return show(picture) if picture else ({"error": "There is no picture yet."}, 404, json_type)
            if (request.content_length or 0) > MAX_BYTES + 64 * 1024:
                raise BackgroundError("That picture is larger than 25 MB. Choose a smaller one.")
            uploaded = request.files.get("file")
            if uploaded is None:
                raise BackgroundError("Choose a picture.")
            stream = uploaded.stream
            off_hub(lambda: save_picture(stream.read(MAX_BYTES + 1)))
            return {"ok": True}, 200, json_type
        except Exception as exc:
            return refuse("picture", exc)

    @app.route("/api/spore-studio/backdrop/obs")
    def spore_studio_backdrop_obs() -> Any:
        # What is on someone's stream computer isn't for the rest of the network.
        if not _is_localhost_remote_addr(getattr(request, "remote_addr", None)):
            return {"error": "This works on the computer that runs Mycelian."}, 403, json_type
        try:
            return show(off_hub(obs_picture))
        except Exception as exc:
            return refuse("OBS", exc)
