# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""HTTP routes for what protects the user's work in Spore Studio.

======================================================  ==========================================
``GET/POST  /api/spore-studio/draft/<kind>/<name>``     the unsaved work to offer / keep it
``POST      .../draft/<kind>/<name>/drop``              saved, or the user doesn't want it
``GET       /api/spore-studio/versions/<name>[/<id>]``  earlier versions of a template / one of them
``GET       /api/spore-studio/bin``                     deleted templates and scenes
``POST      /api/spore-studio/bin/restore|delete``      put one back / delete for good (``all``)
``POST      /api/spore-studio/rename``                  rename a template
``POST      /api/spore-studio/uses``                    what uses a template, scene or media file
======================================================  ==========================================

They reach what the save, create and delete routes beside them reach, so like those they answer
other computers on the local network (two-PC setups). Everything runs off the hub.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from typing import Any, Callable, Dict, Tuple

from . import earlier_versions, template_bin, unsaved_work

logger = logging.getLogger(__name__)

Answer = Tuple[Any, int, Dict[str, str]]
_JSON = {"Content-Type": "application/json"}


def _say(body: Any, status: int = 200) -> Answer:
    return body, status, _JSON


def _answer(what: str, work: Callable[[], Any]) -> Answer:
    """``work``'s result as JSON; what the user can do something about is a 400."""
    from .containers import ContainerError
    from .save_pipeline import SporeStudioError

    try:
        return _say(work())
    except (SporeStudioError, ContainerError) as exc:
        cause = exc.__cause__
        return _say({"error": str(exc), "details": f"{type(cause).__name__}: {cause}" if cause else ""}, 400)
    except FileNotFoundError:
        return _say({"error": "It isn't there any more."}, 404)
    except Exception as exc:
        logger.error("Spore Studio %s error: %s", what, exc, exc_info=True)
        return _say({"error": str(exc)}, 500)


def _with_mocks(model: Dict[str, Any]) -> Dict[str, Any]:
    from . import preview_mocks

    if not model.get("legacy"):
        try:
            model["preview_mocks"] = preview_mocks.derive_preview_mocks(model)
        except Exception:
            logger.debug("No preview messages for a kept layout", exc_info=True)
    return model


def _offer(kind: str, name: str, revision: str) -> Dict[str, Any]:
    draft = unsaved_work.offer(kind, name, revision=revision)
    if draft and kind == unsaved_work.TEMPLATE:
        _with_mocks(draft["model"])
    return {"draft": draft, "now": time.time()}


def _keep(kind: str, name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    owner = str(payload.get("owner") or "")
    if payload.get("keep_other") is True and kind == unsaved_work.TEMPLATE:
        other = unsaved_work.read(kind, name)
        if other and other.get("owner") != owner:  # not restored, not thrown away either
            earlier_versions.keep_unsaved(name, other["model"], float(other["saved_at"]))
    return {"ok": True, "saved_at": unsaved_work.keep(
        kind, name, payload["model"], owner=owner, revision=str(payload.get("loaded_revision") or ""))}


def _version(name: str, version_id: str) -> Dict[str, Any]:
    found = earlier_versions.load(name, version_id)
    if found is None:
        raise FileNotFoundError(version_id)
    _with_mocks(found["model"])
    return found


def _delete_for_good(payload: Dict[str, Any]) -> Dict[str, Any]:
    wanted = [i["id"] for i in template_bin.listing()] if payload.get("all") is True else [str(payload.get("id") or "")]
    left = [i for i in wanted if not template_bin.delete_for_good(i)]
    if left:
        raise template_bin._error("Some files are in use, so they couldn't be deleted. Close what uses them, then try again.")
    return {"ok": True}


def _rename(payload: Dict[str, Any]) -> Dict[str, Any]:
    from ..template_config_parser import TemplateConfigParser
    from ..uiwindows.customsources import _rename_template_files
    from .save_pipeline import check_deletable

    old = check_deletable(str(payload.get("name") or ""))  # a template of Spore Studio, and not a built-in one
    return {"ok": True, "old": old, "name": _rename_template_files(old, str(payload.get("new_name") or ""), TemplateConfigParser())}


def _uses(engine: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    from . import template_users as users

    name, kind = str(payload.get("name") or ""), payload.get("kind")
    if kind == "media":
        return {"uses": users.of_media(name, str(payload.get("rel_path") or ""), payload.get("model"))}
    return {"uses": users.of_scene(name, engine) if kind == "scene" else users.of_template(name, engine)}


def register(engine: Any) -> None:
    """Add the routes to the overlay server."""
    from flask import request

    app, off_hub = engine.app, engine._run_off_hub

    def body() -> Dict[str, Any]:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def write(work: Callable[[], Any]) -> Any:
        """One at a time with saves and deletes, which touch the same files."""
        return off_hub(engine._spore_write, work)

    @app.route("/api/spore-studio/draft/<kind>/<name>", methods=["GET", "POST"])
    def spore_studio_draft(kind: str, name: str) -> Answer:
        if kind not in unsaved_work.KINDS:
            return _say({"error": "Unknown kind"}, 404)
        if request.method == "GET":
            revision = str(request.args.get("revision") or "")
            return _answer("draft", lambda: off_hub(_offer, kind, name, revision))
        if (request.content_length or 0) > unsaved_work.MAX_BYTES:
            return _say({"error": "The layout is too large to keep while you work. Save it yourself now and then."}, 413)
        payload = body()
        if not isinstance(payload.get("model"), dict):
            return _say({"error": "Request body must include a 'model' object."}, 400)
        return _answer("draft", lambda: off_hub(_keep, kind, name, payload))

    @app.route("/api/spore-studio/draft/<kind>/<name>/drop", methods=["POST"])
    def spore_studio_draft_drop(kind: str, name: str) -> Answer:
        if kind not in unsaved_work.KINDS:
            return _say({"error": "Unknown kind"}, 404)
        owner = str(body().get("owner") or "")
        return _answer("draft", lambda: {"ok": off_hub(functools.partial(unsaved_work.drop, kind, name, owner=owner))})

    @app.route("/api/spore-studio/versions/<name>")
    def spore_studio_versions(name: str) -> Answer:
        return _answer("versions", lambda: {"versions": off_hub(earlier_versions.listing, name), "now": time.time(),
                                            "keep_last": earlier_versions.KEEP_LAST, "keep_days": earlier_versions.KEEP_DAYS})

    @app.route("/api/spore-studio/versions/<name>/<version_id>")
    def spore_studio_version(name: str, version_id: str) -> Answer:
        return _answer("versions", lambda: off_hub(_version, name, version_id))

    @app.route("/api/spore-studio/bin")
    def spore_studio_bin() -> Answer:
        return _answer("bin", lambda: {"items": write(template_bin.listing), "keep_days": template_bin.KEEP_DAYS})

    @app.route("/api/spore-studio/bin/restore", methods=["POST"])
    def spore_studio_bin_restore() -> Answer:
        item = str(body().get("id") or "")
        return _answer("bin restore", lambda: {"ok": True, **write(lambda: template_bin.restore(item))})

    @app.route("/api/spore-studio/bin/delete", methods=["POST"])
    def spore_studio_bin_delete() -> Answer:
        payload = body()
        return _answer("bin delete", lambda: write(lambda: _delete_for_good(payload)))

    @app.route("/api/spore-studio/rename", methods=["POST"])
    def spore_studio_rename() -> Answer:
        payload = body()
        return _answer("rename", lambda: write(lambda: _rename(payload)))

    @app.route("/api/spore-studio/uses", methods=["POST"])
    def spore_studio_uses() -> Answer:
        payload = body()
        return _answer("uses", lambda: off_hub(_uses, engine, payload))

    threading.Thread(target=_clean_up, name="spore-kept-files", daemon=True).start()


def _clean_up() -> None:
    """What is too old goes, also for users who never open the bin. Large videos take a while."""
    try:
        unsaved_work.clean_up()
        template_bin.clean_up()
    except Exception:
        logger.warning("Could not clean up Spore Studio's kept files", exc_info=True)
