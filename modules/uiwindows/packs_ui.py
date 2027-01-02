# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The template packs window: the gallery, and sharing your own.

Opened from Spore Studio ("All templates"), Source Settings (also its Import) and the command palette.
Every pack shows what is in it before anything is installed.
"""

from __future__ import annotations

import html
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from nicegui import context, run, ui

from .. import overlay_looks, pack_gallery, template_extras, template_packs
from ..notification_engine import notify
from ..template_bundles import EXTENSION, BundleError
from ..template_exporter import bundle_path, downloads_folder, reveal as show_in_folder
from ..ui_buttons import outline_button, primary_button
from ..ui_form_controls import form_select
from ..ui_kit import gone as _gone
from ..ui_tooltip import clickable
from .tabs.integration_ui import (
    button_row, copy_to_clipboard, field, field_label, fields, hint, icon_html, list_box, list_empty, open_url, page_dialog, pill_html,
    row_text_html, section, switch_row,
)

logger = logging.getLogger(__name__)

SHOWN = 48  # gallery cards drawn at once; search narrows the rest
PAGES = (("gallery", "Gallery", "storefront"), ("share", "Share", "ios_share"))
Shown = Union[template_packs.Pack, pack_gallery.Listing]


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def contents(item: Shown) -> str:
    """“3 templates, 1 scene, chat and alerts”."""
    listed = isinstance(item, pack_gallery.Listing)
    templates, scenes = (item.templates, item.scenes) if listed else (len(item.templates), len(item.scenes))
    parts = [_count(templates, "template")] if templates else []
    parts += [_count(scenes, "scene")] if scenes else []
    if item.looks:
        parts.append(_count(item.looks, "restyled overlay") if listed else f"a look for {' and '.join(item.looks)}")
    return ", ".join(parts)


def _picture_html(url: str, large: bool = False) -> str:
    safe = url.startswith(("data:image/", "https://"))
    img = f'<img src="{html.escape(url)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">' if safe else ""
    return f'<div class="pk-pic{" is-large" if large else ""}">{icon_html("widgets")}{img}</div>'


def _failed(exc: Exception, title: str) -> None:
    if isinstance(exc, (BundleError, pack_gallery.GalleryError)):
        notify(str(exc), type="warning", source="source_settings", title=title)
        return
    logger.error("Template packs: %s", title, exc_info=exc)
    notify("See the log for details.", type="error", source="source_settings", title=title, details=f"{type(exc).__name__}: {exc}")


def _refresh_lists() -> None:
    try:
        from .customsources import reload_template_list

        reload_template_list()
    except Exception:
        logger.debug("Source Settings can't be refreshed", exc_info=True)
    try:
        from .spore_studio.editor_view import refresh_templates

        refresh_templates()
    except Exception:
        logger.debug("Spore Studio can't be refreshed", exc_info=True)


class PacksWindow:
    def __init__(self) -> None:
        self.dialog: Any = None
        self.page: Any = None
        self.tabs: Any = None
        self.body: Any = None
        self.grid: Any = None
        self.view = "gallery"
        self.text = ""
        self.category = ""
        self.gallery: Optional[pack_gallery.Gallery] = None
        self.on_installed: Optional[Callable[[str], None]] = None
        self.busy = False
        self.form: Dict[str, Any] = {}

    def open(self, view: str = "gallery") -> None:
        self.dialog, self.page = page_dialog("Template packs", "Ready-made overlays, installed as your own copies", icon="widgets", width=940,
                                             help_topic="overlay_packs", help_tooltip="Template packs help")
        with self.page.wide(top=True):
            with ui.element("div").classes("mycelian-sub-tab-shell"):
                self.tabs = ui.tabs(value=view).classes("w-full settings-tabs mycelian-sub-tabs").props('inline-label aria-label="Template packs"')
                with self.tabs:
                    for key, label, icon in PAGES:
                        ui.tab(key, label=label, icon=icon)
            self.body = ui.element("div").classes("w-full")
        self.tabs.on_value_change(lambda e: self.show(str(e.value)))
        self.show(view)
        self.dialog.open()

    def show(self, view: str) -> None:
        self.view = view if view in {k for k, _l, _i in PAGES} else "gallery"
        self.page.set_status([])
        self.grid = None
        self.body.clear()
        with self.body:
            {"gallery": self._gallery, "share": self._share}[self.view]()

    # ----- the pages ----------------------------------------------------------------------

    def _open_file_row(self) -> None:
        with ui.element("div").classes("itg-sec"), ui.element("div").classes("itg-tool"):
            ui.html(row_text_html("Got a pack from someone?", "Open the .mycelian or .zip file to see what is in it"),
                    sanitize=False).classes("itg-tool-text")
            outline_button("Open a file", self.pick_file, icon="folder_open").props("dense").classes("px-3")

    def _undo_box(self) -> None:
        past = overlay_looks.history()
        if not past:
            return
        names = " and ".join(sorted(past[0]["before"], reverse=True))
        day = time.strftime("%Y-%m-%d", time.localtime(float(past[0].get("at") or 0)))
        with ui.element("div").classes("itg-sec"), ui.element("div").classes("itg-tool"):
            ui.html(row_text_html(f"“{past[0].get('title')}” restyled {names}", f"Applied {day}. Undo brings back the colors and fonts from before"),
                    sanitize=False).classes("itg-tool-text")
            outline_button("Undo", self.undo, icon="undo").props("dense").classes("px-3")

    async def undo(self) -> None:
        try:
            done = await run.io_bound(overlay_looks.undo)
        except Exception as exc:
            _failed(exc, "Couldn't bring back the earlier look")
            return
        if done:
            notify("Overlays that are open update by themselves.", type="success", source="source_settings", title="The earlier look is back")
        _refresh_lists()
        if not _gone(self.body):
            self.show(self.view)

    @staticmethod
    def _card(item: Shown, on_open: Callable[[], Any]) -> None:
        card = ui.element("div").classes("pk-card")
        with card:
            picture = item.picture if isinstance(item, pack_gallery.Listing) else item.preview
            by = " · ".join(p for p in (item.category, f"by {item.author}" if item.author else "") if p)
            code = f'<div class="pk-code">{pill_html("warn", "Contains code", "code")}</div>' if item.custom_code else ""
            ui.html(f'{_picture_html(picture)}<div class="pk-text"><div class="pk-name">{html.escape(item.title)}</div>'
                    f'<div class="pk-by">{html.escape(by)}</div><div class="pk-about">{html.escape(item.description or contents(item))}</div>{code}</div>',
                    sanitize=False).classes("w-full")
        clickable(card).on("click", lambda _e: on_open()).props(f'aria-label="{html.escape(item.title, quote=True)}"')

    def _gallery(self) -> None:
        self._undo_box()
        with ui.element("div").classes("itg-sec"):
            with fields():
                search = field("Search", value=self.text, placeholder="Name, creator or style")
                search.on_value_change(lambda e: self._filter(text=str(e.value or "")))
                with ui.element("div").style("min-width:0"):
                    field_label("Category")
                    form_select(tooltip="Show one kind of pack", options={"": "All", **{c: c for c in template_packs.CATEGORIES}}, value=self.category,
                                on_change=lambda e: self._filter(category=str(e.value or ""))).props("dense outlined").classes("w-full")
            self.grid = ui.element("div").classes("pk-grid mt-2")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Refresh", lambda: self.load(True), icon="refresh").props("dense").classes("px-3")
        self._open_file_row()
        with self.grid:
            list_empty("Loading the gallery…")
            ui.timer(0.05, self.load, once=True)

    def _filter(self, *, text: Optional[str] = None, category: Optional[str] = None) -> None:
        self.text = self.text if text is None else text
        self.category = self.category if category is None else category
        self._show_gallery()

    async def load(self, force: bool = False) -> None:
        if self.busy or _gone(self.grid):
            return
        self.busy, problem = True, ""
        self.page.set_status([("busy", "Loading…")])
        try:
            self.gallery = await run.io_bound(pack_gallery.load, force)
        except pack_gallery.GalleryError as exc:
            problem, self.gallery = str(exc), None
        except Exception:
            logger.error("The gallery could not load", exc_info=True)
            problem, self.gallery = "The gallery could not load. See the log for details.", None
        finally:
            self.busy = False
        if self.view != "gallery" or _gone(self.grid):
            return
        if problem:
            self.page.set_status([("warn", "Not available")])
            self.grid.clear()
            with self.grid:
                list_empty(problem).style("grid-column:1/-1")
            return
        self._show_gallery()

    def _show_gallery(self) -> None:
        if self.gallery is None or _gone(self.grid):
            return
        packs = pack_gallery.search(self.gallery.packs, self.text, self.category)
        self.page.set_status([("warn", "Offline, showing the last list")] if self.gallery.offline else [("ok", _count(len(self.gallery.packs), "pack"))])
        self.grid.clear()
        with self.grid:
            for listing in packs[:SHOWN]:
                self._card(listing, lambda x=listing: self.fetch(x))
            if not packs:
                list_empty("No pack matches." if self.gallery.packs else "No packs yet. Share the first one.").style("grid-column:1/-1")
            elif len(packs) > SHOWN:
                list_empty(f"{len(packs) - SHOWN} more. Search to find them.").style("grid-column:1/-1")

    async def fetch(self, listing: pack_gallery.Listing) -> None:
        """Download a gallery pack and show what is really in it."""
        if self.busy:
            return
        self.busy = True
        self.page.set_status([("busy", f"Downloading {listing.title}…")])
        try:
            pack = await run.io_bound(pack_gallery.download, listing)
        except Exception as exc:
            self.busy = False
            if not _gone(self.grid):
                self._show_gallery()
            _failed(exc, f"Couldn't open “{listing.title}”")
            return
        self.busy = False
        if not _gone(self.grid):
            pack.preview = pack.preview or listing.picture
            self.preview(pack)

    # ----- one pack -----------------------------------------------------------------------

    def pick_file(self) -> None:
        from .file_picker import open_file_picker

        open_file_picker(title="Open a template pack", subtitle="A .mycelian or .zip file someone shared with you", extensions=[EXTENSION, ".zip"],
                         on_pick=lambda result: ui.timer(0.01, lambda: self.open_file(str(result.path)), once=True), scope="system", icon="unarchive",
                         start=str(downloads_folder()), confirm_label="Open")

    async def open_file(self, path: str) -> None:
        try:
            pack = await run.io_bound(template_packs.read_pack, path)
        except Exception as exc:
            _failed(exc, "Couldn't open the file")
            return
        if not _gone(self.body):
            self.preview(pack)

    def preview(self, pack: template_packs.Pack) -> None:
        """What a pack holds and what installing does, before anything happens."""
        try:
            names = template_packs.planned_names(pack)
        except BundleError as exc:
            _failed(exc, "Couldn't open the pack")
            return
        self.page.set_status([])
        self.grid = None
        self.body.clear()
        known = [n for n in pack.looks if overlay_looks.clean(n, pack.looks[n])]
        chosen = {"looks": bool(known)}
        with self.body, ui.element("div").classes("itg-sec"), ui.element("div").classes("pk-detail"):
            with ui.element("div").style("min-width:0"):
                ui.html(_picture_html(pack.preview, large=True), sanitize=False)
                about = f'<div class="pk-about">{html.escape(pack.description)}</div>' if pack.description else ""
                by = " · ".join(p for p in (pack.category if pack.author or pack.description else "", f"by {pack.author}" if pack.author else "",
                                           f"made with Mycelian {pack.app_version}" if pack.app_version else "") if p)
                ui.html(f'<div class="pk-name mt-2">{html.escape(pack.title)}</div><div class="pk-by">{html.escape(by)}</div>{about}', sanitize=False)
            with ui.element("div").style("min-width:0"):
                with list_box():
                    for t in pack.templates:
                        self._line("web_asset", t.name, f"Installs as {names[t.name]}, because the name is taken" if names[t.name] != t.name else "Template")
                    for scene in pack.scenes:
                        self._line("dashboard", scene["name"], f"Scene with {_count(len(scene['slots']), 'overlay')}")
                    for font in pack.fonts:
                        self._line("text_fields", font, "Font, added to the fonts in Mycelian")
                if known:
                    switch_row(f"Restyle my {' and '.join(known)}", "Colors, fonts and animations only. You can undo it here later", True,
                               lambda on: chosen.update(looks=on))
                if pack.custom_code:
                    hint("<br>".join(html.escape(n) for n in pack.notes) + "<br>Only install it when you trust who made it.", icon="code", warn=True)
                if pack.skipped:
                    hint(f"{_count(len(pack.skipped), 'file')} of a type Mycelian doesn't use will be left out.")
                with ui.element("div").classes("itg-actions-end"):
                    outline_button("Back", lambda: self.show(self.view), icon="arrow_back").props("dense").classes("px-3")
                    button = primary_button("Install", lambda: self.install(pack, chosen["looks"], button), icon="download").props("dense").classes("px-3")

    @staticmethod
    def _line(icon: str, title: str, sub: str) -> Any:
        line = ui.element("div").classes("itg-li")
        with line:
            ui.html(icon_html(icon), sanitize=False).classes("itg-li-icon")
            ui.html(row_text_html(title, sub), sanitize=False).classes("itg-li-text")
        return line

    async def install(self, pack: template_packs.Pack, looks: bool, button: Any = None) -> None:
        if self.busy:
            return
        self.busy = True
        if not _gone(button):
            button.props("loading")
        try:
            done = await run.io_bound(lambda: template_packs.install_pack(pack.path, looks=looks))
        except Exception as exc:
            _failed(exc, f"Couldn't install “{pack.title}”")
            return
        finally:
            self.busy = False
            if not _gone(button):
                button.props(remove="loading")
        _refresh_lists()
        if self.on_installed is not None and done.templates:
            self.on_installed(next(iter(done.templates.values())))
        if _gone(self.body):
            notify("Find it in Source Settings and Spore Studio.", type="success", source="source_settings", title=f"“{pack.title}” is installed")
        else:
            self._installed(done)

    def _installed(self, done: template_packs.Installed) -> None:
        """Where everything went and how to get it on stream."""
        from .chatbot_gp_styles import overlay_url

        self.page.set_status([("ok", "Installed")])
        self.body.clear()
        with self.body:
            self._undo_box() if done.looks else None
            with section("check_circle", f"{done.title} is ready"):
                if done.scenes:
                    hint("The scene shows all its overlays at once, so OBS only needs the scene.")
                with list_box():
                    for icon, name in [("dashboard", s) for s in done.scenes.values()] + [("web_asset", t) for t in done.templates.values()]:
                        with self._line(icon, name, "Scene" if icon == "dashboard" else "Template"):
                            if icon == "web_asset":
                                ui.button(icon="edit", on_click=lambda _e=None, n=name: self._edit(n)).props(
                                    'flat round dense size=sm aria-label="Edit in Spore Studio"').classes("itg-ibtn").tooltip("Edit in Spore Studio")
                            ui.button(icon="link", on_click=lambda _e=None, n=name: copy_to_clipboard(overlay_url(n), "Address copied")).props(
                                'flat round dense size=sm aria-label="Copy the address for OBS"').classes("itg-ibtn").tooltip("Copy the address for OBS")
                            outline_button("Add to OBS", lambda _e=None, n=name: self.add_to_obs(n)).props("dense no-wrap").classes("px-3")
                    if not (done.scenes or done.templates):
                        list_empty("Your overlays were restyled. There is nothing to add to OBS.")
                with ui.element("div").classes("itg-actions-end"):
                    outline_button("Back to packs", lambda: self.show(self.view), icon="arrow_back").props("dense").classes("px-3")
                    primary_button("Done", self.dialog.close, icon="check").props("dense").classes("px-3")

    def _edit(self, name: str) -> None:
        from ..help_system.contextual_help import navigate_to_main_tab
        from .spore_studio.editor_view import open_template

        self.dialog.close()
        navigate_to_main_tab("Spore Studio")
        open_template(name)

    @staticmethod
    async def add_to_obs(name: str) -> None:
        """Put an overlay in the scene OBS shows now."""
        from .. import web_engine
        from ..notification_engine import nav_actions_settings
        from ..spore_studio import obs_link

        def go() -> Dict[str, Any]:
            engine = web_engine.web_engine_instance
            if engine is None:
                raise obs_link.ObsLinkError("The overlay server isn't running. Restart Mycelian.")
            state = obs_link.status(engine, name)
            if not state["connected"]:
                raise obs_link.ObsLinkError("OBS isn't connected. Open OBS and check Settings > OBS, or copy the address into a browser source.")
            scene = state["current"] or next(iter(state["scenes"]), "")
            return obs_link.add(engine, name, scene)

        try:
            result = await run.io_bound(go)
        except obs_link.ObsLinkError as exc:
            notify(str(exc), type="warning", source="obs", title="Not added to OBS", actions=nav_actions_settings("OBS"))
            return
        except Exception as exc:
            _failed(exc, "Couldn't add it to OBS")
            return
        notify(result["message"], type="success" if result["ok"] else "error", source="obs",
               title=("Already in OBS" if result["already"] else "Added to OBS") if result["ok"] else "Couldn't add it to OBS")

    # ----- sharing ------------------------------------------------------------------------

    def _share(self) -> None:
        have = template_packs.shareable()
        self.form = {"templates": {}, "scenes": {}, "looks": {}, "preview": None}
        with section("checklist", "What goes in"):
            groups = (("templates", "Spore Studio templates", [(n, n) for n in have["templates"]]), ("scenes", "Scenes, with the templates they show", have["scenes"]),
                      ("looks", "Colors and fonts of other overlays", [(n, n) for n in have["looks"]]))
            for key, label, options in groups:
                if options:
                    field_label(label).classes("mt-2")
                    with ui.element("div").classes("pk-picks"):
                        for value, text in options:
                            self.form[key][value] = ui.checkbox(text).props("dense")
            if not any(options for _k, _l, options in groups):
                list_empty("Make a template in Spore Studio first, then share it here.")
        with section("sell", "About the pack"):
            with fields():
                self.form["title"] = field("Name").props(f"maxlength={template_packs.LIMITS['title']}")
                self.form["author"] = field("Your name or nickname", tip="Everyone who opens the pack sees it").props(
                    f"maxlength={template_packs.LIMITS['author']}")
            with fields(one=True):
                self.form["description"] = field("Description", placeholder="What it shows and what it needs").props(
                    f"maxlength={template_packs.LIMITS['description']}")
            with fields():
                with ui.element("div").style("min-width:0"):
                    field_label("Category")
                    self.form["category"] = form_select(tooltip="Where the gallery lists it", options=list(template_packs.CATEGORIES), value="Other").props(
                        "dense outlined").classes("w-full")
                with ui.element("div").style("min-width:0"):
                    field_label("Picture", "A screenshot of the overlay. The gallery needs one")
                    with ui.element("div").classes("itg-add").style("margin-top:0"):
                        self.form["picture"] = ui.input(placeholder="No picture chosen").props('outlined dense readonly aria-label="Picture"')
                        outline_button("Browse", self.pick_picture, icon="image").props("dense").classes("px-3")
            hint("A pack holds your templates, their settings, and their pictures, sounds and fonts. Look through them for private things, such as names or "
                 "links, and only share media you are allowed to share.", icon="lock")
            with button_row():
                primary_button("Save as a file", lambda: self.export(False), icon="save").props("dense").classes("px-3")
                outline_button("Send to the gallery", lambda: self.export(True), icon="publish").props("dense").classes("px-3")
            hint("The gallery is public. Sending opens a GitHub form where you attach the saved file, so you need a free GitHub account. "
                 "Someone looks at every pack before it is listed.")

    def pick_picture(self) -> None:
        from .file_picker import open_file_picker

        form = self.form

        def chosen(result: Any) -> None:
            try:
                form["preview"] = template_packs.picture(str(result.path))
                form["picture"].value = Path(result.path).name
            except BundleError as exc:
                _failed(exc, "Couldn't use the picture")

        open_file_picker(title="Choose a picture", subtitle="PNG, JPEG or WebP. A 16:9 screenshot works best", extensions=[".png", ".jpg", ".jpeg", ".webp"],
                         on_pick=chosen, kind="image", scope="system", start=str(downloads_folder()))

    async def export(self, submit: bool) -> None:
        form = self.form
        picked: Dict[str, List[str]] = {k: [v for v, box in form[k].items() if box.value] for k in ("templates", "scenes", "looks")}
        title = str(form["title"].value or "").strip()
        if self.busy:
            return
        # GitHub doesn't take .mycelian attachments; a .zip has the same content.
        name = re.sub(r"\s+", " ", title) or "pack"
        path = bundle_path(name)
        if submit:
            path = path.with_suffix(".zip")
            n = 2
            while path.exists():
                path = path.with_name(f"{bundle_path(name).stem} {n}.zip")
                n += 1
        values = {k: str(form[k].value or "") for k in ("author", "description", "category")}

        def go() -> template_packs.Pack:
            template_packs.export_pack(str(path), title=title, preview=form["preview"], **values, **picked)
            if submit:
                try:
                    return pack_gallery.check_submission(str(path))
                except pack_gallery.GalleryError:
                    path.unlink(missing_ok=True)
                    raise
            return template_packs.read_pack(str(path))

        self.busy = True
        try:
            pack = await run.io_bound(go)
        except Exception as exc:
            _failed(exc, "Couldn't send the pack" if submit else "Couldn't save the pack")
            return
        finally:
            self.busy = False
        actions = [{"kind": "call", "label": "Show in folder", "icon": "folder_open", "fn": lambda: show_in_folder(path)}]
        if submit:
            open_url(pack_gallery.submit_url(pack))
            notify(f"Attach {path.name} from {path.parent} to the GitHub form that just opened, then submit it.", type="positive",
                   source="source_settings", title="One step left", actions=actions)
        else:
            fonts = template_extras.sharing_note(str(path))
            notify(f"Saved {path.name} in {path.parent}. Others open it from Template packs or with Import in Source Settings."
                   + (f" {fonts}" if fonts else ""), type="positive", source="source_settings", title="Pack saved", actions=actions)


_window: Optional[PacksWindow] = None


def open_packs(view: str = "gallery") -> PacksWindow:
    global _window
    if _window is not None and not _gone(_window.dialog) and _window.dialog.value and _window.dialog.client is context.client:
        _window.tabs.value = view
        return _window
    _window = PacksWindow()
    _window.open(view)
    return _window


def import_pack(on_installed: Optional[Callable[[str], None]] = None) -> None:
    """Import in Source Settings: pick a file, then look inside it in the packs window."""
    from .file_picker import open_file_picker

    def picked(result: Any) -> None:
        async def show() -> None:
            with context.client.layout:
                window = open_packs()
                window.on_installed = on_installed
                await window.open_file(str(result.path))

        ui.timer(0.01, show, once=True)

    open_file_picker(title="Import a template or pack", subtitle="A .mycelian or .zip file someone shared with you", extensions=[EXTENSION, ".zip"],
                     on_pick=picked, scope="system", icon="unarchive", start=str(downloads_folder()), confirm_label="Open")
