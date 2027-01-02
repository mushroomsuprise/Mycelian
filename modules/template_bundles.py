# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Template share bundles: one ``.mycelian`` file with a Spore Studio template, its Source
Settings values and its assets, to share or move to another computer.

Bundle layout (a zip)::

    manifest.json            {"format": "mycelian-template-bundle", "format_version": 1, ...}
    template/model.json      the Spore Studio model (the editor's sidecar)
    template/config.json     the template's Source Settings (values are carried over)
    assets/<files>           everything in assets/<template>/ (media and fonts only), and the media it
                             uses from other folders
    fonts/<files>            fonts it uses that don't come with Mycelian (:mod:`modules.template_extras`)

The HTML is not shipped: installing compiles it again from the model, so a bundle can't
smuggle in a hand-made page. (A model's own Advanced JS still runs in the overlay, as with
any template; the preview says when there is some.)

Import guards: size limits (whole bundle, each file, number of files), a compression-ratio
check against zip bombs, no absolute paths, ``..``, drive letters or links, a list of
allowed asset types, and name clashes resolved by picking a free name.
"""

from __future__ import annotations

import json
import logging
import os
import re
import stat
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

FORMAT = "mycelian-template-bundle"
FORMAT_VERSION = 1
EXTENSION = ".mycelian"
MAX_BUNDLE_BYTES = 300 * 1024 * 1024   # the zip file itself
MAX_TOTAL_BYTES = 500 * 1024 * 1024    # everything once unpacked
MAX_FILE_BYTES = 200 * 1024 * 1024
MAX_FILES = 2000
MAX_RATIO = 200                         # unpacked / packed, per file (larger files only)
MAX_JSON_BYTES = 20 * 1024 * 1024
ASSET_TYPES = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".apng", ".avif", ".bmp", ".ico", ".svg",
    ".mp3", ".wav", ".ogg", ".oga", ".m4a", ".aac", ".flac", ".opus",
    ".mp4", ".webm", ".mov", ".m4v",
    ".ttf", ".otf", ".woff", ".woff2",
    ".json", ".txt", ".css",
})


class BundleError(Exception):
    """A bundle that can't be made or installed; the message is for the user."""


@dataclass
class BundlePreview:
    template_name: str
    install_name: str
    app_version: str
    created: float
    elements: int
    asset_count: int
    asset_bytes: int
    has_advanced_js: bool
    skipped: List[str] = field(default_factory=list)


def _paths():
    from .path_utils import get_assets_path, get_template_path

    return get_template_path, get_assets_path


def _config_path(template_name: str) -> str:
    """Where the template's Source Settings JSON lives (the user data folder in installed builds)."""
    from .template_config_parser import TemplateConfigParser

    return TemplateConfigParser().get_config_path(template_name)


def _app_version() -> str:
    try:
        from .dataobjects import state_manager

        return str(getattr(state_manager.get_app_settings(), "version", "") or "")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def template_config(name: str) -> Dict[str, Any]:
    """The template's Source Settings, {} when it has none."""
    config_path = _config_path(name)
    if not os.path.isfile(config_path):
        return {}
    with open(config_path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def template_assets(name: str) -> List[Tuple[str, str]]:
    """``(path inside the template's assets folder, full path)`` of every file a bundle may carry."""
    _get_template_path, get_assets_path = _paths()
    assets_root = os.path.join(get_assets_path(), name)
    files: List[Tuple[str, str]] = []
    for folder, _dirs, names in os.walk(assets_root, followlinks=False):
        for file_name in sorted(names):
            full = os.path.join(folder, file_name)
            rel = os.path.relpath(full, assets_root).replace(os.sep, "/")
            if not os.path.islink(full) and PurePosixPath(rel).suffix.lower() in ASSET_TYPES:
                files.append((rel, full))
    return files


def export_bundle(template_name: str, out_path: str) -> str:
    """Write ``out_path`` (``.mycelian``) for a Spore Studio template. Returns the path written."""
    from . import template_extras
    from .spore_studio import template_parser_back
    from .spore_studio.save_pipeline import _validate_name

    name = _validate_name(template_name)
    model = template_parser_back.load_sidecar(name)
    if not model:
        raise BundleError(f"“{name}” isn't a Spore Studio template, so it can't be shared as a bundle.")
    model, config, files = template_extras.bring_media(name, model, template_config(name), template_assets(name))
    fonts = template_extras.own_fonts([model, config])
    manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "template_name": name, "app_version": _app_version(),
                "created": time.time(), "assets": [rel for rel, _ in files], "fonts": sorted(fonts)}
    if not out_path.lower().endswith(EXTENSION):
        out_path += EXTENSION
    tmp = out_path + ".tmp"
    try:
        # strict_timestamps: a zip can't hold dates before 1980, and some files have one.
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, strict_timestamps=False) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
            zf.writestr("template/model.json", json.dumps(model, indent=2, ensure_ascii=False))
            zf.writestr("template/config.json", json.dumps(config, indent=2, ensure_ascii=False))
            for rel, full in files:
                zf.write(full, f"assets/{rel}")
            for font, full in fonts.items():
                zf.write(full, f"{template_extras.FOLDER}{font}")
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    logger.info("Exported template bundle %s (%d assets)", out_path, len(files))
    return out_path


# ---------------------------------------------------------------------------
# Reading safely
# ---------------------------------------------------------------------------

_DRIVE = re.compile(r"^[A-Za-z]:")


def safe_member_path(name: str) -> Optional[str]:
    """The member's relative POSIX path, or None when it could escape the target folder."""
    raw = str(name or "").replace("\\", "/")
    if not raw or raw.startswith("/") or _DRIVE.match(raw) or "\x00" in raw:
        return None
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def _is_link(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def _open(path: str) -> zipfile.ZipFile:
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise BundleError(f"Couldn't read the file: {exc}") from exc
    if size > MAX_BUNDLE_BYTES:
        raise BundleError(f"The bundle is larger than {MAX_BUNDLE_BYTES // (1024 * 1024)} MB.")
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise BundleError("That isn't a Mycelian template bundle (the file isn't a valid .mycelian).") from exc


def _check_members(zf: zipfile.ZipFile) -> Dict[str, zipfile.ZipInfo]:
    infos = zf.infolist()
    if len(infos) > MAX_FILES:
        raise BundleError(f"The bundle has more than {MAX_FILES} files.")
    total = 0
    members: Dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        if info.is_dir():
            continue
        rel = safe_member_path(info.filename)
        if rel is None or _is_link(info):
            raise BundleError(f"The bundle contains an unsafe path ({info.filename!r}), so it wasn't opened.")
        if info.flag_bits & 0x1:
            raise BundleError("The bundle is encrypted, which Mycelian doesn't support.")
        if info.file_size > MAX_FILE_BYTES:
            raise BundleError(f"{rel} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
        if info.file_size > 1024 * 1024 and info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            raise BundleError(f"{rel} unpacks to far more than its size, so the bundle wasn't opened.")
        total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise BundleError(f"The bundle unpacks to more than {MAX_TOTAL_BYTES // (1024 * 1024)} MB.")
        if rel in members:
            raise BundleError(f"The bundle lists {rel} twice.")
        members[rel] = info
    return members


def _read_json(zf: zipfile.ZipFile, members: Dict[str, zipfile.ZipInfo], rel: str) -> Any:
    info = members.get(rel)
    if info is None:
        raise BundleError(f"The bundle is missing {rel}.")
    if info.file_size > MAX_JSON_BYTES:
        raise BundleError(f"{rel} is too large.")
    with zf.open(info) as fh:
        data = fh.read(MAX_JSON_BYTES + 1)
    if len(data) > MAX_JSON_BYTES:
        raise BundleError(f"{rel} is too large.")
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BundleError(f"{rel} in the bundle isn't valid.") from exc


def _load(zf: zipfile.ZipFile) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, zipfile.ZipInfo]]:
    members = _check_members(zf)
    manifest = _read_json(zf, members, "manifest.json")
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BundleError("That isn't a Mycelian template bundle.")
    if int(manifest.get("format_version") or 0) > FORMAT_VERSION:
        raise BundleError("This bundle was made by a newer Mycelian. Update Mycelian to install it.")
    model = _read_json(zf, members, "template/model.json")
    config = _read_json(zf, members, "template/config.json") if "template/config.json" in members else {}
    if not isinstance(model, dict) or not isinstance(model.get("elements"), list):
        raise BundleError("The template in the bundle isn't valid.")
    return manifest, model, config if isinstance(config, dict) else {}, members


# Names Windows can't write (one of them would stop the whole import there).
_BAD_NAME = re.compile(r'[<>:"|?*\x00-\x1f]|[. ](?:/|$)|(?:^|/)(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|/|$)', re.I)


def usable_asset(inner: str) -> bool:
    """A media or font file with a name every system can write."""
    return PurePosixPath(inner).suffix.lower() in ASSET_TYPES and not _BAD_NAME.search(inner)


def _asset_members(members: Dict[str, zipfile.ZipInfo]) -> Tuple[Dict[str, zipfile.ZipInfo], List[str]]:
    keep: Dict[str, zipfile.ZipInfo] = {}
    skipped: List[str] = []
    for rel, info in members.items():
        if not rel.startswith("assets/"):
            continue
        inner = rel[len("assets/"):]
        if usable_asset(inner):
            keep[inner] = info
        else:
            skipped.append(inner)
    return keep, skipped


_TEMPLATE_CODE = re.compile(r"\{(?=[{%#])")


def defuse(value: Any) -> Any:
    """A downloaded model with ``{{``, ``{%`` and ``{#`` pulled apart in every text and key.

    Overlay pages are Jinja templates, so those would be read as template code. The compiler escapes
    them too; this keeps a file from someone else harmless even where it would miss one. Advanced JS
    is left alone: the compiler keeps it out of Jinja as a whole.
    """
    if isinstance(value, dict):
        return {_TEMPLATE_CODE.sub("{ ", str(k)): v if k == "advanced_js" else defuse(v) for k, v in value.items()}
    if isinstance(value, list):
        return [defuse(v) for v in value]
    return _TEMPLATE_CODE.sub("{ ", value) if isinstance(value, str) else value


def free_name(wanted: str, also_taken: Iterable[str] = ()) -> str:
    """``wanted`` or ``wanted 2``, ``wanted 3``… with no template HTML and no non-empty assets folder."""
    from .spore_studio.containers import APP_PAGES, container_route_exists
    from .spore_studio.save_pipeline import MAX_NAME_LENGTH, WINDOWS_DEVICE_NAMES, check_name

    # Room for " 999". A file from before these limits still installs, under a shorter name.
    base = check_name(wanted)
    base = base if len(base) <= MAX_NAME_LENGTH else base[:MAX_NAME_LENGTH - 4].strip()
    get_template_path, get_assets_path = _paths()
    promised = {str(n).lower() for n in also_taken}

    def taken(candidate: str) -> bool:
        if candidate.lower() in promised or candidate.lower() in APP_PAGES or container_route_exists(candidate):
            return True
        if candidate.lower() in WINDOWS_DEVICE_NAMES:
            return True
        folder = os.path.join(get_assets_path(), candidate)
        return os.path.exists(get_template_path(f"{candidate}.html")) or (os.path.isdir(folder) and bool(os.listdir(folder)))

    if not taken(base):
        return base
    for n in range(2, 1000):
        candidate = f"{base} {n}"
        if not taken(candidate):
            return candidate
    raise BundleError("Couldn't find a free name for the template.")


def preview_bundle(path: str) -> BundlePreview:
    from .spore_studio.save_pipeline import SporeStudioError

    with _open(path) as zf:
        manifest, model, _config, members = _load(zf)
    assets, skipped = _asset_members(members)
    name = str(manifest.get("template_name") or model.get("template_name") or "imported")
    try:
        install_name = free_name(name)
    except SporeStudioError as exc:
        raise BundleError(f"The template name in the bundle isn't valid: {exc}") from exc
    return BundlePreview(
        template_name=name, install_name=install_name, app_version=str(manifest.get("app_version") or ""),
        created=float(manifest.get("created") or 0), elements=len(model.get("elements") or []),
        asset_count=len(assets), asset_bytes=sum(i.file_size for i in assets.values()),
        has_advanced_js=bool(str(model.get("advanced_js") or "").strip()), skipped=skipped)


# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------


def _carry_values(new_config_path: str, old_config: Dict[str, Any], rewrite) -> None:
    """Copy Source Settings values from the bundle onto the freshly generated config (same ids only)."""
    values = {e.get("id"): e.get("value") for e in old_config.get("elements") or []
              if isinstance(e, dict) and e.get("id") and "value" in e}
    if not values or not os.path.isfile(new_config_path):
        return
    with open(new_config_path, "r", encoding="utf-8") as fh:
        config = json.load(fh)
    changed = False
    for element in config.get("elements") or []:
        if isinstance(element, dict) and element.get("id") in values and element.get("id") != "TemplateTitle":
            element["value"] = rewrite(values[element["id"]])
            changed = True
    if changed:
        tmp = new_config_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(config, fh, indent=4, ensure_ascii=False)
        os.replace(tmp, new_config_path)


def write_assets(zf: zipfile.ZipFile, assets: Dict[str, zipfile.ZipInfo], target: str) -> List[str]:
    """Unpack ``assets`` into the template's assets folder. Returns the files written; cleans up on error."""
    _get_template_path, get_assets_path = _paths()
    assets_root = os.path.realpath(os.path.join(get_assets_path(), target))
    os.makedirs(assets_root, exist_ok=True)
    written: List[str] = []
    try:
        for inner, info in assets.items():
            dest = os.path.realpath(os.path.join(assets_root, *inner.split("/")))
            if not dest.startswith(assets_root + os.sep):
                raise BundleError(f"The bundle contains an unsafe path ({inner!r}).")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            written.append(dest)
            with zf.open(info) as src, open(dest, "wb") as out:
                remaining = MAX_FILE_BYTES + 1
                while True:
                    chunk = src.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    if remaining <= 0:
                        raise BundleError(f"{inner} is larger than it claims.")
                    out.write(chunk)
    except Exception:
        remove_assets(target, written)
        raise
    return written


def remove_assets(target: str, written: List[str]) -> None:
    """Take back files from :func:`write_assets` and the folders that are empty without them."""
    _get_template_path, get_assets_path = _paths()
    for dest in written:
        try:
            os.remove(dest)
        except OSError:
            pass
    for folder, _dirs, _files in sorted(os.walk(os.path.join(get_assets_path(), target)), reverse=True):
        try:
            os.rmdir(folder)  # only removes folders left empty
        except OSError:
            pass


def _own_counters(model: Dict[str, Any], target: str) -> None:
    """A saved counter from someone else only ever writes to a template's own counters, not to other data."""
    for element in model.get("elements") or []:
        counter = element.get("counter") if isinstance(element, dict) else None
        if isinstance(counter, dict) and counter.get("database_path"):
            if not re.fullmatch(r"[^/]+/counters", str(counter["database_path"]).strip()):
                counter["database_path"] = f"{target}/counters"


def _remove_written(target: str) -> None:
    """What a failed save left behind. The name was free, so all of it is ours."""
    from .spore_studio.template_parser_back import remove_sidecar

    get_template_path, _get_assets_path = _paths()
    remove_sidecar(target)
    for path in (get_template_path(f"{target}.html"), _config_path(target)):
        try:
            os.remove(path)
        except OSError:
            pass


def install_template(zf: zipfile.ZipFile, target: str, model: Dict[str, Any], config: Dict[str, Any],
                     assets: Dict[str, zipfile.ZipInfo], rename: Callable[[Any], Any]) -> None:
    """Install one template from a bundle as ``target``, a free name. ``rename`` points texts at the new name."""
    from .spore_studio.save_pipeline import SporeStudioError, save_template

    written = write_assets(zf, assets, target)
    try:
        model = rename(defuse(model))
        model["template_name"] = target
        model.pop("legacy", None)
        _own_counters(model, target)
        try:
            save_template(model)
        except (SporeStudioError, OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
            if not isinstance(exc, SporeStudioError):
                logger.warning("The model of %r couldn't be compiled", target, exc_info=True)
            raise BundleError(f"The template couldn't be built: {exc}") from exc
    except Exception:
        _remove_written(target)
        remove_assets(target, written)
        raise
    try:
        _carry_values(_config_path(target), config, rename)
    except Exception:
        logger.warning("Couldn't carry the bundle's Source Settings values over", exc_info=True)


def install_bundle(path: str, name: Optional[str] = None) -> str:
    """Install the bundle as a new template (never overwrites). Returns the installed name."""
    from . import template_extras
    from .overlay_names import own_events, rewrite
    from .spore_studio.save_pipeline import SporeStudioError

    with _open(path) as zf:
        manifest, model, config, members = _load(zf)
        assets, _skipped = _asset_members(members)
        original = str(manifest.get("template_name") or model.get("template_name") or "imported")
        try:
            target = free_name(name or original)
        except SporeStudioError as exc:
            raise BundleError(str(exc)) from exc
        events = own_events(model, original, target)
        fonts, _left_out = template_extras.font_members(zf, members, [model, config])
        renamed, written = template_extras.install_fonts(zf, fonts)
        try:
            install_template(zf, target, template_extras.point_fonts(model, renamed), template_extras.point_fonts(config, renamed),
                             assets, lambda value: rewrite(value, {original: target}, events))
        except Exception:
            template_extras.remove_fonts(written)
            raise
    logger.info("Installed template bundle as %r (%d assets)", target, len(assets))
    return target
