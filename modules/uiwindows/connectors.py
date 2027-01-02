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

import datetime
import html as html_lib
import json
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from nicegui import context, ui

from ..ui_kit import copy_name
from ..ui_tooltip import clickable, icon_label, tip
from ..notification_engine import notify
from ..ui_buttons import destructive_button, outline_button, primary_button


from .. import (
    connector_layout_store,
    connector_manager,
    connector_share,
)
from .connectors_styles import CONNECTORS_CSS
from .service_brand_icons import SERVICE_BRAND_SVG
from ..connector_core import (
    Connector,
    TriggerType,
)
from ..connector_variables import EXTRA_TRIGGER_ICONS

logger = logging.getLogger(__name__)

# Global references for UI state
connectors_container = None
search_input = None
current_search = ""
current_status = "all"  # All / On / Off filter
_filter_chips: Dict[str, Any] = {}
_bar_sub_label = None
_no_match_label = None
connector_cards = {}  # Store connector cards by ID for search functionality
folder_cards = {}  # folder_id -> folder wrapper element for search
connector_parent_folder: Dict[str, Optional[str]] = (
    {}
)  # connector_id -> folder_id if inside a folder, else None
_client_drag_state: Dict[int, Dict[str, Optional[str]]] = {}
# Host for folder floating panels (survives connectors_container.clear())
_folder_dialog_host: Optional[Any] = None
_folder_floaters: Dict[str, Dict[str, Any]] = {}
folder_tile_title_labels: Dict[str, Any] = {}
# folder_id -> {"desc", "switch", "members": {connector_id: preview element}} for in-place updates
_folder_tile_refs: Dict[str, Dict[str, Any]] = {}
# connector_id -> footer stat element (patched after a test or a run)
_card_stats: Dict[str, Any] = {}
# folder_id -> last position/size of its floating window (kept across list refreshes)
_folder_geom: Dict[str, Dict[str, float]] = {}
# Set while code (not the user) changes a folder switch, so its handler doesn't run.
_syncing_switch = False
_move_dialog: Optional[Any] = None
# Quasar / NiceGUI dialogs use z-index ~6000+; keep floaters below so edit/create dialogs stack on top.
_FOLDER_FLOAT_Z_HOST = 5500
_FOLDER_FLOAT_Z_SHELL_BASE = 5510


def create_connectors_tab():
    """Create the Connectors tab UI"""
    global connectors_container, _folder_dialog_host, _bar_sub_label, current_status
    from ..help_system.help_render import (
        inject_page_stylesheet,
        promote_color_importance,
        scope_selectors,
    )

    inject_page_stylesheet(
        "mycelian-connectors", promote_color_importance(scope_selectors(CONNECTORS_CSS, ".cnx"))
    )
    _install_drag_hooks()
    current_status = "all"

    with ui.element("div").classes("tab-surface cnx w-full h-full flex flex-col gap-3 p-4"):
        with ui.element("div").classes("cx-bar"):
            ui.html(
                '<span class="cx-bar-icon"><span class="cx-icon">hub</span></span>', sanitize=False
            ).classes("contents")
            with ui.element("div"):
                ui.label("Connectors").classes("cx-bar-title")
                _bar_sub_label = ui.label("When something happens, do something.").classes("cx-bar-sub")
            ui.element("div").classes("cx-spacer")
            global search_input
            search_input = (
                ui.input(placeholder="Search name, trigger or action", on_change=on_search_change)
                .props("dense outlined clearable")
                .classes("cx-search")
            )
            with search_input.add_slot("prepend"):
                ui.icon("search").classes("text-base")
            tip(search_input, "Filter connectors by name, description, trigger, action or service (Twitch, Kick, OBS…)")
            with ui.element("div").classes("cx-filters"):
                for key, label in (("all", "All"), ("on", "On"), ("off", "Off")):
                    chip = clickable(ui.element("div"), f"Show {label.lower()} connectors").on(
                        "click", lambda _e, k=key: _set_status_filter(k))
                    chip.classes("cx-filter is-on" if key == "all" else "cx-filter")
                    chip.props(f"aria-pressed={'true' if key == 'all' else 'false'}")
                    with chip:
                        ui.label(label)
                        count = ui.html("<b>0</b>", sanitize=False).classes("contents")
                    _filter_chips[key] = (chip, count)
            refresh_btn = ui.button(icon="refresh", on_click=refresh_connectors).props("outline dense color=primary")
            refresh_btn.classes("px-2").props(icon_label("Reload connectors"))
            import_btn = ui.button(icon="file_open", on_click=import_connectors_from_file).props(
                "outline dense color=primary")
            import_btn.classes("px-2").props(icon_label("Import connectors from a file"))
            primary_button("New connector", show_create_connector_dialog, icon="add").props("dense").classes("px-4")

        with ui.element("div").classes("grow overflow-hidden relative"):
            with ui.scroll_area().classes("w-full h-full"):
                connectors_container = ui.element("div").classes("w-full pb-2")

            _ensure_folder_dialog_host()

        load_connectors()
        update_search_visibility()
    _start_live_card_updates()


def _install_drag_hooks() -> None:
    """Show the "move out of folder" bar only while a card from a folder is being dragged."""
    ui.run_javascript(
        """
        if (!window.__mycelianCxDrag) {
          window.__mycelianCxDrag = true;
          document.addEventListener('dragstart', (e) => {
            const card = e.target && e.target.closest && e.target.closest('[data-connector-id]');
            if (card && card.hasAttribute('data-folder-parent')) document.body.classList.add('cx-dragging');
          }, true);
          const clear = () => document.body.classList.remove('cx-dragging');
          document.addEventListener('dragend', clear, true);
          document.addEventListener('drop', () => setTimeout(clear, 0), true);
        }
        """
    )


def _set_status_filter(key: str) -> None:
    global current_status
    current_status = key
    for k, (chip, _count) in _filter_chips.items():
        if chip.is_deleted:
            continue
        if k == key:
            chip.classes(add="is-on")
        else:
            chip.classes(remove="is-on")
        chip.props(f"aria-pressed={'true' if k == key else 'false'}")
    update_search_visibility()


def _update_toolbar_counts(connectors: Dict[str, "Connector"], folder_count: int) -> None:
    total = len(connectors)
    on = sum(1 for c in connectors.values() if c.enabled)
    for key, value in (("all", total), ("on", on), ("off", total - on)):
        pair = _filter_chips.get(key)
        if pair and not pair[1].is_deleted:
            pair[1].set_content(f"<b>{value}</b>")
    if _bar_sub_label is not None and not _bar_sub_label.is_deleted:
        text = f"When something happens, do something. {total} connector{'s' if total != 1 else ''}"
        if folder_count:
            text += f" in {folder_count} folder{'s' if folder_count != 1 else ''}"
        _bar_sub_label.set_text(text + ".")


def _folder_header_drag_js(panel_dom_id: str) -> str:
    """Client-only drag for folder floaters; panel_dom_id is NiceGUI DOM id (e.g. c42)."""
    pid = json.dumps(panel_dom_id)
    return f"""(e) => {{
      if (e.button !== 0) return;
      if (e.target && e.target.closest && e.target.closest('button, .q-btn, [role="button"]')) return;
      const panel = document.getElementById({pid});
      if (!panel) return;
      const r = panel.getBoundingClientRect();
      const ox = e.clientX - r.left;
      const oy = e.clientY - r.top;
      panel.style.left = r.left + 'px';
      panel.style.top = r.top + 'px';
      panel.style.right = 'auto';
      panel.style.margin = '0';
      const move = (ev) => {{
        let nx = ev.clientX - ox;
        let ny = ev.clientY - oy;
        const w = panel.offsetWidth;
        const h = panel.offsetHeight;
        nx = Math.max(8, Math.min(nx, window.innerWidth - w - 8));
        ny = Math.max(8, Math.min(ny, window.innerHeight - h - 8));
        panel.style.left = nx + 'px';
        panel.style.top = ny + 'px';
        ev.preventDefault();
      }};
      const up = (ev) => {{
        window.removeEventListener('mousemove', move, true);
        window.removeEventListener('mouseup', up, true);
        if (ev) ev.preventDefault();
      }};
      window.addEventListener('mousemove', move, true);
      window.addEventListener('mouseup', up, true);
      e.preventDefault();
      e.stopPropagation();
    }}"""


def _ensure_folder_dialog_host() -> None:
    global _folder_dialog_host
    if _folder_dialog_host is not None and not _folder_dialog_host.is_deleted:
        return
    _folder_dialog_host = (
        ui.element("div")
        .classes("fixed top-0 left-0 w-0 h-0 overflow-visible")
        .style(f"z-index:{_FOLDER_FLOAT_Z_HOST}")
    )


def _detach_folder_member_cards(folder_id: str) -> None:
    layout = connector_layout_store.load_layout()
    spec = (layout.get("folders") or {}).get(folder_id) or {}
    for cid in spec.get("connector_ids") or []:
        connector_cards.pop(cid, None)
        connector_parent_folder.pop(cid, None)


def _close_folder_floater(folder_id: str) -> None:
    st = _folder_floaters.pop(folder_id, None)
    if not st:
        return
    _detach_folder_member_cards(folder_id)
    shell = st.get("shell")
    if shell is not None and not shell.is_deleted:
        try:
            shell.delete()
        except Exception:
            pass


def _close_all_folder_floaters() -> None:
    for fid in list(_folder_floaters.keys()):
        _close_folder_floater(fid)


def _open_folder_floating_window(folder_id: str) -> None:
    global _folder_floaters

    _ensure_folder_dialog_host()
    mgr = connector_manager.get_manager()
    connectors = mgr.get_all_connectors()
    layout = _layout_now()
    spec = (layout.get("folders") or {}).get(folder_id)
    if not spec or not isinstance(spec, dict):
        notify("That folder no longer exists. The list was refreshed.", type="info", source="connectors")
        refresh_connectors()
        return
    title = str(spec.get("name") or "Folder")
    member_ids = [cid for cid in spec.get("connector_ids") or [] if cid in connectors]
    fold_state = _folder_members_enabled_state(member_ids, connectors)

    existing = _folder_floaters.get(folder_id)
    if existing:
        sh = existing.get("shell")
        if sh is not None and not sh.is_deleted:
            notify("This folder is already open", type="info", source="connectors")
            return
        _folder_floaters.pop(folder_id, None)

    assert _folder_dialog_host is not None
    offset = len(_folder_floaters)
    z = _FOLDER_FLOAT_Z_SHELL_BASE + min(offset, 85)
    geom = _folder_geom.get(folder_id)
    if geom:
        place = (
            f"left:{geom['l']:.0f}px;top:{geom['t']:.0f}px;"
            f"width:{geom['w']:.0f}px;height:{geom['h']:.0f}px;"
        )
    else:
        place = (
            f"left:{min(40 + offset * 28, 280)}px;"
            f"top:{min(72 + offset * 24, 200)}px;"
            "width:min(92vw, 1000px);"
            "height:min(70vh, 620px);"
        )

    with _folder_dialog_host:
        shell = ui.element("div").classes("cx-float pointer-events-auto")
        shell.style(
            "position:fixed;"
            + place
            + "min-width:340px;"
            "min-height:260px;"
            "max-width:96vw;"
            "max-height:90vh;"
            "resize:both;"
            f"z-index:{z};"
        )
        # Moving (header drag) and resizing (corner) both end with a mouseup inside the
        # window: remember where it is so a list refresh reopens it in the same spot.
        shell.on(
            "mouseup",
            lambda e, fid=folder_id: _remember_floater_geom(fid, e.args),
            js_handler=(
                "(e) => { const r = e.currentTarget.getBoundingClientRect();"
                " emit({l: r.left, t: r.top, w: r.width, h: r.height}); }"
            ),
            throttle=0.25,
        )
        with shell:
            head = ui.element("div").classes("cx-float-head")
            head.on(
                "mousedown.capture",
                js_handler=_folder_header_drag_js(f"c{shell.id}"),
            )
            n_on = sum(1 for cid in member_ids if connectors[cid].enabled)
            with head:
                ui.html(
                    '<span class="cx-tile is-folder"><span class="cx-icon">folder_open</span></span>',
                    sanitize=False,
                ).classes("contents")
                with ui.element("div").classes("cx-title"):
                    title_label = ui.label(title).classes("cx-name")
                    floater_desc = ui.label(_folder_float_desc(len(member_ids), n_on)).classes("cx-desc")
                floater_enable_sw = _folder_switch(folder_id, fold_state, bool(member_ids))
                ui.button(
                    icon="edit", on_click=lambda f=folder_id: show_rename_folder_dialog(f)
                ).props("flat round dense size=sm").props(icon_label("Rename folder"))
                ui.button(icon="close", on_click=lambda f=folder_id: _close_folder_floater(f)).props(
                    "flat round dense size=sm"
                ).props(icon_label("Close"))

            body = ui.element("div").classes("cx-float-body")
            body.on("dragover", js_handler="(e) => e.preventDefault()")
            body.on("drop", lambda _: _handle_drop_on_folder(folder_id), js_handler="(e) => { e.preventDefault(); emit(); }")
            with body:
                body_grid = ui.element("div").classes("cx-grid")
                with body_grid:
                    for cid in member_ids:
                        create_connector_card(cid, connectors[cid], folder_id)
                    if not member_ids:
                        ui.label("Drag connectors here to add them to this folder.").classes(
                            "cx-members-empty"
                        )

    _folder_floaters[folder_id] = {
        "shell": shell,
        "body_grid": body_grid,
        "title_label": title_label,
        "desc": floater_desc,
        "switch": floater_enable_sw,
        "is_open": True,
    }
    update_search_visibility()


def _folder_float_desc(count: int, n_on: int) -> str:
    return f"{count} connector{'s' if count != 1 else ''} · {n_on} on · drag a card out to remove it"


def _folder_tile_desc(count: int, n_on: int) -> str:
    return f"{count} connector{'s' if count != 1 else ''} · {n_on} on"


def _on_folder_switch(folder_id: str, value: Any) -> None:
    if _syncing_switch:
        return
    set_folder_connectors_enabled(folder_id, bool(value))


def _folder_switch(folder_id: str, fold_state: str, has_members: bool):
    """The on/off switch for a whole folder (the in-between look means some are on)."""
    sw = ui.switch(
        value=(None if fold_state == "mixed" else fold_state == "all_on"),
        on_change=lambda e, fid=folder_id: _on_folder_switch(fid, e.value),
    ).props("dense color=positive")
    tip(sw, "Turn every connector in this folder on or off")
    sw.props(f"aria-label={json.dumps('Turn every connector in this folder on or off')}")
    if fold_state == "mixed":
        sw.props("color=warning")
    if not has_members:
        sw.disable()
    return sw


def _set_folder_switch(sw: Any, fold_state: str) -> None:
    """Show a folder's state on its switch without running its on/off handler."""
    global _syncing_switch
    if sw is None or getattr(sw, "is_deleted", False):
        return
    _syncing_switch = True
    try:
        sw.value = None if fold_state == "mixed" else fold_state == "all_on"
    finally:
        _syncing_switch = False
    sw.props("color=warning" if fold_state == "mixed" else "color=positive")


def _remember_floater_geom(folder_id: str, args: Any) -> None:
    if not isinstance(args, dict):
        return
    try:
        geom = {k: float(args[k]) for k in ("l", "t", "w", "h")}
    except (KeyError, TypeError, ValueError):
        return
    if geom["w"] < 100 or geom["h"] < 100:
        return  # hidden or collapsed: keep the last good size
    geom["l"] = max(0.0, geom["l"])
    geom["t"] = max(0.0, geom["t"])
    _folder_geom[folder_id] = geom


def _update_folder_floater_title(folder_id: str, new_title: str) -> None:
    st = _folder_floaters.get(folder_id)
    if not st:
        return
    lbl = st.get("title_label")
    if lbl is not None and not lbl.is_deleted:
        lbl.text = new_title


def _drag_client_id() -> int:
    return context.client.id


def _set_drag_source(connector_id: str, from_folder_id: Optional[str]) -> None:
    _client_drag_state[_drag_client_id()] = {
        "connector_id": connector_id,
        "from_folder_id": from_folder_id,
    }


def _peek_drag_source() -> Optional[Dict[str, Optional[str]]]:
    return _client_drag_state.get(_drag_client_id())


def _pop_drag_source() -> Optional[Dict[str, Optional[str]]]:
    return _client_drag_state.pop(_drag_client_id(), None)


def _clear_drag_source() -> None:
    _client_drag_state.pop(_drag_client_id(), None)


_SERVICE_WORDS = {
    "twitch": "twitch", "youtube": "youtube", "obs": "obs", "discord": "discord", "kick": "kick",
    "spotify": "spotify", "streamlabs": "streamlabs", "streamelements": "streamelements",
}


def _connector_search_blob(connector: Connector) -> str:
    """Searchable text: name, description, trigger, actions, and the services they use."""
    trigger_type = connector.trigger.trigger_type if connector.trigger else None
    trig = format_trigger_name(trigger_type) if trigger_type else ""
    parts = [
        connector.name or "",
        connector.description or "",
        trig,
    ]
    if trigger_type is not None:
        brand = _trigger_brand_key(trigger_type)
        if brand:
            parts.append(_SERVICE_WORDS.get(brand, brand))
        try:
            from .. import connector_variables

            group = (connector_variables.trigger_info(trigger_type) or {}).get("group")
            if group:
                parts.append(str(group))
        except Exception:
            pass
    for action in connector.actions or []:
        parts.append(get_action_display_name(action))
        value = getattr(getattr(action, "action_type", None), "value", "") or ""
        brand = _ACTION_BRANDS.get(value)
        if brand:
            parts.append(brand)
        for target in getattr(action, "reply_targets", None) or []:
            parts.append(str(target))
    return " ".join(parts).lower()


_CARD_DROP_ZONE_JS = (
    "const el = e.currentTarget; const r = el.getBoundingClientRect();"
    " const x = (e.clientX - r.left) / Math.max(1, r.width);"
    " const zone = x < 0.28 ? 'before' : (x > 0.72 ? 'after' : 'into');"
    " el.classList.remove('is-drop-before', 'is-drop-after', 'is-drop-into');"
)
_CARD_DRAGOVER_JS = (
    "(e) => { e.preventDefault(); " + _CARD_DROP_ZONE_JS + " el.classList.add('is-drop-' + zone); }"
)
_CARD_DRAGLEAVE_JS = (
    "(e) => { if (!e.currentTarget.contains(e.relatedTarget))"
    " e.currentTarget.classList.remove('is-drop-before', 'is-drop-after', 'is-drop-into'); }"
)
_CARD_DROP_JS = "(e) => { e.preventDefault(); " + _CARD_DROP_ZONE_JS + " emit({zone: zone, after: x >= 0.5}); }"


def _reconciled(raw_layout: Dict[str, Any]) -> Dict[str, Any]:
    """*raw_layout* without deleted connectors and with new ones added.

    Saving it is always safe: connectors that can't be shown now (not loaded yet, or unreadable
    in this version) keep their folder and place.
    """
    manager = connector_manager.get_manager()
    loaded = manager.connectors_loaded  # before the ids: a load that finishes in between is complete
    ids = manager.stored_connector_ids()
    if not loaded:
        ids |= connector_layout_store.layout_connector_ids(raw_layout)
    return connector_layout_store.reconcile_layout(raw_layout, ids)


def _layout_now() -> Dict[str, Any]:
    return _reconciled(connector_layout_store.load_layout())


def _folder_of(layout: Dict[str, Any], connector_id: str) -> Optional[str]:
    for fid, spec in (layout.get("folders") or {}).items():
        if connector_id in (spec.get("connector_ids") or []):
            return fid
    return None


def _handle_drop_on_card(target_id: str, drop: Any = None) -> None:
    """A card dropped on another card.

    Edges place it before / after that card (reorder, or move into the target's folder);
    the middle of a top-level card makes a new folder with both. Inside a folder the
    middle reorders too, so cards don't leave their folder by accident.
    """
    st = _peek_drag_source()
    if not st:
        return
    src = st["connector_id"]
    _pop_drag_source()
    if not src or src == target_id:
        return
    info = drop if isinstance(drop, dict) else {}
    zone = str(info.get("zone") or "into")
    after = bool(info.get("after")) if zone == "into" else zone == "after"
    layout = _layout_now()
    target_folder = _folder_of(layout, target_id)
    src_folder = _folder_of(layout, src)
    if zone == "into" and target_folder is None:
        new_layout, new_fid = connector_layout_store.merge_into_new_folder(layout, src, target_id)
        if not new_fid:
            return
        connector_layout_store.save_layout(new_layout)
        load_connectors()
        update_search_visibility()
        _prompt_new_folder_name(new_fid)
        return
    new_layout = connector_layout_store.place_connector_near(layout, src, target_id, after=after)
    connector_layout_store.save_layout(new_layout)
    load_connectors()
    update_search_visibility()
    if target_folder and target_folder != src_folder:
        name = str(((new_layout.get("folders") or {}).get(target_folder) or {}).get("name") or "the folder")
        notify(f"Moved into “{name}”", type="info", source="connectors")


def _handle_drop_on_folder(folder_id: str) -> None:
    st = _peek_drag_source()
    if not st:
        return
    src = st["connector_id"]
    if st.get("from_folder_id") == folder_id:
        _pop_drag_source()
        return
    _pop_drag_source()
    layout = _layout_now()
    new_layout = connector_layout_store.move_connector_to_folder(
        layout, src, folder_id
    )
    connector_layout_store.save_layout(new_layout)
    load_connectors()
    update_search_visibility()


def _handle_drop_on_root() -> None:
    st = _peek_drag_source()
    if not st:
        return
    if st.get("from_folder_id") is None:
        _pop_drag_source()
        return
    _pop_drag_source()
    src = st["connector_id"]
    layout = _layout_now()
    new_layout = connector_layout_store.move_connector_to_root(layout, src)
    connector_layout_store.save_layout(new_layout)
    load_connectors()
    update_search_visibility()


def _prompt_new_folder_name(folder_id: str) -> None:
    layout = connector_layout_store.load_layout()
    spec = (layout.get("folders") or {}).get(folder_id) or {}
    cur = str(spec.get("name") or "New folder")

    def save_name(name: str, dialog: ui.dialog) -> None:
        lay = _layout_now()
        new_lay = connector_layout_store.rename_folder(lay, folder_id, name)
        connector_layout_store.save_layout(new_lay)
        dialog.close()
        load_connectors()
        update_search_visibility()

    _folder_name_dialog("Name this folder", cur, save_name)


def show_rename_folder_dialog(folder_id: str) -> None:
    layout = connector_layout_store.load_layout()
    spec = (layout.get("folders") or {}).get(folder_id) or {}
    cur = str(spec.get("name") or "Folder")

    def save_name(name: str, dialog: ui.dialog) -> None:
        lay = _layout_now()
        new_lay = connector_layout_store.rename_folder(lay, folder_id, name)
        connector_layout_store.save_layout(new_lay)
        dialog.close()
        _update_folder_floater_title(folder_id, name)
        tl = folder_tile_title_labels.get(folder_id)
        if tl is not None and not tl.is_deleted:
            tl.text = name
        update_search_visibility()

    _folder_name_dialog("Rename folder", cur, save_name)


def _folder_name_dialog(title: str, current: str, save_name) -> None:
    """Small name dialog for folders: Enter saves, Esc or Cancel closes."""
    with ui.dialog() as dialog:
        with ui.card().classes("p-4 min-w-[20rem]"):
            ui.label(title).classes("text-lg font-semibold mb-2")
            inp = ui.input(value=current).props("autofocus").classes("w-full mb-3")

            def submit() -> None:
                save_name((inp.value or "").strip() or "Folder", dialog)

            inp.on("keydown.enter", submit)
            with ui.row().classes("w-full justify-end gap-2"):
                outline_button("Cancel", dialog.close)
                primary_button("Save", submit)
    dialog.open()


def show_delete_folder_dialog(folder_id: str) -> None:
    def keep_connectors(dialog: ui.dialog) -> None:
        _close_folder_floater(folder_id)
        lay = _layout_now()
        new_lay = connector_layout_store.delete_folder_keep_connectors(lay, folder_id)
        connector_layout_store.save_layout(new_lay)
        dialog.close()
        load_connectors()
        update_search_visibility()

    def delete_all(dialog: ui.dialog) -> None:
        _close_folder_floater(folder_id)
        mgr = connector_manager.get_manager()
        lay = _layout_now()
        new_lay, members = connector_layout_store.delete_folder_record_only(
            lay, folder_id
        )
        connector_layout_store.save_layout(new_lay)
        dialog.close()
        removed = 0
        failed = []
        for cid in members:
            existing = mgr.get_connector(cid)
            if mgr.remove_connector(cid):
                removed += 1
            elif existing is not None:
                failed.append(existing.name or cid)
        load_connectors()
        update_search_visibility()
        if failed:
            notify(", ".join(f"“{n}”" for n in failed[:3]) + (f" and {len(failed) - 3} more" if len(failed) > 3 else ""),
                   type="error", source="connectors",
                   title=f"Couldn't delete {len(failed)} connector{'s' if len(failed) != 1 else ''}",
                   hint="They are back on the main grid. Try deleting them again.")
        if removed and mgr.last_save_ok:
            notify(f"Deleted the folder and {removed} connector{'s' if removed != 1 else ''}", type="success",
                   source="connectors")

    with ui.dialog().props("persistent") as dialog:
        with ui.card().classes("p-4 max-w-lg"):
            ui.label("Delete folder").classes("text-lg font-semibold mb-2")
            ui.label(
                "Remove the folder only (connectors return to the main grid), "
                "or delete the folder and all connectors inside it."
            ).classes("text-sm secondary-text mb-4")
            with ui.column().classes("w-full gap-2"):
                outline_button(
                    "Delete folder only, keep connectors",
                    lambda: keep_connectors(dialog),
                    extra_classes="w-full",
                )
                destructive_button(
                    "Delete folder and all connectors inside",
                    lambda: delete_all(dialog),
                    icon="delete",
                    extra_classes="w-full",
                )
            with ui.row().classes("w-full justify-end mt-3"):
                ui.button("Cancel", on_click=dialog.close).props("flat no-caps")
    dialog.open()


def _folder_members_enabled_state(
    member_ids: List[str], connectors: Dict[str, Connector]
) -> str:
    """Return 'all_on', 'all_off', or 'mixed' for connectors in a folder."""
    if not member_ids:
        return "all_off"
    n = len(member_ids)
    enabled_n = sum(
        1 for cid in member_ids if connectors.get(cid) and connectors[cid].enabled
    )
    if enabled_n == 0:
        return "all_off"
    if enabled_n == n:
        return "all_on"
    return "mixed"


def set_folder_connectors_enabled(folder_id: str, enabled: bool) -> None:
    """Enable or disable every connector listed in the folder layout."""
    try:
        mgr = connector_manager.get_manager()
        connectors = mgr.get_all_connectors()
        layout = _layout_now()
        member_ids = [
            cid for cid in connector_layout_store.list_folder_connector_ids(layout, folder_id) if cid in connectors
        ]
        spec = (layout.get("folders") or {}).get(folder_id) or {}
        title = str(spec.get("name") or "Folder")
        if not member_ids:
            notify(f"“{title}” has no connectors yet", type="info", source="connectors")
            return
        changed = mgr.set_connectors_enabled(member_ids, enabled)
        if changed:
            verb = "Turned on" if enabled else "Turned off"
            notify(f"{verb} {changed} connector{'s' if changed != 1 else ''} in “{title}”", type="success",
                   source="connectors")
        else:
            notify(f"All connectors in “{title}” were already {'on' if enabled else 'off'}", type="info",
                   source="connectors")
        refresh_connectors()
    except Exception as e:
        logger.error(f"Error setting folder connectors enabled: {e}", exc_info=True)
        notify("", type="error", source="connectors",
               title=f"Couldn't turn the folder's connectors {'on' if enabled else 'off'}",
               hint="Try again.", details=f"{type(e).__name__}: {e}")


def load_connectors():
    """Load and display connectors"""
    global connectors_container, connector_cards, folder_cards, connector_parent_folder, folder_tile_title_labels
    global _shown_unloaded

    if connectors_container is None:
        logger.error("Connectors container not initialized")
        return

    open_folder_ids = list(_folder_floaters.keys())
    _close_all_folder_floaters()
    connectors_container.clear()
    connector_cards.clear()
    folder_cards.clear()
    connector_parent_folder.clear()
    folder_tile_title_labels.clear()
    _folder_tile_refs.clear()
    _card_stats.clear()

    try:
        manager = connector_manager.get_manager()
        _shown_unloaded = not manager.connectors_loaded
        connectors = manager.get_all_connectors()

        raw_layout = connector_layout_store.load_layout()
        layout = _reconciled(raw_layout)

        if json.dumps(layout, sort_keys=True, default=str) != json.dumps(
            raw_layout, sort_keys=True, default=str
        ):
            connector_layout_store.save_layout(layout)

        def render_folder(folder_id: str, folder_spec: dict) -> None:
            name = str(folder_spec.get("name") or "Folder")
            member_ids = [
                cid
                for cid in folder_spec.get("connector_ids") or []
                if cid in connectors
            ]
            count = len(member_ids)
            n_on = sum(1 for cid in member_ids if connectors[cid].enabled)
            fold_state = _folder_members_enabled_state(member_ids, connectors)

            wrapper = ui.element("div").classes("cx-card cx-folder")
            wrapper.props(f'data-folder-id="{folder_id}"')
            folder_cards[folder_id] = wrapper
            wrapper.on("dragover", js_handler="(e) => { e.preventDefault(); e.currentTarget.classList.add('is-drop'); }")
            wrapper.on("dragleave", js_handler=(
                "(e) => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.classList.remove('is-drop'); }"))
            wrapper.on("drop", lambda _: _handle_drop_on_folder(folder_id),
                       js_handler="(e) => { e.preventDefault(); e.currentTarget.classList.remove('is-drop'); emit(); }")
            refs: Dict[str, Any] = {"members": {}}
            _folder_tile_refs[folder_id] = refs

            with wrapper:
                with ui.element("div").classes("cx-head"):
                    ui.html(
                        '<span class="cx-tile is-folder"><span class="cx-icon">folder</span></span>',
                        sanitize=False,
                    ).classes("contents")
                    with ui.element("div").classes("cx-title"):
                        title_lbl = ui.label(name).classes("cx-name")
                        folder_tile_title_labels[folder_id] = title_lbl
                        refs["desc"] = ui.label(_folder_tile_desc(count, n_on)).classes("cx-desc")
                    refs["switch"] = _folder_switch(folder_id, fold_state, bool(member_ids))

                members = ui.element("div").classes("cx-members")
                clickable(members, f"Open folder {name}").on("click", lambda f=folder_id: _open_folder_floating_window(f))
                tip(members, "Open folder")
                with members:
                    if not member_ids:
                        ui.label("Empty folder. Drag connectors here.").classes("cx-members-empty")
                    shown = member_ids[:_FOLDER_PREVIEW_LIMIT]
                    for cid in shown:
                        refs["members"][cid] = ui.html(
                            _member_preview_html(connectors[cid]), sanitize=False
                        ).classes("contents")
                    if count > len(shown):
                        ui.label(f"+ {count - len(shown)} more").classes("cx-member-more")

                with ui.element("div").classes("cx-foot"):
                    ui.html(
                        '<span class="cx-stat is-muted"><span class="cx-icon">drag_indicator</span>Drop connectors here</span>',
                        sanitize=False,
                    ).classes("contents")
                    ui.element("div").classes("cx-spacer")
                    ui.button(
                        "Open", icon="open_in_new", on_click=lambda f=folder_id: _open_folder_floating_window(f)
                    ).props("flat dense no-caps").classes("cx-open px-2")
                    with ui.button(icon="more_horiz").props("flat round dense size=sm").props(icon_label("More")):
                        with ui.menu().props("auto-close"):
                            ui.menu_item("Rename folder", on_click=lambda f=folder_id: show_rename_folder_dialog(f))
                            ui.menu_item("Export folder…", on_click=lambda f=folder_id: export_folder(f))
                            ui.menu_item("Delete folder…", on_click=lambda f=folder_id: show_delete_folder_dialog(f))

        global _no_match_label
        folder_specs_all = layout.get("folders") or {}
        _update_toolbar_counts(connectors, len(folder_specs_all))
        with connectors_container:
            if not connectors and _shown_unloaded:
                with ui.column().classes("cx-empty empty-state w-full"):
                    ui.html('<span class="cx-icon">hourglass_empty</span>', sanitize=False).classes("contents")
                    ui.label("Your connectors aren't loaded yet").classes("cx-empty-title")
                    ui.label(
                        "They show here as soon as Mycelian has read them. If this stays, check your "
                        "database in Settings → Database, then restart Mycelian."
                    ).classes("text-sm max-w-md")
                _no_match_label = None
            elif not connectors:
                with ui.column().classes("cx-empty empty-state w-full"):
                    ui.html('<span class="cx-icon">hub</span>', sanitize=False).classes("contents")
                    ui.label("No connectors yet").classes("cx-empty-title")
                    ui.label(
                        "A connector does something when something happens on stream: "
                        "thank a big cheer in chat, switch scenes on a raid, run a hotkey."
                    ).classes("text-sm max-w-md")
                    primary_button(
                        "Create your first connector", show_create_connector_dialog, icon="add"
                    ).classes("mt-2")
                _no_match_label = None
            else:
                if folder_specs_all:
                    root_drop = ui.element("div").classes("cx-root-drop")
                    root_drop.props('data-root-drop="1"')
                    root_drop.on("dragover", js_handler="(e) => e.preventDefault()")
                    root_drop.on("drop", lambda _: _handle_drop_on_root(),
                                 js_handler="(e) => { e.preventDefault(); emit(); }")
                    with root_drop:
                        ui.html(
                            '<span class="cx-icon">move_up</span><span>Drop here to take the connector out of its folder</span>',
                            sanitize=False,
                        ).classes("contents")

                with ui.element("div").classes("cx-grid"):
                    for item in layout.get("root_items") or []:
                        kind = item.get("kind")
                        iid = item.get("id")
                        if not kind or not iid:
                            continue
                        if kind == "connector":
                            if iid in connectors:
                                create_connector_card(iid, connectors[iid], None)
                        elif kind == "folder":
                            spec = folder_specs_all.get(iid)
                            if spec and isinstance(spec, dict):
                                render_folder(iid, spec)
                _no_match_label = ui.label("").classes("cx-empty hidden")

        folder_specs = layout.get("folders") or {}
        for fid in open_folder_ids:
            if fid in folder_specs:
                _open_folder_floating_window(fid)

    except Exception as e:
        logger.error(f"Error loading connectors: {e}", exc_info=True)
        with connectors_container:
            ui.label(f"Couldn't load the connectors: {e}").classes("cx-error")


_FOLDER_PREVIEW_LIMIT = 5
_CARD_ACTION_LIMIT = 3
_CARD_CONDITION_LIMIT = 2

_TRIGGER_BRAND = {
    "twitch_": "twitch",
    "youtube_": "youtube",
    "obs_": "obs",
    "discord_": "discord",
    "kick_": "kick",
}
_TRIGGER_ICONS = {
    TriggerType.DONATION: "volunteer_activism",
    TriggerType.TIMER: "timer",
    TriggerType.SCHEDULE: "event",
    TriggerType.HOTKEY: "keyboard",
    TriggerType.STREAMDECK: "grid_view",
    TriggerType.WEBHOOK: "webhook",
    TriggerType.ANY: "all_inclusive",
    TriggerType.GAME_UNLOCK: "military_tech",
    TriggerType.GAME_COMPLETED: "workspace_premium",
    TriggerType.GAME_STARTED: "sports_esports",
    TriggerType.GAME_MILESTONE: "flag",
    TriggerType.GAME_GOAL_PROGRESS: "outlined_flag",
    TriggerType.GAME_GOAL_COMPLETED: "flag_circle",
    TriggerType.HEART_RATE: "monitor_heart",
    TriggerType.DISCORD_MESSAGE: "forum",
    TriggerType.DISCORD_MEMBER_JOIN: "person_add",
    TriggerType.KICK_CHAT_MESSAGE: "chat",
    TriggerType.KICK_FOLLOW: "person_add",
    TriggerType.KICK_SUBSCRIPTION: "star",
    TriggerType.KICK_GIFT_SUBSCRIPTION: "card_giftcard",
    TriggerType.KICK_HOST: "groups",
    TriggerType.KICK_KICKS_GIFTED: "paid",
    TriggerType.KICK_STREAM_ONLINE: "sensors",
    TriggerType.KICK_STREAM_OFFLINE: "sensors_off",
    **{TriggerType(value): icon for value, icon in EXTRA_TRIGGER_ICONS.items()},
}
_ACTION_ICONS = {
    "template_control": "widgets",
    "websocket_emit": "settings_ethernet",
    "trigger_alert": "notifications_active",
    "send_chat_message": "chat",
    "send_announcement": "campaign",
    "display_banner": "featured_video",
    "add_greeting": "waving_hand",
    "update_greeting": "waving_hand",
    "send_greeting": "waving_hand",
    "api_call": "http",
    "write_file": "description",
    "execute_command": "terminal",
    "key_press": "keyboard",
    "audio_control": "volume_up",
    "game_hook": "sports_esports",
    "game_lookup": "emoji_events",
    "game_goal_update": "flag",
    "logic_if": "call_split",
    "logic_random": "casino",
    "wait_until": "hourglass_top",
    "set_variable": "data_object",
    "change_counter": "exposure_plus_1",
}
_ACTION_BRANDS = {"send_discord_message": "discord", "obs_control": "obs", "spotify_control": "spotify"}
_ACTION_BRANDS.update({t: "twitch" for t in (
    "twitch_shoutout", "twitch_raid", "twitch_stream_marker", "twitch_set_title", "twitch_stream_preset",
    "twitch_set_game", "twitch_snooze_ad",
    "twitch_start_poll", "twitch_end_poll", "twitch_start_prediction", "twitch_lock_prediction",
    "twitch_resolve_prediction", "twitch_cancel_prediction", "twitch_create_clip", "twitch_update_reward",
    "twitch_timeout_user", "twitch_ban_user", "twitch_unban_user", "twitch_delete_message",
    "twitch_run_ad", "twitch_chat_mode", "twitch_set_role",
)})


def _icon_html(name: str) -> str:
    return f'<span class="cx-icon">{name}</span>'


def _brand_html(key: str) -> str:
    svg = SERVICE_BRAND_SVG.get(key, "")
    return f'<span class="cx-brand is-{key}">{svg}</span>' if svg else ""


def _trigger_brand_key(trigger_type: Optional[TriggerType]) -> str:
    value = getattr(trigger_type, "value", "") or ""
    for prefix, key in _TRIGGER_BRAND.items():
        if value.startswith(prefix):
            return key
    return ""


def _trigger_glyph_html(trigger_type: Optional[TriggerType]) -> str:
    key = _trigger_brand_key(trigger_type)
    if key:
        return _brand_html(key) or _icon_html("bolt")
    return _icon_html(_TRIGGER_ICONS.get(trigger_type, "bolt"))


def _action_glyph_html(action) -> str:
    value = getattr(getattr(action, "action_type", None), "value", "") or ""
    brand = _ACTION_BRANDS.get(value)
    if brand:
        return _brand_html(brand) or _icon_html("play_arrow")
    if value == "audio_control" and getattr(action, "control_type", "") == "microphone":
        return _icon_html("mic")
    if value not in _ACTION_ICONS:
        # Newer actions: the editor's icon for them.
        from .connector_action_schemas import spec_for

        spec = spec_for(value)
        return _icon_html(spec.icon if spec and spec.icon else "play_arrow")
    return _icon_html(_ACTION_ICONS[value])


def _chip_html(kind: str, glyph: str, text: str) -> str:
    safe = html_lib.escape(text)
    return f'<span class="cx-chip is-{kind}" title="{safe}">{glyph}<span>{safe}</span></span>'


def _relative_time(ts: float, now: Optional[float] = None) -> str:
    """'just now', '5m ago', '3h ago', 'Yesterday', '4 days ago', then a date."""
    if not ts:
        return ""
    now = time.time() if now is None else now
    delta = max(0, now - ts)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    then = datetime.datetime.fromtimestamp(ts)
    today = datetime.datetime.fromtimestamp(now).date()
    if then.date() == today:
        return f"{int(delta // 3600)}h ago"
    days = (today - then.date()).days
    if days == 1:
        return "Yesterday"
    if days < 7:
        return f"{days} days ago"
    fmt = "%b %d" if then.year == today.year else "%b %d, %Y"
    return then.strftime(fmt).replace(" 0", " ")


def _connector_flow_html(connector: Connector) -> str:
    """When / If / Then rows for a card."""
    trigger = connector.trigger
    rows = []
    if trigger:
        rows.append(("When", _chip_html("trigger", _trigger_glyph_html(trigger.trigger_type),
                                        format_trigger_name(trigger.trigger_type))))
        conditions = list(trigger.conditions or [])
        if conditions:
            chips = "".join(
                _chip_html("cond", _icon_html("filter_alt"), _format_condition_for_card(c, trigger.trigger_type))
                for c in conditions[:_CARD_CONDITION_LIMIT]
            )
            if len(conditions) > _CARD_CONDITION_LIMIT:
                chips += f'<span class="cx-more">+{len(conditions) - _CARD_CONDITION_LIMIT} more</span>'
            rows.append(("If", chips))
    else:
        rows.append(("When", _chip_html("none", _icon_html("help_outline"), "No trigger")))
    actions = list(connector.actions or [])
    if actions:
        chips = "".join(
            _chip_html("action", _action_glyph_html(a), get_action_display_name(a))
            for a in actions[:_CARD_ACTION_LIMIT]
        )
        if len(actions) > _CARD_ACTION_LIMIT:
            chips += f'<span class="cx-more">+{len(actions) - _CARD_ACTION_LIMIT} more</span>'
    else:
        chips = _chip_html("none", _icon_html("help_outline"), "No actions")
    rows.append(("Then", chips))
    return "".join(
        f'<div class="cx-flow-row"><span class="cx-flow-key">{k}</span><div class="cx-flow-val">{v}</div></div>'
        for k, v in rows
    )


def _member_preview_html(c: Connector) -> str:
    trig = c.trigger.trigger_type if c.trigger else None
    icon_html = _trigger_glyph_html(trig) if trig else _icon_html("bolt")
    trig_text = format_trigger_name(trig) if trig else "No trigger"
    return (
        f'<div class="cx-member{"" if c.enabled else " is-off"}">'
        '<span class="cx-member-dot"></span>'
        f'<span class="cx-member-icon">{icon_html}</span>'
        f'<span class="cx-member-name">{html_lib.escape((c.name or "").strip() or "Untitled")}</span>'
        f'<span class="cx-member-trig">{html_lib.escape(trig_text)}</span></div>'
    )


def _card_error_html(connector_id: str) -> str:
    """A small red dot when the connector's last run (live or test) failed."""
    try:
        from ..connector_run_history import get_run_history

        err = get_run_history().last_error(connector_id)
    except Exception:
        err = None
    if not err:
        return ""
    when = _relative_time(float(err.get("at") or 0))
    text = "Last run failed" + (f" ({when})" if when else "") + f": {err.get('text') or 'it stopped with an error'}"
    safe = html_lib.escape(text, quote=True)
    return f'<span class="cx-err-dot" role="img" aria-label="{safe}" data-mtip="{safe}"></span>'


def _card_stat_html(connector: Connector) -> str:
    """Footer text of a card: how often and how recently it ran (red dot if the last run failed)."""
    return _card_error_html(str(getattr(connector, "connector_id", "") or "")) + _card_run_html(connector)


def _card_run_html(connector: Connector) -> str:
    count = int(getattr(connector, "trigger_count", 0) or 0)
    last = float(getattr(connector, "last_triggered", 0) or 0)
    if not count:
        return '<span class="cx-stat is-muted"><span class="cx-icon">schedule</span>Never run</span>'
    title = ""
    if last:
        full = datetime.datetime.fromtimestamp(last).strftime("%Y-%m-%d %H:%M")
        title = f' data-mtip="{html_lib.escape("Last run " + full, quote=True)}"'
    stat = (
        f'<span class="cx-stat"{title}><span class="cx-icon">bolt</span><b>{count}</b>'
        f' run{"s" if count != 1 else ""}'
    )
    when = _relative_time(last)
    if when:
        stat += f'&nbsp;·&nbsp;{html_lib.escape(when)}'
    return stat + "</span>"


def patch_connector_card_stats(connector_id: str) -> bool:
    """Refresh one card's run count / last run in place. False when the card isn't shown."""
    el = _card_stats.get(connector_id)
    if el is None or getattr(el, "is_deleted", False):
        return False
    try:
        connector = connector_manager.get_manager().get_connector(connector_id)
    except Exception:
        return False
    if connector is None:
        return False
    el.set_content(_card_stat_html(connector))
    return True


def show_move_to_folder_dialog(connector_id: str) -> None:
    """Keyboard-friendly alternative to dragging a card into or out of a folder."""
    layout = _layout_now()
    current = _folder_of(layout, connector_id)
    folders = layout.get("folders") or {}
    options: Dict[str, str] = {}
    if current is not None:
        options[""] = "Main grid (no folder)"
    for fid, spec in folders.items():
        if fid != current:
            options[fid] = str(spec.get("name") or "Folder")
    if not options:
        notify("There are no folders yet.", type="info", source="connectors",
               hint="Drag one connector onto another to make a folder.")
        return

    def apply(choice: Any, dialog: ui.dialog) -> None:
        dialog.close()
        lay = _layout_now()
        if choice:
            new_lay = connector_layout_store.move_connector_to_folder(lay, connector_id, str(choice))
            name = options.get(str(choice), "the folder")
        else:
            new_lay = connector_layout_store.move_connector_to_root(lay, connector_id)
            name = "the main grid"
        connector_layout_store.save_layout(new_lay)
        load_connectors()
        update_search_visibility()
        notify(f"Moved to “{name}”" if choice else "Moved to the main grid", type="success", source="connectors")

    global _move_dialog
    if _move_dialog is not None and not _move_dialog.is_deleted:
        _move_dialog.delete()  # don't keep every closed dialog around
    with ui.dialog() as dialog:
        _move_dialog = dialog
        with ui.card().classes("p-4 min-w-[20rem]"):
            ui.label("Move to folder").classes("text-lg font-semibold mb-2")
            sel = ui.select(options, value=next(iter(options))).props("outlined dense autofocus").classes("w-full mb-3")
            with ui.row().classes("w-full justify-end gap-2"):
                outline_button("Cancel", dialog.close)
                primary_button("Move", lambda: apply(sel.value, dialog))
    dialog.open()


def create_connector_card(
    connector_id: str, connector: Connector, folder_id: Optional[str] = None
):
    """Create a card display for a connector"""
    global connector_parent_folder

    card_element = (
        ui.element("div")
        .classes("cx-card" + ("" if connector.enabled else " is-off"))
        .props(f'data-connector-id="{connector_id}"')
    )
    if folder_id:
        card_element.props(f'data-folder-parent="{folder_id}"')
    connector_cards[connector_id] = card_element
    connector_parent_folder[connector_id] = folder_id

    card_element.props("draggable")
    card_element.on(
        "dragstart",
        lambda _: _set_drag_source(connector_id, folder_id),
    )
    card_element.on("dragend", lambda _: _clear_drag_source(),
                    js_handler=("(e) => { document.querySelectorAll('.is-drop-before, .is-drop-after, .is-drop-into')"
                                ".forEach((el) => el.classList.remove('is-drop-before', 'is-drop-after', 'is-drop-into'));"
                                " emit(); }"))
    card_element.on("dragover", js_handler=_CARD_DRAGOVER_JS)
    card_element.on("dragleave", js_handler=_CARD_DRAGLEAVE_JS)
    card_element.on("drop", lambda e, cid=connector_id: _handle_drop_on_card(cid, e.args), js_handler=_CARD_DROP_JS)

    trigger_type = connector.trigger.trigger_type if connector.trigger else None
    brand = _trigger_brand_key(trigger_type)

    with card_element:
        with ui.element("div").classes("cx-head"):
            ui.html(
                f'<span class="cx-tile{" is-" + brand if brand else ""}">{_trigger_glyph_html(trigger_type)}</span>',
                sanitize=False,
            ).classes("contents")
            with ui.element("div").classes("cx-title"):
                name = ui.label(connector.name or "Untitled").classes("cx-name")
                name.on("dblclick", lambda cid=connector_id: show_edit_connector_dialog(cid))
                if connector.description:
                    tip(ui.label(connector.description).classes("cx-desc"), connector.description)
                else:
                    ui.label("No description").classes("cx-desc is-empty")
            tip(ui.switch(
                value=connector.enabled,
                on_change=lambda e, cid=connector_id: toggle_connector(cid, e.value),
            ).props("dense color=positive").props(
                f"aria-label={json.dumps('Turn ' + (connector.name or 'this connector') + ' on or off')}"
            ), "Turn this connector on or off")

        ui.html(_connector_flow_html(connector), sanitize=False).classes("cx-flow")

        with ui.element("div").classes("cx-foot"):
            _card_stats[connector_id] = ui.html(_card_stat_html(connector), sanitize=False).classes("contents")
            ui.element("div").classes("cx-spacer")
            ui.button(
                icon="play_arrow", on_click=lambda cid=connector_id: test_connector(cid)
            ).props("flat round dense size=sm").props(icon_label("Test connector"))
            ui.button(
                icon="edit", on_click=lambda cid=connector_id: show_edit_connector_dialog(cid)
            ).props("flat round dense size=sm").props(icon_label("Edit connector"))
            with ui.button(icon="more_horiz").props("flat round dense size=sm").props(icon_label("More")):
                with ui.menu().props("auto-close"):
                    ui.menu_item("Duplicate", on_click=lambda cid=connector_id: duplicate_connector(cid))
                    ui.menu_item("Move to folder…", on_click=lambda cid=connector_id: show_move_to_folder_dialog(cid))
                    ui.menu_item("Export…", on_click=lambda cid=connector_id: export_connector(cid))
                    ui.menu_item("Delete…", on_click=lambda cid=connector_id: delete_connector(cid))


def format_trigger_name(trigger_type: TriggerType) -> str:
    """Trigger name as the connector editor shows it (the card icon carries the service)."""
    from .. import connector_variables

    info = connector_variables.trigger_info(trigger_type)
    if info and info.get("label"):
        return info["label"]
    return trigger_type.value.replace("_", " ").title()


def _catalog_label(catalog: List[Dict[str, Any]], op: str) -> str:
    entry = next((c for c in catalog if c.get("id") == op), None)
    return (entry or {}).get("label") or op.replace("_", " ")


def get_action_display_name(action) -> str:
    """Short card label for an action, using the editor's action names."""
    from .connector_action_schemas import spec_for

    try:
        action_type = action.action_type.value
        spec = spec_for(action_type)
        label = spec.label if spec else action_type.replace("_", " ").capitalize()
        if action_type == "send_chat_message":
            targets = getattr(action, "reply_targets", None) or ["twitch"]
            names = [{"twitch": "Twitch", "youtube": "YouTube", "kick": "Kick"}.get(t, str(t).title()) for t in targets]
            return f"{label} → {' + '.join(names)}"
        if action_type == "send_discord_message":
            channels = [c for c in (getattr(action, "channels", None) or []) if isinstance(c, dict)]
            if len(channels) == 1:
                return f"{label} → #{channels[0].get('channel_name') or channels[0].get('channel_id')}"
            return f"{label} → {len(channels)} channels"
        if action_type == "trigger_alert":
            from ..connector_actions import normalize_trigger_alert_type
            from ..connector_variables import ALERT_TYPES

            raw_type = str(getattr(action, "alert_type", "") or "")
            alert = dict(ALERT_TYPES).get(normalize_trigger_alert_type(raw_type), raw_type)
            return f"{label}: {alert}" if alert else label
        if action_type == "template_control":
            template = str(getattr(action, "template_name", "") or "")
            control = str(getattr(action, "control_action", "") or "")
            return f"{template.replace('_', ' ').title()} → {control.replace('_', ' ')}" if template and control else label
        if action_type == "display_banner" and getattr(action, "permanent", False):
            return f"{label} (until replaced)"
        if action_type == "obs_control":
            from ..obs_connector_catalog import OBS_CONNECTOR_CATALOG

            return _catalog_label(OBS_CONNECTOR_CATALOG, str(getattr(action, "operation", "") or ""))
        if action_type == "game_hook":
            from ..game_hooks.ff7_hook import FF7_CONNECTOR_CATALOG

            return f"FF7: {_catalog_label(FF7_CONNECTOR_CATALOG, str(getattr(action, 'operation', '') or ''))}"
        if action_type == "api_call":
            from urllib.parse import urlparse

            url = str(getattr(action, "url", "") or "")
            host = urlparse(url).netloc if url.startswith("http") else ""
            return f"{label} → {host}" if host else label
        if action_type == "write_file":
            name = str(getattr(action, "file_path", "") or "").replace("\\", "/").split("/")[-1]
            return f"{label}: {name}" if name else label
        if action_type == "key_press":
            if getattr(action, "input_type", "key") == "macro":
                return f"{label}: macro"
            keys = str(getattr(action, "key_sequence", "") or "").replace("_click", " click")
            return f"{label}: {keys}" if keys else label
        if action_type == "websocket_emit":
            event = str(getattr(action, "event_name", "") or "")
            return f"{label}: {event}" if event else label
        return label
    except Exception:
        return getattr(action, "name", "Unknown action")


def _unique_connector_name(base: str, taken: set) -> str:
    """Return a display name that is not already used, case-insensitively."""
    return copy_name(base, taken, "Connector")


def duplicate_connector(connector_id: str) -> None:
    """Save a new connector with the same trigger and actions."""
    try:
        manager = connector_manager.get_manager()
        existing = manager.get_connector(connector_id)
        if existing is None:
            notify("That connector no longer exists. The list was refreshed.", type="info", source="connectors")
            refresh_connectors()
            return
        data = manager._serialize_connector(existing)
        new_id = str(uuid.uuid4())
        data["connector_id"] = new_id
        data["name"] = _unique_connector_name(
            existing.name,
            {connector.name for connector in manager.get_all_connectors().values()},
        )
        data["created_at"] = time.time()
        data["last_triggered"] = 0
        data["trigger_count"] = 0
        # The copy starts switched off: the same hotkey, timer or schedule would
        # otherwise run twice the moment it is saved.
        data["enabled"] = False
        trigger = data.get("trigger")
        if isinstance(trigger, dict):
            trigger["trigger_id"] = str(uuid.uuid4())
            trigger["last_triggered"] = 0
            if "connector_id" in trigger:
                trigger["connector_id"] = new_id
            if "secret_key" in trigger:
                # Each webhook connector gets its own key.
                trigger["secret_key"] = _new_webhook_secret()
        for action in data.get("actions") or []:
            if isinstance(action, dict):
                action["action_id"] = str(uuid.uuid4())
        # A copy of a connector that turns itself off turns off itself, not the original.
        connector_share.relink(data, [{"connector_id": connector_id, "name": existing.name}], [new_id])
        cloned = manager._deserialize_connector(data)
        if cloned is None or not manager.add_connector(cloned):
            notify("", type="error", source="connectors", title="Couldn't duplicate the connector",
                   hint="Open the connector, save it once, then try again.")
            return
        load_connectors()
        update_search_visibility()
        if manager.last_save_ok:  # a failed save already showed its own error
            notify(f"Duplicated as “{data['name']}” (switched off)", type="success", source="connectors",
                   hint="Check its trigger, then turn it on.")
    except Exception as exc:
        logger.error("Error duplicating connector: %s", exc, exc_info=True)
        notify("", type="error", source="connectors", title="Couldn't duplicate the connector",
               hint="Try again.", details=f"{type(exc).__name__}: {exc}")


_CONDITION_SYMBOLS = {
    "equal": "=", "not_equal": "≠", "greater_than": ">", "greater_than_or_equal": "≥", "less_than": "<",
    "less_than_or_equal": "≤", "contains": "contains", "not_contains": "doesn't contain", "starts_with": "first word",
    "begins_with": "starts with", "ends_with": "ends with", "regex_match": "matches",
}


def _format_condition_for_card(condition, trigger_type: TriggerType) -> str:
    """Human-readable condition text for connector card chips."""
    from .. import connector_variables

    fields = connector_variables.CONDITION_FIELDS.get(getattr(trigger_type, "value", ""), []) or []
    field_label = next((f.get("label") for f in fields if f.get("key") == condition.field), None) or condition.field or ""
    op_key = getattr(condition.operator, "value", condition.operator)
    value = condition.value
    value_text = ("true" if value else "false") if isinstance(value, bool) else str(value)
    return f"{field_label} {_CONDITION_SYMBOLS.get(op_key, str(op_key).replace('_', ' '))} {value_text}"


_active_editor = None


def show_create_connector_dialog():
    """Open the connector editor for a new connector."""
    show_connector_dialog()


def show_edit_connector_dialog(connector_id: str):
    """Open the connector editor for an existing connector."""
    show_connector_dialog(connector_id)


def show_connector_dialog(connector_id: str = None):
    """Open the New/Edit connector editor (see ``connector_editor``)."""
    global _active_editor
    from .connector_editor import open_connector_editor

    if _active_editor is not None and _active_editor.dialog is not None:
        # Drop the previous editor's elements instead of keeping every closed dialog around.
        try:
            _active_editor.dialog.delete()
        except Exception:
            pass
    try:
        _active_editor = open_connector_editor(connector_id, on_saved=refresh_connectors, on_tested=_after_test)
    except Exception as exc:
        logger.error("Could not open the connector editor: %s", exc, exc_info=True)
        notify("", type="error", source="connectors", title="Couldn't open the connector editor",
               hint="Try again. If it keeps happening, restart Mycelian.", details=f"{type(exc).__name__}: {exc}")


def _new_webhook_secret() -> str:
    try:
        from .. import connector_variables

        return connector_variables.generate_webhook_secret()
    except Exception:
        import secrets

        return secrets.token_urlsafe(24)


def test_connector(connector_id: str):
    """Run a connector once with a sample event for its trigger."""
    from .connector_editor import run_connector_test

    run_connector_test(connector_id, on_done=_after_test)


def _after_test(connector_id: str) -> None:
    """A test (from a card or Save & test) finished: show its run on the card."""
    try:
        if not patch_connector_card_stats(connector_id):
            logger.debug("Card for %s not on screen after test", connector_id)
    except Exception:
        logger.debug("Could not refresh the card after a test", exc_info=True)


# -- live card updates -------------------------------------------------------------
# Connectors run on their own thread. Each run bumps a version in the run history;
# a light app timer (no UI slot, survives tab rebuilds) patches only the cards whose
# connector ran since the last tick.
_LIVE_INTERVAL_S = 1.5
_live_timer: Any = None
_live_version = 0
_shown_unloaded = False  # the tab was drawn before the connectors were loaded


def _start_live_card_updates() -> None:
    global _live_timer, _live_version
    if _live_timer is not None:
        return
    try:
        from ..connector_run_history import get_run_history
        from ..ui_timer import app_schedule

        _live_version = get_run_history().version
        _live_timer = app_schedule(_LIVE_INTERVAL_S, _poll_card_updates)
    except Exception:
        logger.debug("Live connector card updates unavailable", exc_info=True)


def _poll_card_updates() -> int:
    """Patch the footer of every card whose connector ran since the last tick. Returns how many."""
    global _live_version
    if _shown_unloaded and connectors_container is not None and not connectors_container.is_deleted \
            and connector_manager.get_manager().connectors_loaded:
        with connectors_container:
            refresh_connectors()
    if not _card_stats:
        return 0
    try:
        from ..connector_run_history import get_run_history

        _live_version, changed = get_run_history().changed_since(_live_version)
    except Exception:
        return 0
    patched = 0
    for cid in changed:
        try:
            if patch_connector_card_stats(cid):
                patched += 1
        except Exception:
            logger.debug("Couldn't patch card %s", cid, exc_info=True)
    return patched


# -- export / import ---------------------------------------------------------------


def export_connector(connector_id: str) -> None:
    from .connector_share_ui import export_connectors

    connector = connector_manager.get_manager().get_connector(connector_id)
    if connector is None:
        notify("That connector no longer exists. The list was refreshed.", type="info", source="connectors")
        refresh_connectors()
        return
    from nicegui import background_tasks

    background_tasks.create(export_connectors([connector_id], connector.name or "connector"),
                            name="connector-export")


def export_folder(folder_id: str) -> None:
    from nicegui import background_tasks

    from .connector_share_ui import export_connectors

    layout = _layout_now()
    spec = (layout.get("folders") or {}).get(folder_id) or {}
    ids = connector_layout_store.list_folder_connector_ids(layout, folder_id)
    if not ids:
        notify("This folder is empty.", type="info", source="connectors")
        return
    name = str(spec.get("name") or "Folder")
    background_tasks.create(export_connectors(ids, name, folder=name), name="connector-export")


def import_connectors_from_file() -> None:
    from .connector_share_ui import import_connectors

    def done(_new_ids: List[str]) -> None:
        refresh_connectors()

    import_connectors(done)




def toggle_connector(connector_id: str, enabled: bool):
    """Toggle a connector's enabled state"""
    try:
        manager = connector_manager.get_manager()
        connector = manager.get_connector(connector_id)
        if connector is None:
            notify("That connector no longer exists. The list was refreshed.", type="info", source="connectors")
            refresh_connectors()
            return
        # toggle_connector flips the stored state; only flip when it differs from the switch.
        success = connector.enabled == bool(enabled) or manager.toggle_connector(connector_id)

        if success:
            if manager.last_save_ok:  # a failed save already showed its own error
                state = "on" if connector.enabled else "off"
                notify(f"“{connector.name}” turned {state}", type="success", source="connectors")
        else:
            notify("", type="error", source="connectors",
                   title=f"Couldn't turn “{connector.name}” {'on' if enabled else 'off'}", hint="Try again.")
        if not (success and _patch_toggled_card(connector_id, connector, manager)):
            refresh_connectors()
    except Exception as e:
        logger.error(f"Error toggling connector: {e}", exc_info=True)
        notify("", type="error", source="connectors", title="Couldn't change the connector",
               hint="Try again.", details=f"{type(e).__name__}: {e}")
        refresh_connectors()


def _patch_toggled_card(connector_id: str, connector, manager) -> bool:
    """Update one top-level card after a toggle instead of rebuilding the whole grid.

    Cards inside a folder also update the folder's tile and open window (counts, the
    member preview and the folder switch), so open folder windows stay where they are.
    Returns False when a full refresh is still needed (the card is not on screen).
    """
    card = connector_cards.get(connector_id)
    folder_id = connector_parent_folder.get(connector_id)
    if card is not None and getattr(card, "is_deleted", False):
        card = None
    if card is None and not folder_id:
        # Not on screen as a card: a folder member whose window is closed is still fine.
        folder_id = _folder_of(connector_layout_store.load_layout(), connector_id)
        if not folder_id or folder_id not in _folder_tile_refs:
            return False
    if card is not None:
        if connector.enabled:
            card.classes(remove="is-off")
        else:
            card.classes(add="is-off")
    try:
        layout = connector_layout_store.load_layout()
        connectors = manager.get_all_connectors()
        if folder_id:
            _patch_folder_counts(folder_id, layout, connectors)
        _update_toolbar_counts(connectors, len(layout.get("folders") or {}))
    except Exception:
        logger.debug("Could not update connector counts", exc_info=True)
        return False
    update_search_visibility()
    return True


def _patch_folder_counts(folder_id: str, layout: Dict[str, Any], connectors: Dict[str, Connector]) -> None:
    spec = (layout.get("folders") or {}).get(folder_id) or {}
    member_ids = [cid for cid in spec.get("connector_ids") or [] if cid in connectors]
    n_on = sum(1 for cid in member_ids if connectors[cid].enabled)
    state = _folder_members_enabled_state(member_ids, connectors)
    refs = _folder_tile_refs.get(folder_id) or {}
    desc = refs.get("desc")
    if desc is not None and not desc.is_deleted:
        desc.set_text(_folder_tile_desc(len(member_ids), n_on))
    for cid, el in (refs.get("members") or {}).items():
        if cid in connectors and not el.is_deleted:
            el.set_content(_member_preview_html(connectors[cid]))
    _set_folder_switch(refs.get("switch"), state)
    st = _folder_floaters.get(folder_id) or {}
    fdesc = st.get("desc")
    if fdesc is not None and not fdesc.is_deleted:
        fdesc.set_text(_folder_float_desc(len(member_ids), n_on))
    _set_folder_switch(st.get("switch"), state)


def delete_connector(connector_id: str):
    """Delete a connector with confirmation"""

    def confirm_delete():
        try:
            manager = connector_manager.get_manager()
            existing = manager.get_connector(connector_id)
            name = existing.name if existing is not None else "connector"
            success = manager.remove_connector(connector_id)

            if success:
                if manager.last_save_ok:  # a failed save already showed its own error
                    notify(f"Deleted “{name}”", type="success", source="connectors")
                # Remove from card references before refreshing
                if connector_id in connector_cards:
                    del connector_cards[connector_id]
                refresh_connectors()
            elif existing is None:
                notify("That connector no longer exists. The list was refreshed.", type="info", source="connectors")
                refresh_connectors()
            else:
                notify("", type="error", source="connectors", title=f"Couldn't delete “{name}”", hint="Try again.")
        except Exception as e:
            logger.error(f"Error deleting connector: {e}", exc_info=True)
            notify("", type="error", source="connectors", title="Couldn't delete the connector",
                   hint="Try again.", details=f"{type(e).__name__}: {e}")

    try:
        existing = connector_manager.get_manager().get_connector(connector_id)
    except Exception:
        existing = None
    display_name = ((existing.name or "").strip() if existing is not None else "") or "this connector"
    quoted = f"“{display_name}”" if existing is not None and (existing.name or "").strip() else display_name

    from ..ui_dialog_layout import confirm_dialog

    confirm_dialog(
        f"Delete {quoted}?",
        "Its trigger, conditions and actions are removed. This can't be undone.",
        on_confirm=confirm_delete,
        confirm="Delete",
        danger=True,
    )




def refresh_connectors():
    """Refresh the connectors display without clearing the search query."""
    global connector_cards, folder_cards, connector_parent_folder, folder_tile_title_labels
    connector_cards.clear()
    folder_cards.clear()
    connector_parent_folder.clear()
    folder_tile_title_labels.clear()
    load_connectors()
    update_search_visibility()


def on_search_change(event):
    """Handle search input changes"""
    global current_search
    current_search = event.value.lower() if event.value else ""
    update_search_visibility()


def _status_ok(connector) -> bool:
    if current_status == "on":
        return bool(connector.enabled)
    if current_status == "off":
        return not connector.enabled
    return True


def update_search_visibility():
    """Show cards and folders that match the search text and the All / On / Off filter."""
    search_term = current_search.strip()
    filtering = bool(search_term) or current_status != "all"

    visible_count = 0
    manager = connector_manager.get_manager()
    total_connectors = len(manager.get_all_connectors())  # also the ones in closed folders
    layout = connector_layout_store.load_layout()

    def matches(conn) -> bool:
        return bool(conn) and _status_ok(conn) and (not search_term or search_term in _connector_search_blob(conn))

    for folder_id, folder_el in folder_cards.items():
        try:
            spec = (layout.get("folders") or {}).get(folder_id) or {}
            member_ids = list(spec.get("connector_ids") or [])
            fname = (spec.get("name") or "").lower()
            members = {cid: manager.get_connector(cid) for cid in member_ids}

            st = _folder_floaters.get(folder_id)
            shell = st.get("shell") if st else None
            floater_open = shell is not None and not shell.is_deleted

            name_hit = bool(search_term) and search_term in fname
            shown = {
                cid
                for cid, conn in members.items()
                if conn and (matches(conn) or (name_hit and _status_ok(conn)))
            }
            folder_visible = not filtering or bool(shown) or (name_hit and current_status == "all")

            if folder_visible:
                folder_el.classes(remove="hidden")
                visible_count += 1
            else:
                folder_el.classes(add="hidden")
            if floater_open:
                for cid in member_ids:
                    card_el = connector_cards.get(cid)
                    if not card_el:
                        continue
                    if not filtering or cid in shown:
                        card_el.classes(remove="hidden")
                    else:
                        card_el.classes(add="hidden")
        except Exception as e:
            logger.error(f"Error updating visibility for folder {folder_id}: {e}")
            folder_el.classes(remove="hidden")

    for connector_id, card_element in connector_cards.items():
        if connector_parent_folder.get(connector_id):
            continue
        try:
            connector = manager.get_connector(connector_id)
            if connector and matches(connector):
                card_element.classes(remove="hidden")
                visible_count += 1
            else:
                card_element.classes(add="hidden")
        except Exception as e:
            logger.error(f"Error updating visibility for connector {connector_id}: {e}")
            card_element.classes(remove="hidden")

    label = _no_match_label
    if label is not None and not label.is_deleted:
        if total_connectors and visible_count == 0 and filtering:
            if search_term:
                text = f"No connectors match “{search_term}”"
                if current_status != "all":
                    text += f" among the {current_status} ones"
            else:
                text = "No connectors are on." if current_status == "on" else "No connectors are off."
            label.set_text(text)
            label.classes(remove="hidden")
        else:
            label.classes(add="hidden")
