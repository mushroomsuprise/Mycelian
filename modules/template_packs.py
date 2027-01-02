# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Template packs: several templates, scenes and looks in one ``.mycelian`` file.

Version 2 of the file from :mod:`modules.template_bundles` (a zip)::

    manifest.json              format, format_version 2, title, author, description, category
    preview.png|jpg|webp       optional picture
    templates/<n>/model.json   the same three parts as a single-template bundle, once per template
    templates/<n>/config.json
    templates/<n>/assets/...
    scenes/<n>.json            Spore Studio scenes that use those templates
    looks.json                 {"chat": {setting: value}}, see :mod:`modules.overlay_looks`
    fonts/<file>               fonts they use that don't come with Mycelian, see :mod:`modules.template_extras`

Single-template files (version 1) open as a pack of one. Installing never overwrites: a template or
scene whose name is taken gets a free one, and everything in the pack that points at it follows.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from . import overlay_looks, template_extras
from . import template_bundles as tb
from .template_bundles import EXTENSION, FORMAT, BundleError

logger = logging.getLogger(__name__)

PACK_VERSION = 2
MAX_PREVIEW_BYTES = 1024 * 1024
MAX_PARTS = 30
CATEGORIES = ("Theme", "Alerts", "Goals", "Screens", "Speedrun", "Subathon", "Games", "Other")
LIMITS = {"title": 60, "author": 40, "description": 400}
_PICTURES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"), (b"RIFF", "webp"))
# "<{": a counter fills in its {value}, {min} and {max}, which can finish a tag.
_HTML = re.compile(r"<\s*(?:[a-zA-Z!/?{]|$)|\bon[a-z]{3,}\s*=|javascript:|data:[^,]*(?:html|xml)", re.I)
_ADDRESS = re.compile(r"(?:(?:https?|wss?):/*|(?<![\w:/])//)([^/?#\s\"'()<>]+)", re.I)


@dataclass
class PackTemplate:
    name: str
    model: Dict[str, Any]
    config: Dict[str, Any]
    assets: Dict[str, zipfile.ZipInfo] = field(default_factory=dict)


@dataclass
class Pack:
    """What a pack file holds. ``notes``: what a careful person wants to know before installing."""

    path: str
    title: str
    author: str = ""
    description: str = ""
    category: str = "Other"
    app_version: str = ""
    created: float = 0.0
    templates: List[PackTemplate] = field(default_factory=list)
    scenes: List[Dict[str, Any]] = field(default_factory=list)
    looks: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    preview: str = ""  # a data: URL
    skipped: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    fonts: Dict[str, zipfile.ZipInfo] = field(default_factory=dict)  # added to Mycelian's fonts folder

    @property
    def custom_code(self) -> bool:
        return bool(self.notes)

    @property
    def asset_bytes(self) -> int:
        return sum(i.file_size for files in (self.fonts, *(t.assets for t in self.templates)) for i in files.values())


@dataclass
class Installed:
    title: str
    templates: Dict[str, str] = field(default_factory=dict)  # name in the pack: name here
    scenes: Dict[str, str] = field(default_factory=dict)  # web address in the pack: web address here
    looks: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _text(value: Any, key: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:LIMITS[key]]


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, str):
        yield value


def hosts_in(text: str) -> Set[str]:
    """Internet addresses a browser would open from this text. It forgives a lot: tabs and line breaks inside,
    backslashes, missing slashes, names in front of an @, and escapes in CSS."""
    text = re.sub(r"[\t\r\n]", "", text)
    as_css = re.sub(r"\\([0-9a-fA-F]{1,6})\s?", lambda m: chr(int(m.group(1), 16)) if int(m.group(1), 16) < 0x110000 else "", text)
    out = set()
    for found in _ADDRESS.findall(as_css.replace("\\", "/")) + (_ADDRESS.findall(text.replace("\\", "/")) if as_css != text else []):
        host = urllib.parse.unquote(found).rsplit("@", 1)[-1].lower()
        host = host if host.startswith("[") else host.split(":")[0]
        out.add(host if re.fullmatch(r"(?:[\w-]+\.)+[^\W\d][\w-]+|\d+(?:\.\d+){3}", host) else "an unusual address")
    return out


def _dicts(value: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(value, dict):
        yield value
    for v in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from _dicts(v)


def code_notes(name: str, model: Dict[str, Any], config: Dict[str, Any]) -> List[str]:
    """Why a template can do more than show blocks: scripts, HTML, and pages or files from the internet."""
    out = []
    if str(model.get("advanced_js") or "").strip():
        out.append(f"“{name}” runs its own JavaScript.")
    values = {e.get("id"): e.get("value") for e in config.get("elements") or [] if isinstance(e, dict)}
    texts = list(_strings([{k: v for k, v in model.items() if k != "advanced_js"}, values]))
    if any(_HTML.search(t) for t in texts):
        out.append(f"“{name}” has HTML code in its texts.")
    if any(d.get("type") == "embed" for d in model.get("elements") or [] if isinstance(d, dict)):
        out.append(f"“{name}” shows another web page in a block.")
    if any(str(d.get("method") or "").strip().upper() in ("POST", "PUT", "PATCH", "DELETE") for d in _dicts(model)):
        out.append(f"“{name}” sends commands to Twitch from your account.")
    hosts = sorted(set().union(*map(hosts_in, texts)))
    if hosts:
        out.append(f"“{name}” loads from the internet: {', '.join(hosts[:5])}{' and more' if len(hosts) > 5 else ''}.")
    return out


def picture_url(data: bytes) -> str:
    """A ``data:`` URL of a PNG, JPEG or WebP picture; "" for anything else."""
    for magic, kind in _PICTURES:
        if data.startswith(magic) and (kind != "webp" or data[8:12] == b"WEBP"):
            return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"
    return ""


def _preview(zf: zipfile.ZipFile, members: Dict[str, zipfile.ZipInfo]) -> str:
    for rel in ("preview.webp", "preview.png", "preview.jpg", "preview.jpeg"):
        info = members.get(rel)
        if info is not None and info.file_size <= MAX_PREVIEW_BYTES:
            with zf.open(info) as fh:
                return picture_url(fh.read(MAX_PREVIEW_BYTES))
    return ""


def _name(value: Any) -> str:
    from .spore_studio.save_pipeline import SporeStudioError, check_name

    try:
        return check_name(value)
    except SporeStudioError as exc:
        raise BundleError(f"A template name in the pack isn't valid: {exc}") from exc


def _read_v2(zf: zipfile.ZipFile, members: Dict[str, zipfile.ZipInfo], pack: Pack) -> None:
    from .spore_studio.containers import ContainerError, normalize_container

    numbers = sorted({rel.split("/")[1] for rel in members if re.match(r"templates/\d{1,3}/", rel)}, key=int)
    scene_files = sorted(rel for rel in members if re.fullmatch(r"scenes/\d{1,3}\.json", rel))
    if len(numbers) > MAX_PARTS or len(scene_files) > MAX_PARTS:
        raise BundleError(f"The pack has more than {MAX_PARTS} templates or scenes.")
    for n in numbers:
        base = f"templates/{n}/"
        model = tb._read_json(zf, members, base + "model.json")
        config = tb._read_json(zf, members, base + "config.json") if base + "config.json" in members else {}
        if not isinstance(model, dict) or not isinstance(model.get("elements"), list):
            raise BundleError("A template in the pack isn't valid.")
        assets, skipped = tb._asset_members({rel[len(base):]: info for rel, info in members.items() if rel.startswith(base)})
        pack.templates.append(PackTemplate(_name(model.get("template_name")), model, config if isinstance(config, dict) else {}, assets))
        pack.skipped += skipped
    if len({t.name.lower() for t in pack.templates}) != len(pack.templates):
        raise BundleError("Two templates in the pack have the same name.")
    for rel in scene_files:
        try:
            pack.scenes.append(normalize_container(tb._read_json(zf, members, rel)))
        except ContainerError as exc:
            raise BundleError(f"A scene in the pack isn't valid: {exc}") from exc
    looks = tb._read_json(zf, members, "looks.json") if "looks.json" in members else {}
    if isinstance(looks, dict):
        pack.looks = {str(k): v for k, v in list(looks.items())[:MAX_PARTS] if isinstance(v, dict)}


def read_pack(path: str) -> Pack:
    """Everything in a ``.mycelian`` file, checked. Raises :class:`BundleError` with a message for the user."""
    with tb._open(path) as zf:
        members = tb._check_members(zf)
        manifest = tb._read_json(zf, members, "manifest.json")
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
            raise BundleError("That isn't a Mycelian template pack.")
        try:
            version, created = int(manifest.get("format_version") or 0), float(manifest.get("created") or 0)
        except (TypeError, ValueError) as exc:
            raise BundleError("That isn't a Mycelian template pack.") from exc
        if version > PACK_VERSION:
            raise BundleError("This pack was made by a newer Mycelian. Update Mycelian to install it.")
        pack = Pack(path=str(path), title="", app_version=str(manifest.get("app_version") or "")[:20], created=created)
        if version < 2:
            _manifest, model, config, _m = tb._load(zf)
            name = _name(manifest.get("template_name") or model.get("template_name") or "imported")
            assets, pack.skipped = tb._asset_members(members)
            pack.templates, pack.title = [PackTemplate(name, model, config, assets)], name
        else:
            _read_v2(zf, members, pack)
            pack.title = _text(manifest.get("title"), "title") or Path(path).stem
            pack.author, pack.description = _text(manifest.get("author"), "author"), _text(manifest.get("description"), "description")
            pack.category = manifest.get("category") if manifest.get("category") in CATEGORIES else "Other"
            pack.preview = _preview(zf, members)
        if not (pack.templates or pack.scenes or pack.looks):
            raise BundleError("There is nothing in this pack.")
        pack.fonts, no_fonts = template_extras.font_members(zf, members, [[t.model, t.config] for t in pack.templates] + [pack.looks])
        pack.skipped += no_fonts
    for t in pack.templates:
        pack.notes += code_notes(t.name, t.model, t.config)
    return pack


# ---------------------------------------------------------------------------
# Installing
# ---------------------------------------------------------------------------


def _renamer(names: Dict[str, str], templates: Iterable[PackTemplate] = ()) -> Callable[[Any], Any]:
    """Points asset addresses, saved counters, rules and Stream Deck keys at the names the templates got here."""
    from .overlay_names import own_events, rewrite

    events: Dict[str, str] = {}
    for t in templates:
        if names[t.name] != t.name:
            events.update(own_events(t.model, t.name, names[t.name]))
    return lambda value: rewrite(value, names, events)


def planned_names(pack: Pack) -> Dict[str, str]:
    """The name every template of the pack would get here."""
    out: Dict[str, str] = {}
    own = {t.name for t in pack.templates}
    for t in pack.templates:
        out[t.name] = tb.free_name(t.name, [*out.values(), *(own - {t.name})])
    return out


def _free_route(route: str, taken: Iterable[str]) -> str:
    from .spore_studio.containers import container_route_exists, template_html_exists

    taken = {t.lower() for t in taken}
    for n in range(1, 1000):
        candidate = route if n == 1 else f"{route}_{n}"
        if candidate.lower() not in taken and not container_route_exists(candidate) and not template_html_exists(candidate):
            return candidate
    raise BundleError("Couldn't find a free web address for the scene.")


def install_pack(path: str, *, looks: bool = True) -> Installed:
    """Install a pack. ``looks``: also restyle the overlays it has a look for. All or nothing."""
    from .spore_studio import containers, save_pipeline

    pack = read_pack(path)
    names = planned_names(pack)
    rename = _renamer(names, pack.templates)
    done = Installed(title=pack.title)
    new_fonts: List[str] = []
    try:
        with tb._open(path) as zf:
            font_names, new_fonts = template_extras.install_fonts(zf, pack.fonts)
            pack.looks = template_extras.point_fonts(pack.looks, font_names)
            for t in pack.templates:
                tb.install_template(zf, names[t.name], template_extras.point_fonts(t.model, font_names),
                                    template_extras.point_fonts(t.config, font_names), t.assets, rename)
                done.templates[t.name] = names[t.name]
        for scene in pack.scenes:
            route = _free_route(scene["route"], [*done.scenes.values(), *names.values()])
            model = {**scene, "route": route, "slots": [{**s, "template": names.get(s["template"], s["template"])} for s in scene["slots"]]}
            if route != scene["route"]:
                model["name"] = f"{scene['name'][:70]} {route.rsplit('_', 1)[-1]}"
            containers.save_container(model)
            done.scenes[scene["route"]] = route
        if looks and pack.looks:
            done.looks = overlay_looks.apply(pack.looks, pack.title)
    except Exception as exc:
        for route in done.scenes.values():
            _quietly(containers.delete_container, route)
        for name in done.templates.values():
            _quietly(save_pipeline.delete_template, name)
        template_extras.remove_fonts(new_fonts)
        if isinstance(exc, (containers.ContainerError, save_pipeline.SporeStudioError, OSError)):
            raise BundleError(f"The pack couldn't be installed: {exc}") from exc
        raise
    if done.scenes:
        _quietly(save_pipeline._refresh_web_engine_routes)
    logger.info("Installed the pack %r: %d templates, %d scenes, looks for %s", pack.title, len(done.templates), len(done.scenes),
                ", ".join(done.looks) or "nothing")
    return done


def _quietly(call: Callable[..., Any], *args: Any) -> None:
    try:
        call(*args)
    except Exception:
        logger.warning("Cleaning up after a pack failed", exc_info=True)


# ---------------------------------------------------------------------------
# Making one
# ---------------------------------------------------------------------------


def shareable() -> Dict[str, List[Any]]:
    """What can go in a pack: template names, ``(web address, name)`` of scenes, overlays with a look."""
    from .spore_studio.containers import list_containers
    from .spore_studio.save_pipeline import list_spore_templates

    return {"templates": list_spore_templates()[0], "scenes": [(c["route"], c["name"]) for c in list_containers()],
            "looks": overlay_looks.available()}


def _scene_parts(routes: Iterable[str], templates: List[str]) -> List[Dict[str, Any]]:
    """The scenes; adds the templates they show to ``templates``."""
    from .spore_studio import template_parser_back
    from .spore_studio.containers import load_container

    scenes = []
    for route in routes:
        scene = load_container(route)
        if scene is None:
            raise BundleError(f"The scene “{route}” doesn't exist anymore.")
        for slot in scene["slots"]:
            name = slot["template"]
            if name in templates or name in ("chat", "alerts"):
                continue  # everybody has chat and alerts
            if not template_parser_back.load_sidecar(name):
                raise BundleError(f"The scene “{scene['name']}” shows “{name}”, which isn't made in Spore Studio, so it can't be shared.")
            templates.append(name)
        scenes.append(scene)
    return scenes


def export_pack(out_path: str, *, title: str, author: str = "", description: str = "", category: str = "Other",
                templates: Iterable[str] = (), scenes: Iterable[str] = (), looks: Iterable[str] = (),
                preview: Optional[bytes] = None) -> str:
    """Write a pack. Scenes bring the templates they show. Returns the path written."""
    from .spore_studio import template_parser_back
    from .spore_studio.save_pipeline import _validate_name

    chosen = [_validate_name(t) for t in templates]
    scene_models = _scene_parts(scenes, chosen)
    parts: List[Tuple[Dict[str, Any], Dict[str, Any], List[Tuple[str, str]]]] = []
    for name in chosen:
        model = template_parser_back.load_sidecar(name)
        if not model:
            raise BundleError(f"“{name}” isn't a Spore Studio template, so it can't be shared.")
        parts.append(template_extras.bring_media(
            name, {**model, "template_name": name}, tb.template_config(name),
            [f for f in tb.template_assets(name) if tb.usable_asset(f[0])], also_shared=chosen))
    look_values = {name: values for name, values in ((n, overlay_looks.current(n)) for n in looks) if values}
    return write_pack(out_path, parts=parts, scenes=scene_models, looks=look_values, preview=preview, title=title, author=author,
                      description=description, category=category, app_version=tb._app_version(), created=time.time())


def write_pack(out_path: str, *, parts: List[Tuple[Dict[str, Any], Dict[str, Any], List[Tuple[str, str]]]], scenes: List[Dict[str, Any]],
               looks: Dict[str, Dict[str, Any]], preview: Optional[bytes], title: str, author: str, description: str, category: str,
               app_version: str, created: float) -> str:
    if not _text(title, "title"):
        raise BundleError("Give the pack a name.")
    if not (parts or scenes or looks):
        raise BundleError("Choose something to put in the pack.")
    if len(parts) > MAX_PARTS or len(scenes) > MAX_PARTS:
        raise BundleError(f"A pack can hold up to {MAX_PARTS} templates and {MAX_PARTS} scenes.")
    kind = picture_url(preview).split(";")[0].rpartition("/")[2] if preview else ""
    if preview and (not kind or len(preview) > MAX_PREVIEW_BYTES):
        raise BundleError("The picture has to be a PNG, JPEG or WebP file of up to 1 MB.")
    manifest = {"format": FORMAT, "format_version": PACK_VERSION, "title": _text(title, "title"), "author": _text(author, "author"),
                "description": _text(description, "description"), "category": category if category in CATEGORIES else "Other",
                "app_version": app_version, "created": created, "templates": [m["template_name"] for m, _c, _a in parts],
                "scenes": [s["route"] for s in scenes], "looks": sorted(looks)}
    fonts = template_extras.own_fonts([[m, c] for m, c, _a in parts] + [looks])
    if fonts:
        manifest["fonts"] = sorted(fonts)
    if not out_path.lower().endswith((EXTENSION, ".zip")):
        out_path += EXTENSION
    tmp = out_path + ".tmp"
    stamp = time.localtime(max(created, 315619200))[:6]  # a zip can't hold dates before 1980

    def put(rel: str, data: Any) -> None:
        info = zipfile.ZipInfo(rel, stamp)
        info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
        zf.writestr(info, data if isinstance(data, bytes) else json.dumps(data, indent=1, ensure_ascii=False))

    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, strict_timestamps=False) as zf:
            put("manifest.json", manifest)
            if preview:
                put(f"preview.{'jpg' if kind == 'jpeg' else kind}", preview)
            for i, (model, config, files) in enumerate(parts):
                put(f"templates/{i}/model.json", model)
                put(f"templates/{i}/config.json", config)
                for rel, full in files:
                    zf.write(full, f"templates/{i}/assets/{rel}")
            for i, scene in enumerate(scenes):
                put(f"scenes/{i}.json", scene)
            if looks:
                put("looks.json", looks)
            for font, full in fonts.items():
                zf.write(full, f"{template_extras.FOLDER}{font}")
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    logger.info("Wrote the pack %s", out_path)
    return out_path


def picture(path: str) -> bytes:
    """An image file as the picture of a pack: WebP, at most 1280 pixels wide. Raises BundleError."""
    import io

    from PIL import Image, ImageOps

    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((1280, 1280))
            out = io.BytesIO()
            image.save(out, "WEBP", quality=82)
    except Exception as exc:
        raise BundleError("That picture can't be read. Use a PNG, JPEG or WebP file.") from exc
    return out.getvalue()
