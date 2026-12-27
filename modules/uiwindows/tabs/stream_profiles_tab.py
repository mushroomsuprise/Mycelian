# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings > Stream Profiles: sets of things to turn on and off, and the title presets they can use."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from nicegui import context, run, ui

from ... import stream_presets, stream_profiles
from ...notification_engine import notify
from ...ui_buttons import outline_button, primary_button
from ...ui_dialog_layout import confirm_dialog
from ...ui_tooltip import icon_label
from .integration_ui import (
    IntegrationPage,
    field,
    field_label,
    fields,
    hint,
    list_box,
    list_empty,
    reveal,
    row_text_html,
    section,
)

logger = logging.getLogger(__name__)

SHOWN_CHANGES = 12


def _gone(element: Any) -> bool:
    return element is None or bool(getattr(element, "is_deleted", False))


def _short_list(items: List[str]) -> str:
    more = f" and {len(items) - SHOWN_CHANGES} more" if len(items) > SHOWN_CHANGES else ""
    return ", ".join(items[:SHOWN_CHANGES]) + more


class StreamProfilesTab:
    """Profiles and title presets on the left, the add/edit form of either on the right.

    Each one is saved from its own form, so the page never has unsaved settings; a form
    left open is still there when the user comes back.
    """

    name = "Stream Profiles"

    def __init__(self) -> None:
        self.dirty = False
        self.ui_elements: Dict[str, Any] = {}
        self.page: Any = None
        self.profile_rows: Any = None
        self.rows: Any = None
        self.editor: Any = None
        self.form: Dict[str, Any] = {}
        self.editing: Optional[Dict[str, Any]] = None
        self.profile: Optional[Dict[str, Any]] = None  # the profile whose form is open
        self.switching = False

    def save(self) -> None:
        """Nothing to save for the page as a whole."""

    def discard(self) -> None:
        self.close_editor()

    def on_exit(self) -> None:
        """Nothing to stop: an open form stays as it is until the user comes back."""

    def on_enter(self) -> None:
        self.show()

    # ----- page ---------------------------------------------------------------------------

    def build(self, parent_container: Any) -> None:
        self.page = IntegrationPage(parent_container, "", self.name, "Turn things on and off together, and set your title and category",
                                    icon="switch_account", help_topic="stream_profiles", help_tooltip="Stream profiles help")
        with self.page.head:
            primary_button("New profile", lambda: self.edit_profile({}), icon="add").props("dense").classes("px-3")
        with self.page.column():
            with section("switch_account", "Profiles"):
                self.profile_rows = list_box()
            with section("title", "Title presets"):
                self.rows = list_box()
                with ui.element("div").classes("itg-actions-end"):
                    outline_button("Copy from Twitch", self.from_twitch, icon="download").props("dense").classes("px-3").tooltip(
                        "Start a preset from your current title, category and tags")
                    outline_button("New preset", lambda: self.edit({}), icon="add").props("dense").classes("px-3")
        with self.page.column():
            self.editor = ui.element("div").classes("w-full")
            with section("bolt", "Use them anywhere"):
                hint("Search: press Ctrl+K (Cmd+K on Mac) and type the name.", "search")
                hint("Hotkeys: Settings > App Settings > Hotkeys.", "keyboard")
                hint("Phone: profiles and presets show up on the phone remote.", "smartphone")
                hint("Connectors: the Switch the stream profile and Apply a stream preset actions.", "hub")
                hint("Title presets change Twitch only. YouTube and Kick keep their own titles.")
        self.show()

    def show(self) -> None:
        self._show_profiles()
        self._show_presets()

    # ----- profiles -----------------------------------------------------------------------

    @staticmethod
    def _summary(profile: Dict[str, Any]) -> str:
        preset = stream_presets.options().get(profile["preset"])
        parts = [f"Turns off {len(profile['off'])}" if profile["off"] else "", f"turns on {len(profile['on'])}" if profile["on"] else "",
                 f"title preset {preset}" if preset else "",
                 f"when your category is {' or '.join(profile['categories'])}" if profile["categories"] else ""]
        text = " · ".join(p for p in parts if p)
        return text[:1].upper() + text[1:] if text else "Same as your normal setup"

    def _show_profiles(self) -> None:
        if _gone(self.profile_rows):
            return
        active = stream_profiles.active_id()
        profiles = [stream_profiles._find(stream_profiles.DEFAULT), *stream_profiles.store().all()]
        names = {p["id"]: p["name"] for p in profiles}
        self.page.set_status([("ok", f"{names[active]} is on")])
        self.profile_rows.clear()
        with self.profile_rows:
            for p in profiles:
                default = p["id"] == stream_profiles.DEFAULT
                selected = " is-active" if self.profile and self.profile.get("id") == p["id"] else ""
                with ui.element("div").classes("itg-li" + selected):
                    ui.html(row_text_html(p["name"], "Your normal setup" if default else self._summary(p)), sanitize=False).classes("itg-li-text")
                    if p["id"] == active:
                        ui.html('<span class="itg-icon is-ok" style="font-size:20px" role="img" aria-label="On now">check_circle</span>',
                                sanitize=False).tooltip("On now")
                    else:
                        outline_button("Switch", lambda _e=None, i=p["id"]: self.switch(i)).props("dense").classes("px-3").set_enabled(
                            not self.switching)
                    with ui.element("div").classes("flex flex-nowrap"):
                        if p["id"] != active:
                            self._icon("visibility", "What would change", lambda _e=None, x=p: self.preview(x))
                        if not default:
                            self._icon("edit", "Edit", lambda _e=None, x=p: self.edit_profile(x))
                            self._icon("delete", "Delete", lambda _e=None, x=p: self.delete_profile(x))
            if len(profiles) == 1:
                list_empty("Make a profile for each kind of stream, for example one without sound alerts for calm games.")

    async def switch(self, profile_id: str, *, with_preset: bool = True) -> None:
        if self.switching:
            return
        self.switching = True
        self._show_profiles()
        try:
            ok, message = await run.io_bound(lambda: stream_profiles.switch(profile_id, with_preset=with_preset))
        finally:
            self.switching = False
        notify("" if ok else message, type="success" if ok else "error", source="app",
               title=message if ok else "The profile switch didn't fully work")
        self._show_profiles()

    async def preview(self, profile: Dict[str, Any]) -> None:
        changes = await run.io_bound(stream_profiles.preview, profile)
        self.close_editor()
        with self.editor, section("visibility", f"Switching to {profile['name']}") as panel:
            self._changes(changes)
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Close", self.close_editor).props("dense").classes("px-3")

                async def go() -> None:
                    self.close_editor()
                    await self.switch(profile["id"])

                primary_button("Switch", go, icon="check").props("dense").classes("px-3")
        reveal(panel)

    @staticmethod
    def _changes(changes: List[Any]) -> None:
        for on, icon, text in ((False, "toggle_off", "Turns off: "), (True, "toggle_on", "Turns on: ")):
            names = [name for name, state in changes if state is on]
            if names:
                hint(text + _short_list(names), icon)
        if not changes:
            hint("Nothing would turn on or off right now.")

    def delete_profile(self, profile: Dict[str, Any]) -> None:
        async def go() -> None:
            if not await run.io_bound(stream_profiles.delete, profile["id"]):
                notify("Try again.", type="error", source="app", title="Couldn't delete the profile")
            elif self.profile and self.profile.get("id") == profile["id"]:
                self.close_editor()
            self.show()

        with context.client.layout:
            confirm_dialog(f"Delete “{profile['name']}”?", "If it is on, your normal setup comes back first. Hotkeys and connectors "
                           "that use it stop working.", on_confirm=go, confirm="Delete", danger=True)

    def edit_profile(self, profile: Dict[str, Any]) -> None:
        self.close_editor(redraw=False)
        self.profile = profile
        self.show()
        choices = {k: stream_profiles.label(k, name) for k, (name, _on) in stream_profiles.states().items()}
        presets = {"": "Leave the title alone", **stream_presets.options()}

        def pick(text: str, tip: str, value: List[str]) -> Any:
            field_label(text, tip)
            return ui.select(choices, value=[k for k in value if k in choices], multiple=True, with_input=True).props(
                "outlined dense use-chips hide-bottom-space").classes("w-full")

        with self.editor, section("edit", "Edit profile" if profile.get("id") else "New profile") as panel:
            with fields():
                name = field("Name", value=profile.get("name", "")).props("maxlength=60")
                with ui.element("div").style("min-width:0"):
                    field_label("Title preset", "Set when you switch to this profile")
                    preset = ui.select(presets, value=profile.get("preset") if profile.get("preset") in presets else "").props(
                        "outlined dense").classes("w-full")
            with fields(one=True):
                with ui.element("div").style("min-width:0"):
                    off = pick("Turn these off", "Type to search your alerts, connectors, commands and chat events", profile.get("off") or [])
                with ui.element("div").style("min-width:0"):
                    on = pick("Turn these on", "For things that are normally off", profile.get("on") or [])
                categories = field("Switch by itself when your Twitch category is", value=", ".join(profile.get("categories") or []),
                                   placeholder="Chess, Just Chatting",
                                   tip="Separate categories with commas. With any other category, your normal setup comes back.")
            hint("Everything you don't pick stays as it is. Alerts that are off still show in the activity feed.")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Cancel", self.close_editor).props("dense").classes("px-3")
                primary_button("Save profile", self.save_profile, icon="check").props("dense").classes("px-3")
        # Things a profile lists that can't be found right now are kept, in case they come back.
        self.form = {"name": name, "preset": preset, "off": off, "on": on, "categories": categories,
                     "kept": {side: [k for k in profile.get(side) or [] if k not in choices] for side in ("off", "on")}}
        reveal(panel)

    async def save_profile(self) -> None:
        form, profile = self.form, self.profile
        if not form or profile is None:
            return
        name = str(form["name"].value or "").strip()
        others = {p["name"].casefold() for p in stream_profiles.store().all() if p["id"] != profile.get("id")}
        if not name or name.casefold() in others | {stream_profiles.DEFAULT_NAME.casefold()}:
            form["name"].error = "Give it a name" if not name else "This name is taken"
            return
        both = set(form["off"].value or []) & set(form["on"].value or [])
        if both:
            notify("Pick each thing in one list only.", type="warning", source="app", title="Something is both turned on and off")
            return
        saved = stream_profiles.store().save({
            "id": profile.get("id"), "name": name, "preset": form["preset"].value, "categories": form["categories"].value,
            **{side: [*(form[side].value or []), *form["kept"][side]] for side in ("off", "on")}})
        if saved is None:
            notify("Try again.", type="error", source="app", title="Couldn't save the profile")
            return
        self.close_editor()
        if saved["id"] == stream_profiles.active_id():
            await self.switch(saved["id"], with_preset=False)  # it is on: its new differences apply now

    # ----- title presets ------------------------------------------------------------------

    def _show_presets(self) -> None:
        if _gone(self.rows):
            return
        self.rows.clear()
        presets = stream_presets.store().all()
        with self.rows:
            if not presets:
                list_empty("No presets yet. A preset holds a title, category and tags.")
            for index, preset in enumerate(presets):
                active = " is-active" if self.editing and self.editing.get("id") == preset["id"] else ""
                with ui.element("div").classes("itg-li" + active):
                    ui.html(row_text_html(preset["name"], stream_presets.summary(preset)), sanitize=False).classes("itg-li-text")
                    outline_button("Apply", lambda _e=None, i=preset["id"]: self.apply(i)).props("dense").classes("px-3")
                    with ui.element("div").classes("flex flex-nowrap"):
                        up = self._icon("arrow_upward", "Move up", lambda _e=None, i=preset["id"]: self.move_up(i))
                        up.set_enabled(index > 0)
                        self._icon("edit", "Edit", lambda _e=None, p=preset: self.edit(p))
                        self._icon("delete", "Delete", lambda _e=None, p=preset: self.delete(p))

    @staticmethod
    def _icon(icon: str, label: str, on_click: Any) -> Any:
        return ui.button(icon=icon, on_click=on_click).props("flat round dense size=sm").props(icon_label(label)).classes("itg-ibtn")

    async def apply(self, preset_id: str) -> None:
        ok, message = await run.io_bound(stream_presets.run, preset_id)
        notify("" if ok else message, type="success" if ok else "error", source="twitch",
               title=message if ok else "Couldn't apply the stream preset")

    def move_up(self, preset_id: str) -> None:
        stream_presets.store().move(preset_id, -1)
        self.show()

    def delete(self, preset: Dict[str, Any]) -> None:
        def go() -> None:
            if not stream_presets.store().delete(preset["id"]):
                notify("Try again.", type="error", source="app", title="Couldn't delete the preset")
            elif self.editing and self.editing.get("id") == preset["id"]:
                self.close_editor()
            self.show()

        with context.client.layout:
            confirm_dialog(f"Delete “{preset['name']}”?", "Hotkeys and connectors that use it stop working.",
                           on_confirm=go, confirm="Delete", danger=True)

    async def from_twitch(self) -> None:
        from ... import chatbot_lookups as cl

        try:
            now = await run.io_bound(cl.run_blocking, stream_presets.current, 12.0)
        except Exception as exc:
            logger.debug("stream preset: current title not read", exc_info=True)
            notify(getattr(exc, "message", "") or "Twitch didn't answer.", type="error", source="twitch",
                   title="Couldn't read your title and category")
            return
        self.edit({"name": now["category"], **now})

    # ----- the preset form --------------------------------------------------------------

    def close_editor(self, *, redraw: bool = True) -> None:
        self.editing = self.profile = None
        self.form = {}
        if not _gone(self.editor):
            self.editor.clear()
        if redraw:
            self.show()

    def edit(self, preset: Dict[str, Any]) -> None:
        self.close_editor(redraw=False)
        self.editing = preset
        self.show()
        with self.editor, section("edit", "Edit preset" if preset.get("id") else "New preset") as panel:
            with fields():
                name = field("Name", value=preset.get("name", "")).props("maxlength=60")
                category = field("Category", value=preset.get("category", ""), placeholder="Just Chatting")
            with fields(one=True):
                title = field("Stream title", value=preset.get("title", ""),
                              tip="Variables such as {global.day} work. Twitch allows 140 characters.").props("hide-bottom-space")
                tags = field("Tags", value=", ".join(preset.get("tags") or []), placeholder="English, Chill",
                             tip="Up to 10, separated by commas")
            title.validation = {
                f"Twitch allows {stream_presets.MAX_TITLE} characters":
                    lambda v: "{" in str(v or "") or len(str(v or "")) <= stream_presets.MAX_TITLE}
            hint("Fields you leave empty stay as they are on Twitch.")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Cancel", self.close_editor).props("dense").classes("px-3")
                primary_button("Save preset", self.save_preset, icon="check").props("dense").classes("px-3")
        self.form = {"name": name, "title": title, "category": category, "tags": tags}
        reveal(panel)

    async def save_preset(self) -> None:
        form, preset = self.form, self.editing
        if not form or preset is None:
            return
        if not str(form["name"].value or "").strip():
            form["name"].error = "Give it a name"
            return
        if not form["title"].validate():
            return
        item = {"id": preset.get("id"), "name": form["name"].value, "title": form["title"].value,
                "category": str(form["category"].value or "").strip(), "tags": form["tags"].value, "category_id": ""}
        if not (str(item["title"] or "").strip() or item["category"] or stream_presets.clean_tags(item["tags"])):
            notify("Fill in a title, a category or tags.", type="warning", source="app", title="The preset is empty")
            return
        if item["category"]:
            if item["category"] == preset.get("category") and preset.get("category_id"):
                item["category_id"] = preset["category_id"]
            else:
                problem = await self._look_up_category(item)
                if problem:
                    form["category"].error = problem
                    return
        if stream_presets.store().save(item) is None:
            notify("Try again.", type="error", source="app", title="Couldn't save the preset")
            return
        if self.form is form:  # not when another preset was opened while Twitch looked up the category
            self.close_editor()
        else:
            self.show()

    @staticmethod
    async def _look_up_category(item: Dict[str, Any]) -> str:
        """Fill in the category's id and exact name; returns what is wrong with it, if anything.

        When Twitch can't be asked, the name is saved and looked up when the preset is applied.
        """
        from ... import chatbot_lookups as cl

        try:
            item["category_id"], item["category"] = await run.io_bound(
                cl.run_blocking, lambda: stream_presets.find_category(item["category"]), 12.0)
        except cl.LookupFailure as exc:
            if exc.reason == "not_found":
                return exc.message
        except Exception:
            logger.debug("stream preset: category not looked up", exc_info=True)
        return ""
