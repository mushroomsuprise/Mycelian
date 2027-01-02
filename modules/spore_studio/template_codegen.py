#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Compile a Spore Studio editor model into the (HTML, JSON) pair Mycelian
already understands.

The editor model is the source of truth while editing and is persisted as
``templates/_spore/{name}.spore.json``. From it we deterministically
derive:

- ``templates/{name}.html`` — Jinja-rendered overlay with a stable
  ``SPORE_STUDIO:auto-*`` block for generated bindings, a ``SPORE_STUDIO:user-*``
  block for hand-edited code that must survive future saves, and a small
  ``SPORE_STUDIO:dom-*`` block holding the absolute-positioned element tree.
- ``templates/template_configs/{name}.json`` — the flat ``elements`` array
  consumed by the renderer (separators per element ``category``, fields per
  element ``props`` plus the canvas size and template title).

The output is idempotent: running ``compile_model`` twice on an unchanged
model produces byte-identical files (modulo the user-block, which we only
read, never overwrite).
"""

from __future__ import annotations

import html
import json
import logging
import math
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..path_utils import get_template_path
from . import block_style, media_sound
from .bar_shapes import bar_shape, ring_thickness
from .behavior_blocks import binding_enabled, compile_bindings, element_scale, widget_scale
from .fonts_registry import (
    DEFAULT_FONTS_URL,
    exposed_element_font_family,
    font_css_family_name,
    is_font_filename,
    own_font_url,
    resolve_font_filename,
    template_font_url,
)
from .hype_cup_fields import HYPE_CUP_FIELDS, field_label, group_start
from .kit_blocks import KIT_FIELDS, KIT_LABELS, KIT_PROPS
from .overlay_recovery_inject import inject_overlay_recovery
from .setting_names import name_choices, setting_name
from .spore_data_codegen import (
    DESIGN_CANVAS_MIN_PX,
    TIMER_EXTRA_KEYS,
    TIMER_MODES,
    build_timer_connector_actions,
    clock_timezone,
    compile_spore_data_features,
    counter_format_config_id,
    counter_image_default_src_id,
    counter_image_range_max_id,
    counter_image_range_min_id,
    counter_image_range_src_id,
    progress_bar_max_config_id,
    progress_bar_max_kind_config_id,
    progressive_goal_state,
    inject_data_runtime_block,
    timer_config_ids,
    timer_extra_default,
    timer_format,
    timer_limit_seconds,
    timer_mode,
    timer_start_seconds,
)
from .stack_layout import (
    STACK_CSS,
    STACK_EXPORTED,
    STACK_PROPS,
    STACK_SCRIPT,
    bound_rule,
    child_slots,
    stack_attrs,
    stack_css,
    stack_direction,
    stack_space,
    uses_shrinking,
    uses_stacks,
)
from .timing import ANIM_TYPES, anim_chain_steps, effective_duration_seconds

logger = logging.getLogger(__name__)


_AUTO_BEGIN = "// SPORE_STUDIO:auto-begin"
_AUTO_END = "// SPORE_STUDIO:auto-end"
_USER_BEGIN = "// SPORE_STUDIO:user-begin"
_USER_END = "// SPORE_STUDIO:user-end"
_DOM_BEGIN = "<!-- SPORE_STUDIO:dom-begin -->"
_DOM_END = "<!-- SPORE_STUDIO:dom-end -->"
_STYLES_BEGIN = "<!-- SPORE_STUDIO:styles-begin -->"
_STYLES_END = "<!-- SPORE_STUDIO:styles-end -->"
_TEMPLATE_LOGGER_SCRIPT = (
    '<script src="/assets/default_assets/template_logger.js"></script>'
)
_MYCELIAN_LOG_INIT_RE = re.compile(
    r"[ \t]*<script>\s*MycelianLog\.init\(\s*\{\s*templateName:\s*"
    r"[^}]+\}\s*\)\s*;\s*</script>[ \t]*\n?",
    re.IGNORECASE,
)


def _replace_block(source: str, begin: str, end: str, replacement: str) -> str:
    """
    Replace the block between two markers (both kept) with ``replacement``.

    If the markers are missing the source is returned unchanged. Lines around
    the markers (including their indentation) are preserved.
    """
    pattern = re.compile(
        re.escape(begin) + r"[\s\S]*?" + re.escape(end),
        re.MULTILINE,
    )
    match = pattern.search(source)
    if not match:
        return source
    body = begin + "\n" + replacement.rstrip("\n") + "\n" + end
    return source[: match.start()] + body + source[match.end() :]


def _extract_block(source: str, begin: str, end: str) -> str:
    """Return the text between two markers (markers excluded), or '' if absent."""
    pattern = re.compile(
        re.escape(begin) + r"\n?([\s\S]*?)\n?" + re.escape(end),
        re.MULTILINE,
    )
    m = pattern.search(source)
    if not m:
        return ""
    return m.group(1)


def _slugify_id(value: str) -> str:
    """Reduce a string to characters legal in HTML ids (and JS variable names)."""
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or ""))
    return value.strip("_") or "el"


_JINJA_OPEN_RE = re.compile(r"\{(?=[{%#])")


def _attr_text(value: Any) -> str:
    """A fixed value for a double-quoted HTML attribute.

    The page is a Jinja template that the app renders, so ``{{`` or ``{%`` in a value (a hand-made
    model can hold anything) would run as template code. Browsers read ``&#123;`` as ``{``.
    """
    return _JINJA_OPEN_RE.sub("&#123;", html.escape(str(value), quote=True))


def _html_jinja_default(var_name: str, default: Any) -> str:
    """Jinja ``default`` expression safe to embed in a double-quoted HTML attribute."""
    if isinstance(default, bool):
        # A checkbox config value prints as True/False; the runtime and CSS read lowercase.
        literal = "true" if default else "false"
        return "{{ " + var_name + "|default(" + literal + ")|string|lower }}"
    elif isinstance(default, (int, float)) and not isinstance(default, bool):
        literal = str(default)
    else:
        escaped = str(default).replace("\\", "\\\\").replace("'", "\\'")
        literal = f"'{escaped}'"
    return "{{ " + var_name + "|default(" + literal + ") }}"


def _apply_counter_format_tokens(
    fmt: str,
    value: Any,
    min_bound: Any = None,
    max_bound: Any = None,
) -> str:
    """Substitute ``{value}``, ``{min}``, and ``{max}`` for counter HTML preview."""
    text = str(fmt or "{value}")
    text = text.replace("{value}", str(value))
    text = text.replace(
        "{min}", "" if min_bound is None else str(min_bound)
    )
    text = text.replace(
        "{max}", "" if max_bound is None else str(max_bound)
    )
    return text


# Archipelago feed block: (prop, Source Settings kind, default[, select options]). Every prop
# becomes a data-spore-ap-* attribute that archipelago_feed.js reads; the defaults match its
# DEFAULTS and the editor's DEFAULT_PROPS.archipelago_feed (tests compare them).
_AP_FIELDS: Tuple[Tuple[Any, ...], ...] = (
    ("ap_show_items", "checkbox", True),
    ("ap_show_self_items", "checkbox", True),
    ("ap_show_hints", "checkbox", True),
    ("ap_show_goals", "checkbox", True),
    ("ap_show_countdown", "checkbox", True),
    ("ap_show_chat", "checkbox", False),
    ("ap_show_joins", "checkbox", False),
    ("ap_show_server", "checkbox", False),
    ("ap_show_cheats", "checkbox", False),
    ("ap_only_mine", "checkbox", False),
    ("ap_min_class", "select", "all", ["all", "useful", "progression"]),
    ("ap_hide_traps", "checkbox", False),
    ("ap_line_format", "select", "client", ["client", "arrow", "receiver"]),
    ("ap_show_location", "checkbox", True),
    ("ap_show_time", "checkbox", False),
    ("ap_max_lines", "number", 10),
    ("ap_newest", "select", "bottom", ["bottom", "top"]),
    ("ap_line_lifetime_s", "number", 0),
    ("ap_animation", "select", "slide", ["none", "fade", "slide", "pop"]),
    ("ap_wrap", "checkbox", True),
    ("ap_row_padding", "number", 4),
    ("ap_row_gap", "number", 0),
    ("ap_row_radius", "number", 0),
    ("ap_row_background", "color", ""),
    ("ap_row_alt_background", "color", ""),
    ("ap_separator", "checkbox", True),
    ("ap_separator_color", "color", "#1b2a4a"),
    ("ap_separator_width", "number", 2),
    ("ap_text_effect", "select", "none", ["none", "shadow", "outline", "glow"]),
    ("ap_effect_color", "color", "#000000"),
    ("ap_self_color", "color", "#ee00ee"),
    ("ap_player_color", "color", "#fafad2"),
    ("ap_progression_color", "color", "#af99ef"),
    ("ap_useful_color", "color", "#6d8be8"),
    ("ap_filler_color", "color", "#00eeee"),
    ("ap_trap_color", "color", "#fa8072"),
    ("ap_location_color", "color", "#00ff7f"),
    ("ap_entrance_color", "color", "#6495ed"),
    ("ap_progression_bold", "checkbox", False),
)
# Editor-only: the "Look" picker fills other props; it never reaches the overlay.
_AP_EDITOR_ONLY = ("ap_preset",)


_NON_STYLE_PROP_KEYS = frozenset(
    {
        "text",
        "src",
        "autoplay",
        "loop",
        "muted",
        "visual_kind",
        "audio_src",
        "volume",
        "fade_in_ms",
        "fade_out_ms",
        "audio_volume",
        "audio_fade_in_ms",
        "audio_fade_out_ms",
        "track_color",
        "fill_color",
        "fill_animation_duration_ms",
        "fill_animation_easing",
        "near_goal_threshold",
        "near_goal_effect",
        "near_goal_pulse",
        "bar_shape",
        "text_underline",
        "text_strikethrough",
        "shape_kind",
        "gradient_kind",
        "color_stops",
        "angle",
        "orientation",
        "thickness",
        "speed",
        "direction",
        "gap",
        "format",
        "timezone",
        "timezone_offset_minutes",
        "timezone_name",
        "language",
        "until_time",
        "until_date",
        "stay_hours",
        "at_zero",
        "zero_text",
        "remember",
        "mode",
        "duration_seconds",
        "start_seconds",
        "limit_seconds",
        "auto_start",
        "max_items",
        "fill_last",
        "hide_idle",
        "skip_names",
        "skip_hidden",
        "no_names_text",
        "newest",
        "row_template",
        "row_gap",
        "source",
        "source_event",
        "text_field",
        "value_field",
        "add_animation",
        "remove_animation",
        "spin_ms",
        "easing",
        "pointer",
        "layout",
        "show_art",
        "show_title",
        "show_artist",
        "show_progress",
        "title_color",
        "artist_color",
        "bar_color",
        "foreground",
        "url",
        "scale",
        "refresh_seconds",
        "label",
        "icon",
        "value_color",
        "label_color",
        "alert_type",
        "row_lifetime_s",
        "row_background",
        "row_padding",
        "row_radius",
        "variance",
        "click_sound",
        "click_volume",
        "click_file",
        "show_result",
        "result_place",
        "result_font_size",
        "result_font_family",
        "result_color",
        "result_bold",
        "result_format",
        "result_hold_s",
        "display_mode",
        "show_timer",
        "show_timer_bar",
        "winner_color",
        "winner_mode",
        "autohide_seconds",
        "rotator_enabled",
        "rotator_seconds",
        "rotator_animation",
        "rotator_animation_ms",
        "show_counts",
        "show_percent",
        "style",
        "title",
        "show_keywords",
        "show_rank",
        "show_total",
        "foot_text",
        "bar_height",
        "bar_radius",
        "bar_color_2",
        "highlight_leader",
        # prediction widget settings (data attributes, not CSS)
        "show_points",
        "show_users",
        "show_ratio",
        "show_top",
        "locked_text",
        "won_text",
        "refund_text",
        "color_1",
        "color_2",
        "extra_colors",
        "animate_bars",
        "winner_effect",
        "dim_losers",
        "panel_shadow",
        "accent_color",
        "accent_background",
        "particle_count",
        "duration_s",
        "spread",
        "origin",
        "particle_size",
        "gravity",
        "colors",
        # subathon timer
        "subathon_label",
        "initial_s",
        "cap_s",
        "time_format",
        "ended_text",
        "show_added",
        "subathon_autostart",
        "label_size",
        # mini-games
        "mg_title",
        "show_board",
        "show_names",
        "track_color",
        "join_text",
        "value_format",
        "peg_color",
        # live chart / cam frame
        "chart_title",
        "chart_style",
        "show_minmax",
        "y_min",
        "y_max",
        "frame_width",
        "frame_radius",
        "frame_color",
        "react_color",
        "frame_style",
        "frame_label",
        "pulse_ms",
        # viewer queue / ad countdown
        "vq_title",
        "vq_rows",
        "show_notes",
        "hide_closed",
        "closed_text",
        "warn_format",
        "break_format",
        "show_bar",
        # Q&A card
        "qa_name_format",
        "qa_count_format",
        "show_count",
        "hide_empty",
        "empty_text",
        # song requests
        "sq_title",
        "sq_now_format",
        "sq_by_format",
        "sq_rows",
        # instant replay
        "replay_label",
        "replay_volume",
        "replay_muted",
        "playback_rate",
        "max_seconds",
        "video_fit",
        # shoutout card
        "so_title",
        "so_sub",
        "so_seconds",
        "show_clip",
        "clip_max_s",
        "clip_muted",
        # leaderboard / credits
        "lb_title",
        "metric",
        "period",
        "max_rows",
        "row_format",
        "value_format",
        "empty_text",
        "refresh_s",
        "first_color",
        "credits_title",
        "end_text",
        "scroll_speed",
        "loop",
        "show_amounts",
        "auto_start",
        "heading_color",
        "heading_size",
        # train meter
        "train_title",
        "window_s",
        "per_level",
        "hide_when_idle",
        "level_format",
        "count_format",
        "done_format",
        "bar_color",
        "track_color",
        "timer_color",
        # emote rain
        "emote_size",
        "per_message",
        "burst_count",
        "emote_duration_s",
        "max_on_screen",
        "motion",
        "burst_emotes",
        "rain_kick",
        "rain_7tv",
        "rain_bttv",
        "rain_ffz",
    }
) | frozenset(f[0] for f in _AP_FIELDS) | frozenset(_AP_EDITOR_ONLY) | frozenset(f[0] for f in HYPE_CUP_FIELDS) | KIT_PROPS | block_style.STYLE_PROPS | STACK_PROPS | media_sound.KEYS


def _font_family_bound(element: Any) -> bool:
    """True when the element's font follows its ``{eid}_font_family`` Source Settings field."""
    if not isinstance(element, dict) or element.get("legacy"):
        return False
    props = element.get("props") if isinstance(element.get("props"), dict) else {}
    if not str(props.get("font_family") or "").strip():
        return False
    if not _JINJA_IDENT_RE.match(_slugify_id(element.get("id"))):
        return False
    return _expose_field(element, "font_family")


def _result_font_bound(element: Dict[str, Any], props: Dict[str, Any]) -> bool:
    """Same as :func:`_font_family_bound` for the wheel's result label font."""
    if element.get("legacy") or not str(props.get("result_font_family") or "").strip():
        return False
    if not _JINJA_IDENT_RE.match(_slugify_id(element.get("id"))):
        return False
    return _expose_field(element, "result_font_family")


def _font_value_jinja(var_name: str, default: str) -> str:
    """Jinja expression for a font Source Settings value, safe inside CSS and attributes."""
    return (
        "(" + var_name + "|default(" + json.dumps(str(default), ensure_ascii=False) + "))"
        + '|string|replace(";", "")|replace("{", "")|replace("}", "")'
        + '|replace("\\"", "")|replace("\'", "")|replace("<", "")|replace(">", "")|trim'
    )


def _font_file_test(var_name: str) -> str:
    """Jinja test: the font value names a font file (served from default_assets/fonts)."""
    return var_name + '.lower().endswith((".ttf", ".otf", ".woff", ".woff2"))'


def _font_url_jinja(var_name: str) -> str:
    """The file's address: a font of the overlay's own is stored as one, any other by its file name."""
    return (
        '{{ "" if ' + var_name + '.startswith("/assets/") else "' + DEFAULT_FONTS_URL + '" }}'
        + "{{ " + var_name + " }}"
    )


def _font_url(filename: str) -> str:
    """:func:`_font_url_jinja` for a value that doesn't follow Source Settings."""
    return _attr_text(filename if own_font_url(filename) else DEFAULT_FONTS_URL + filename)


def _register_font_lookup(lookup: Dict[str, str], raw: str, family: str) -> None:
    """Alias raw prop values and resolved filenames to a CSS ``font-family`` name."""
    lookup[raw] = family
    resolved = resolve_font_filename(raw)
    if resolved:
        lookup[resolved] = family
        stem = os.path.splitext(resolved)[0]
        if stem:
            lookup[stem] = family


def _emit_result_font_face(
    lines: List[str],
    seen_static: Dict[str, str],
    el: Dict[str, Any],
    props: Dict[str, Any],
) -> None:
    """Register the wheel result font so the label can use a real family name."""
    raw = str(props.get("result_font_family") or "").strip()
    if not raw:
        return
    eid = _slugify_id(el.get("id"))
    if _result_font_bound(el, props):
        # The Source Settings value may be a font file or a system font name.
        fam = f"spore-el-{eid}-result"
        fvar = f"_spore_rff_{eid}"
        lines.append(
            "{% set " + fvar + " = "
            + _font_value_jinja(f"{eid}_result_font_family", resolve_font_filename(raw) or raw)
            + " %}{% if " + _font_file_test(fvar) + " %}"
            + f'@font-face {{ font-family: "{fam}"; '
            + f'src: url("{_font_url_jinja(fvar)}"); }}'
            + "{% endif %}"
        )
        return
    filename = own_font_url(raw) or resolve_font_filename(raw)
    if not filename:
        return
    if filename in seen_static:
        return
    fam = font_css_family_name(filename)
    seen_static[filename] = fam
    lines.append(
        f'@font-face {{ font-family: "{fam}"; '
        f'src: url("{_font_url(filename)}"); }}'
    )


def _compile_spore_font_css(
    elements: List[Dict[str, Any]],
) -> Tuple[str, Dict[str, str]]:
    """
    Emit ``@font-face`` rules and a lookup table for inline ``font-family`` values.

    Exposed fonts use a per-element family plus a Jinja variable for the file path.
    """
    lines: List[str] = []
    lookup: Dict[str, str] = {}
    seen_static: Dict[str, str] = {}

    for el in elements or []:
        if not isinstance(el, dict):
            continue
        props = el.get("props") or {}
        _emit_result_font_face(lines, seen_static, el, props)
        raw = str(props.get("font_family") or "").strip()
        if not raw:
            continue
        eid = _slugify_id(el.get("id"))

        if _font_family_bound(el):
            # Per element, never keyed by file: two elements sharing a font file must
            # each follow their own Source Settings value. The value may be a font file
            # (loaded with @font-face) or a system font name (used as is). Written as a
            # ``#eid`` rule; _css_kv leaves font-family out of the inline style.
            fam = exposed_element_font_family(eid)
            fvar = f"_spore_ff_{eid}"
            lines.append(
                "{% set " + fvar + " = "
                + _font_value_jinja(f"{eid}_font_family", resolve_font_filename(raw) or raw)
                + " %}{% if " + _font_file_test(fvar) + " %}"
                + f'@font-face {{ font-family: "{fam}"; '
                + f'src: url("{_font_url_jinja(fvar)}"); }}\n'
                + f'#{eid} {{ font-family: "{fam}"; }}'
                + "{% elif " + fvar + " %}"
                + f"#{eid} {{ font-family: {{{{ {fvar} }}}}; }}"
                + "{% endif %}"
            )
            continue

        filename = own_font_url(raw) or resolve_font_filename(raw)
        if not filename or filename in seen_static:
            if filename and filename in seen_static:
                _register_font_lookup(lookup, raw, seen_static[filename])
            continue
        fam = font_css_family_name(filename)
        seen_static[filename] = fam
        lines.append(
            f'@font-face {{ font-family: "{fam}"; '
            f'src: url("{_font_url(filename)}"); }}'
        )
        _register_font_lookup(lookup, raw, fam)

    return "\n".join(lines), lookup


_CSS_GRADIENT_RE = re.compile(r"^\s*(repeating-)?(linear|radial|conic)-gradient\(", re.I)
_CSS_URL_RE = re.compile(r"url\([^)]*\)", re.I)


def _is_css_gradient(value: Any) -> bool:
    """True for linear / radial / conic (repeating or not) gradient CSS text."""
    return bool(_CSS_GRADIENT_RE.match(str(value or "")))


def _fill_declarations(css_key: str, value: str, props: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Declarations for a fill colour prop (``background_color``) that may be a gradient.

    Solid colours stay ``background-color: <value>`` (unchanged output). A gradient
    becomes a ``background-image`` layer; when the element also has a raw ``background``
    with ``url()`` images, those images sit on top of the gradient.
    """
    if not _is_css_gradient(value):
        return [(css_key, value)]
    images = _CSS_URL_RE.findall(str(props.get("background") or ""))
    return [("background-image", ", ".join(images + [value]))]


# Generic style props exported to Source Settings as ``{eid}_{key}`` (see
# ``_derived_json_config``): key -> (CSS property, unit). Exposed ones are written as
# ``#eid`` rules in the head <style> block that read the config value (default = the
# editor value), so a Source Settings change applies, and the preview's style refresh
# picks it up live.
_EXPOSED_STYLE_PROPS: Dict[str, Tuple[str, str]] = {
    "color": ("color", ""),
    "background_color": ("background-color", ""),
    "border_color": ("border-color", ""),
    "font_weight": ("font-weight", ""),
    "font_style": ("font-style", ""),
    "text_align": ("text-align", ""),
    "text_decoration": ("text-decoration", ""),
    "opacity": ("opacity", ""),
    "font_size": ("font-size", "px"),
    "letter_spacing": ("letter-spacing", "px"),
    "line_height_px": ("line-height", "px"),
    "border_radius": ("border-radius", "px"),
    "border_width": ("border-width", "px"),
    "padding": ("padding", "px"),
    "object_fit": ("object-fit", ""),
    "object_position": ("object-position", ""),
}
# Colour props written as CSS custom properties the element's own styles read.
_EXPOSED_VAR_PROPS: Dict[str, str] = {
    "accent_color": "--spore-accent",
    "accent_background": "--spore-accent-bg",
}
_DECO_KEYS = ("text_underline", "text_strikethrough")
_JINJA_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _element_var(element: Dict[str, Any], key: str, default: str) -> str:
    """The template variable that holds an element's text or file.

    It is written into the page as code, so anything but a plain name is ignored: a downloaded
    template could put an expression there.
    """
    name = element.get(key)
    return name if isinstance(name, str) and _JINJA_IDENT_RE.fullmatch(name) else default


def _exposed_style_keys(element: Optional[Dict[str, Any]]) -> List[str]:
    """Style props of ``element`` that are bound to their Source Settings value."""
    if not isinstance(element, dict) or element.get("legacy"):
        return []
    eid = _slugify_id(element.get("id"))
    if not _JINJA_IDENT_RE.match(eid):
        return []
    props = element.get("props") if isinstance(element.get("props"), dict) else {}
    keys: List[str] = []
    for key in _EXPOSED_STYLE_PROPS:
        if props.get(key) in (None, "") or not _expose_field(element, key):
            continue
        # These two combine with other inline declarations; keep them inline.
        if key == "background_color" and props.get("background") not in (None, ""):
            continue
        if key == "text_decoration" and (props.get("text_underline") or props.get("text_strikethrough")):
            continue
        keys.append(key)
    return keys


def _deco_bound(element: Optional[Dict[str, Any]]) -> bool:
    """True when underline / strikethrough follow their Source Settings checkboxes."""
    if not isinstance(element, dict):
        return False
    props = element.get("props") if isinstance(element.get("props"), dict) else {}
    return any(props.get(k) is not None and _field_bound(element, k) for k in _DECO_KEYS)


def _exposed_var_keys(element: Optional[Dict[str, Any]]) -> List[str]:
    """Accent colour props of ``element`` bound to their Source Settings value."""
    if not isinstance(element, dict):
        return []
    props = element.get("props") if isinstance(element.get("props"), dict) else {}
    return [k for k in _EXPOSED_VAR_PROPS if props.get(k) not in (None, "") and _field_bound(element, k)]


def _style_jinja_value(var_name: str, default: Any) -> str:
    """Jinja expression for a config-driven CSS value (``;`` and braces stripped)."""
    if isinstance(default, (int, float)) and not isinstance(default, bool):
        literal = str(default)
    else:
        literal = json.dumps(str(default), ensure_ascii=False)
    return (
        "(" + var_name + "|default(" + literal + "))"
        + '|string|replace(";", "")|replace("{", "")|replace("}", "")'
    )


def _bound_css_value(element: Dict[str, Any], key: str, default: Any) -> str:
    """A value for a style sheet: the ``{eid}_{key}`` field when bound, else the checked literal."""
    if not _field_bound(element, key) or (element.get("props") or {}).get(key) in (None, ""):
        return str(default)
    return "{{ " + _style_jinja_value(f"{_slugify_id(element.get('id'))}_{key}", default) + " }}"


def _exposed_style_css(elements: Any) -> str:
    """``#eid { ... }`` rules for exposed style props, reading the template config."""
    rules: List[str] = []
    for element in elements or []:
        keys = _exposed_style_keys(element)
        var_keys = _exposed_var_keys(element)
        deco = _deco_bound(element)
        if not keys and not var_keys and not deco:
            continue
        eid = _slugify_id(element.get("id"))
        props = element.get("props") or {}
        decls: List[str] = []
        for key in var_keys:
            decls.append(
                f"{_EXPOSED_VAR_PROPS[key]}: {{{{ {_style_jinja_value(f'{eid}_{key}', props[key])} }}}}"
            )
        if deco:
            under = _bound_flag(element, "text_underline", bool(props.get("text_underline")))
            strike = _bound_flag(element, "text_strikethrough", bool(props.get("text_strikethrough")))
            decls.append(
                "{% if " + under + " or " + strike + " %}text-decoration-line:"
                + "{% if " + under + " %} underline{% endif %}"
                + "{% if " + strike + " %} line-through{% endif %}{% endif %}"
            )
        for key in keys:
            css_prop, unit = _EXPOSED_STYLE_PROPS[key]
            value = _style_jinja_value(f"{eid}_{key}", props[key])
            if key == "background_color":
                # A gradient is a background-image layer; a solid stays background-color.
                fill = f"_spore_fill_{eid}"
                decls.append(
                    "{% set " + fill + " = " + value + " %}"
                    + '{% if "gradient(" in ' + fill + " %}background-image: {{ " + fill + " }}"
                    + "{% else %}background-color: {{ " + fill + " }}{% endif %}"
                )
            else:
                decls.append(f"{css_prop}: {{{{ {value} }}}}{unit}")
        rules.append(f"#{eid} {{ " + "; ".join(decls) + "; }")
    return "\n".join(rules)


# Numeric props written with a ``px`` unit.
_PIXEL_PROP_KEYS = frozenset(
    {
        "font_size",
        "border_radius",
        "border_width",
        "padding",
        "margin",
        "letter_spacing",
        "line_height_px",
    }
)

# Element types whose ``border_width`` draws a plain border on the element itself.
# A progress bar draws its border on the track, and most widgets style their own;
# poll, prediction and stat card show a plain border width / colour like the editor.
_SOLID_BORDER_TYPES = frozenset(
    {
        "text",
        "counter",
        "data_display",
        "marquee",
        "clock",
        "timer",
        "shape",
        "gradient",
        "image",
        "video",
        "container",
        "poll",
        "prediction",
        "stat_card",
    }
)


# Props written to Source Settings (as ``{eid}_{key}``) for any element type that has
# them set; see ``_derived_json_config``.
_EXPORTED_ANY_TYPE_KEYS = frozenset(
    {
        "color",
        "background_color",
        "font_family",
        "track_color",
        "fill_color",
        "font_weight",
        "text_align",
        "font_style",
        "text_decoration",
        "font_size",
        "letter_spacing",
        "line_height_px",
        "border_radius",
        "border_width",
        "padding",
        "fill_animation_duration_ms",
        "near_goal_threshold",
        "opacity",
        "border_color",
        "accent_color",
        "accent_background",
        "text_underline",
        "text_strikethrough",
    }
) | frozenset(block_style.CONFIG_FIELDS)
# Type-specific Source Settings fields (besides _WIDGET_CONFIG_FIELDS).
_EXPORTED_TYPE_KEYS: Dict[str, Tuple[str, ...]] = {
    "text": ("text",),
    "marquee": ("text", "speed", "direction", "gap"),
    "counter": ("text", "speed", "direction", "gap"),
    "data_display": ("text", "speed", "direction", "gap"),
    "image": ("src",),
    "video": ("src", "audio_src", "autoplay", "loop", "muted", "visual_kind",
              "audio_volume", "audio_fade_in_ms", "audio_fade_out_ms", *media_sound.VIDEO_KEYS),
    "audio": ("src", "volume", "fade_in_ms", "fade_out_ms", *media_sound.AUDIO_KEYS),
    "progress_bar": ("max", "max_kind", "fill_animation_easing", "near_goal_effect", "thickness"),
    "timer": ("mode", "start_seconds", "limit_seconds", "format", "end_scene", "auto_start", *TIMER_EXTRA_KEYS),
    "clock": ("format", "timezone_name"),
    "shape": ("shape_kind",),
    "divider": ("orientation", "thickness"),
    "gradient": ("gradient_kind", "angle"),
    "container": STACK_EXPORTED,
}


# Text settings that change nothing on a block: its lines have a fixed weight or place, or scroll.
# The editor leaves them out and Source Settings doesn't list them; a saved value is still written.
_INERT_STYLE_KEYS: Dict[str, Tuple[str, ...]] = {
    "ad_countdown": ("font_weight",),
    "archipelago_feed": ("vertical_align",),
    "bar_race": ("vertical_align",),
    "cam_frame": ("font_weight", "text_underline", "text_strikethrough", "text_align", "vertical_align"),
    "credits": ("font_weight", "text_underline", "text_strikethrough", "vertical_align"),
    "emote_combo": ("color", "font_weight"),
    "live_chart": ("font_weight", "text_align", "vertical_align"),
    "marquee": ("text_align",),
    "prediction": ("font_weight",),
    "subathon_timer": ("font_weight",),
}


def exportable_prop_keys() -> Dict[str, List[str]]:
    """Per element type, the prop keys a "Show in Source Settings" chip can export.

    ``"*"`` lists the keys exported for every type. The editor hides the chip on any
    other key, because nothing would be written for it.
    """
    out: Dict[str, List[str]] = {"*": sorted(_EXPORTED_ANY_TYPE_KEYS)}
    for etype in sorted(set(_EXPORTED_TYPE_KEYS) | set(_WIDGET_CONFIG_FIELDS)):
        keys = set(_EXPORTED_TYPE_KEYS.get(etype, ()))
        keys.update(row[0] for row in _WIDGET_CONFIG_FIELDS.get(etype, []))
        out[etype] = sorted(keys)
    return out


def editor_style_rules() -> Dict[str, Any]:
    """How element props become CSS, so the editor canvas can draw what the overlay draws.

    ``exportable_keys`` tells the editor which props have a Source Settings field.
    """
    return {
        "non_style_keys": sorted(_NON_STYLE_PROP_KEYS),
        "pixel_keys": sorted(_PIXEL_PROP_KEYS),
        "solid_border_types": sorted(_SOLID_BORDER_TYPES),
        "exportable_keys": exportable_prop_keys(),
        "inert_keys": {etype: list(keys) for etype, keys in _INERT_STYLE_KEYS.items()},
    }


def _css_kv(
    props: Dict[str, Any],
    *,
    font_map: Optional[Dict[str, str]] = None,
    element: Optional[Dict[str, Any]] = None,
) -> List[Tuple[str, str]]:
    """
    Collapse the editor-model ``props`` block into a list of CSS declarations.

    Keys are interpreted lazily: pixel values use the ``_px`` suffix, colors
    and font properties pass through as raw strings. Unknown keys are emitted
    verbatim under their kebab-cased name. Returning a list of tuples (rather
    than a dict) keeps the order deterministic for snapshot stability.
    """
    out: List[Tuple[str, str]] = []
    if not isinstance(props, dict):
        return out

    pixel_keys = _PIXEL_PROP_KEYS
    raw_keys = {
        "color",
        "background",
        "background_color",
        "border_color",
        "font_family",
        "font_weight",
        "font_style",
        "text_align",
        "text_decoration",
        "opacity",
        "z_index",
    }

    deco_parts: List[str] = []
    # Bound underline / strikethrough are written by _exposed_style_css instead.
    if props.get("text_underline") and not _deco_bound(element):
        deco_parts.append("underline")
    if props.get("text_strikethrough") and not _deco_bound(element):
        deco_parts.append("line-through")
    if deco_parts:
        out.append(("text-decoration", " ".join(deco_parts)))

    # A gradient fill must come after a raw ``background`` shorthand, which would reset it.
    fill_after_background = (
        _is_css_gradient(props.get("background_color"))
        and props.get("background") not in (None, "")
    )
    deferred: List[Tuple[str, str]] = []
    bound = set(_exposed_style_keys(element)) if element is not None else set()
    if _font_family_bound(element):
        bound.add("font_family")  # a per-element #eid rule from _compile_spore_font_css

    for key, value in props.items():
        if key in _NON_STYLE_PROP_KEYS:
            continue
        if value in (None, ""):
            continue
        if key in bound:
            continue  # written by _exposed_style_css as a config-driven rule
        if key == "background_color":
            fill = _fill_declarations("background-color", str(value), props)
            if fill_after_background:
                deferred.extend(fill)
            else:
                out.extend(fill)
            continue
        if key == "vertical_align":
            # "start" is Top on a block that centers by itself; "top" keeps the block's own place.
            jc = {"start": "flex-start", "center": "center", "bottom": "flex-end"}.get(str(value).strip().lower())
            if jc:
                out.append(("display", "flex"))
                out.append(("flex-direction", "column"))
                out.append(("justify-content", jc))
            continue
        if key == "line_height_px":
            out.append(("line-height", f"{value}px"))
            continue
        css_key = key.replace("_", "-")
        if key in pixel_keys:
            out.append((css_key, f"{value}px"))
        elif key == "font_family":
            raw_ff = str(value).strip()
            fam = (font_map or {}).get(raw_ff)
            if not fam and font_map:
                resolved = resolve_font_filename(raw_ff)
                if resolved:
                    fam = font_map.get(resolved)
                if not fam:
                    stem = os.path.splitext(raw_ff)[0]
                    fam = font_map.get(stem)
            if fam:
                out.append(("font-family", fam))
            elif raw_ff:
                out.append(("font-family", raw_ff))
        elif key in raw_keys:
            out.append((css_key, str(value)))
        elif key == "text":
            continue
        elif key == "src":
            continue
        else:
            out.append((css_key, str(value)))
    out.extend(deferred)
    return out


_SHOW_BIND_ACTIONS = frozenset({"show", "show_for"})


def _binding_has_show_action(binding: Dict[str, Any]) -> bool:
    """True if the primary or any chained step uses ``show`` or ``show_for`` (rules turned off never show)."""
    if not isinstance(binding, dict) or not binding_enabled(binding):
        return False
    if binding.get("action") in _SHOW_BIND_ACTIONS:
        return True
    for row in binding.get("chain") or []:
        if isinstance(row, dict) and row.get("action") in _SHOW_BIND_ACTIONS:
            return True
    return False


def _element_start_hidden(element: Dict[str, Any]) -> bool:
    """
    Whether the element should be emitted with ``data-spore-hidden="true"``.

    If ``start_hidden`` is set on the element model, that explicit bool wins.
    Otherwise (missing or null = auto): hidden when an enabled rule shows it (a feed with a
    ``show`` / ``show_for`` action, or an old binding whose primary or chained action is one).
    """
    if element.get("start_hidden") is not None:
        return bool(element.get("start_hidden"))
    for binding in element.get("bindings") or []:
        if not isinstance(binding, dict):
            continue
        if _binding_has_show_action(binding):
            return True
    from .data_feed_registry import feed_shows_element

    return any(feed_shows_element(feed) for feed in element.get("data_feed") or [])


def _placement_base(
    parent_w: float,
    parent_h: float,
    child_w: float,
    child_h: float,
    anchor_h: str,
    anchor_v: str,
) -> Tuple[float, float]:
    """Pixel offset of child top-left for anchor presets inside a container."""
    ah = str(anchor_h or "left").strip().lower()
    av = str(anchor_v or "top").strip().lower()
    if ah == "center":
        bx = (parent_w - child_w) / 2.0
    elif ah == "right":
        bx = parent_w - child_w
    else:
        bx = 0.0
    if av == "center":
        by = (parent_h - child_h) / 2.0
    elif av == "bottom":
        by = parent_h - child_h
    else:
        by = 0.0
    return bx, by


def _container_inner_size(container: Dict[str, Any]) -> Tuple[float, float]:
    """The room a container has for its blocks.

    Only blocks made since ``border_inside`` was added draw their border inside W and H;
    older ones draw it around them. Same math as ``containerInnerSize`` in the editor.
    """
    size = container.get("size") or {}
    width = float(size.get("w") or 0)
    height = float(size.get("h") or 0)
    props = container.get("props") or {}
    if container.get("border_inside") is not True:
        return width, height
    if str(props.get("border_style") or "").strip().lower() in ("none", "hidden"):
        return width, height
    try:
        border = float(props.get("border_width") or 0)
    except (TypeError, ValueError):
        return width, height
    if not 0 < border < float("inf"):
        return width, height
    return max(0.0, width - border * 2), max(0.0, height - border * 2)


def _resolve_child_position(
    child: Dict[str, Any],
    parent: Optional[Dict[str, Any]],
) -> Tuple[int, int]:
    """Resolve left/top for a nested element (anchor + offset or legacy position)."""
    if parent is None:
        pos = child.get("position") or {}
        return int(pos.get("x", 0) or 0), int(pos.get("y", 0) or 0)
    placement = child.get("placement")
    if isinstance(placement, dict):
        csize = child.get("size") or {}
        pw, ph = _container_inner_size(parent)
        cw = float(csize.get("w") or 0)
        ch = float(csize.get("h") or 0)
        ah = str(placement.get("anchor_h") or "left")
        av = str(placement.get("anchor_v") or "top")
        bx, by = _placement_base(pw, ph, cw, ch, ah, av)
        try:
            ox = int(placement.get("offset_x", 0) or 0)
        except (TypeError, ValueError):
            ox = 0
        try:
            oy = int(placement.get("offset_y", 0) or 0)
        except (TypeError, ValueError):
            oy = 0
        return int(bx) + ox, int(by) + oy
    pos = child.get("position") or {}
    return int(pos.get("x", 0) or 0), int(pos.get("y", 0) or 0)


def _element_style(
    element: Dict[str, Any],
    *,
    parent: Optional[Dict[str, Any]] = None,
    font_map: Optional[Dict[str, str]] = None,
    slot: Optional[Tuple[int, int]] = None,
) -> str:
    """Compose the inline ``style`` attribute for a single absolute-positioned element."""
    x, y = _resolve_child_position(element, parent)
    size = element.get("size") or {}
    w = size.get("w")
    h = size.get("h")
    declarations: List[Tuple[str, str]] = [
        ("left", f"{x}px"),
        ("top", f"{y}px"),
    ]
    if w is not None:
        declarations.append(("width", f"{w}px"))
    if h is not None:
        declarations.append(("height", f"{h}px"))
    declarations.extend(
        _css_kv(element.get("props") or {}, font_map=font_map, element=element)
    )
    props = element.get("props") or {}
    etype = str(element.get("type") or "container").lower()
    if (
        etype in _SOLID_BORDER_TYPES
        and props.get("border_width") not in (None, "")
        and props.get("border_style") in (None, "")
    ):
        # Without a style a border width draws nothing; the editor shows it as solid.
        declarations.append(("border-style", "solid"))
    elif block_style.draws_new_border(element):
        declarations.append(("border-style", "solid"))
    if element.get("border_inside") is True:
        declarations.append(("box-sizing", "border-box"))
    var_bound = _exposed_var_keys(element)  # those go in a config-driven #eid rule
    if props.get("accent_color") not in (None, "") and "accent_color" not in var_bound:
        declarations.append(("--spore-accent", str(props["accent_color"])))
    if props.get("accent_background") not in (None, "") and "accent_background" not in var_bound:
        declarations.append(("--spore-accent-bg", str(props["accent_background"])))
    scale = widget_scale(element)
    if scale != 1.0:
        declarations.append(("--spore-k", f"{scale:.4f}".rstrip("0").rstrip(".")))
    declarations.extend(block_style.inline_declarations(element))
    # Last, so it wins: a container that arranges its blocks, and the blocks it arranges.
    declarations.extend(
        stack_css(element, parent, slot, _slugify_id(element.get("id")), lambda key: _field_bound(element, key))
    )
    return "; ".join(f"{k}: {v}" for k, v in declarations)


def _field_bound(element: Dict[str, Any], key: str) -> bool:
    """True when ``key`` is written to Source Settings and the markup should read it back."""
    if not isinstance(element, dict) or element.get("legacy"):
        return False
    if not _JINJA_IDENT_RE.match(_slugify_id(element.get("id"))):
        return False
    return _expose_field(element, key)


def _bound_value(element: Dict[str, Any], key: str, default: Any) -> str:
    """Attribute-safe markup for a value: the ``{eid}_{key}`` field when bound, else the literal."""
    if _field_bound(element, key):
        return _widget_jinja(_slugify_id(element.get("id")), key, default)
    if isinstance(default, bool):
        return "true" if default else "false"
    return _attr_text(str(default))


def _bound_flag(element: Dict[str, Any], key: str, default: bool) -> str:
    """Jinja condition for a checkbox: the ``{eid}_{key}`` field when bound, else a literal."""
    literal = "true" if default else "false"
    if _field_bound(element, key):
        return f"({_slugify_id(element.get('id'))}_{key}|default({literal}))"
    return literal


def _bound_attr_flag(element: Dict[str, Any], key: str, default: bool, attr: str) -> str:
    """A bare HTML attribute (``autoplay``, ``loop``...) present when the checkbox is on."""
    cond = _bound_flag(element, key, default)
    if cond in ("true", "false"):
        return f"{attr} " if default else ""
    return "{% if " + cond + " %}" + attr + " {% endif %}"


def _fmt_audio_data_attrs(vol: Any, fade_in_ms: Any, fade_out_ms: Any) -> str:
    """HTML data attributes consumed by boilerplate audio helpers."""
    try:
        if vol is None or vol == "":
            vol_s = "1"
        else:
            v = float(vol)
            v = max(0.0, min(1.0, v))
            vol_s = str(v)
    except (TypeError, ValueError):
        vol_s = "1"
    try:
        fin_i = max(0, int(float(fade_in_ms or 0)))
    except (TypeError, ValueError, OverflowError):
        fin_i = 0
    try:
        fout_i = max(0, int(float(fade_out_ms or 0)))
    except (TypeError, ValueError, OverflowError):
        fout_i = 0
    fin_s = str(fin_i)
    fout_s = str(fout_i)
    return (
        f'data-spore-audio-volume="{_attr_text(vol_s)}" '
        f'data-spore-audio-fade-in="{_attr_text(fin_s)}" '
        f'data-spore-audio-fade-out="{_attr_text(fout_s)}"'
    )


def _bound_audio_data_attrs(
    element: Dict[str, Any], vol_key: str, fade_in_key: str, fade_out_key: str
) -> str:
    """:func:`_fmt_audio_data_attrs`, reading each exposed value from Source Settings.

    The boilerplate audio helpers clamp volume to 0-1 and ignore bad fade values.
    """
    props = element.get("props") or {}
    attrs = _fmt_audio_data_attrs(
        props.get(vol_key, 1), props.get(fade_in_key, 0), props.get(fade_out_key, 0)
    )
    eid = _slugify_id(element.get("id"))
    for attr, key in (
        ("data-spore-audio-volume", vol_key),
        ("data-spore-audio-fade-in", fade_in_key),
        ("data-spore-audio-fade-out", fade_out_key),
    ):
        if not _field_bound(element, key):
            continue
        literal = re.search(attr + r'="([^"]*)"', attrs).group(1)
        number = float(literal) if attr.endswith("volume") else int(literal)
        attrs = attrs.replace(
            f'{attr}="{literal}"', f'{attr}="{_widget_jinja(eid, key, number)}"', 1
        )
    return attrs


def _fmt_anim_data_attrs(element: Dict[str, Any]) -> str:
    """HTML data attributes for sporeShow / sporeHide entrance and exit animations."""
    anims = element.get("animations")
    if not isinstance(anims, dict):
        anims = {}
    anim_in = str(anims.get("anim_in") or "none").strip()
    anim_out = str(anims.get("anim_out") or "none").strip()
    if anim_in not in ANIM_TYPES:
        anim_in = "none"
    if anim_out not in ANIM_TYPES:
        anim_out = "none"
    try:
        in_ms = max(0, int(float(anims.get("anim_in_ms", 300))))
    except (TypeError, ValueError, OverflowError):
        in_ms = 300
    try:
        out_ms = max(0, int(float(anims.get("anim_out_ms", 300))))
    except (TypeError, ValueError, OverflowError):
        out_ms = 300
    try:
        delay_ms = max(0, int(float(anims.get("anim_delay_ms", 0))))
    except (TypeError, ValueError, OverflowError):
        delay_ms = 0
    easing = str(anims.get("anim_easing") or "ease-out").strip() or "ease-out"
    chain = anim_chain_steps(anims)
    chain_attrs = ""
    if chain:
        try:
            gap_ms = max(0, int(float(anims.get("anim_chain_gap_ms", 2000))))
        except (TypeError, ValueError, OverflowError):
            gap_ms = 2000
        steps = ",".join(
            f"{s['effect']}:{s['ms']}" + (f":{s['side']}:{s['distance']}" if "distance" in s else "") for s in chain
        )
        chain_attrs = (
            f' data-spore-anim-chain="{steps}"'
            f' data-spore-anim-chain-loop="{"true" if anims.get("anim_chain_loop") else "false"}"'
            f' data-spore-anim-chain-gap-ms="{gap_ms}"'
        )
    return (
        f'data-spore-anim-in="{_attr_text(anim_in)}" '
        f'data-spore-anim-out="{_attr_text(anim_out)}" '
        f'data-spore-anim-in-ms="{in_ms}" '
        f'data-spore-anim-out-ms="{out_ms}" '
        f'data-spore-anim-delay-ms="{delay_ms}" '
        f'data-spore-anim-easing="{_attr_text(easing)}"'
        + chain_attrs
    )


_TEXT_LIKE_TYPES = frozenset({"text", "marquee", "counter", "data_display"})


def _effective_text_mode(element: Dict[str, Any]) -> str:
    """Counter and data display are their own types. Older text widgets still carry text_mode."""
    etype = str((element or {}).get("type") or "").lower()
    if etype == "counter":
        return "counter"
    if etype == "data_display":
        return "data_display"
    mode = str((element or {}).get("text_mode") or "static").strip().lower()
    if mode not in ("static", "counter", "data_display"):
        return "static"
    return mode


def _wants_scroll(element: Dict[str, Any]) -> bool:
    etype = str((element or {}).get("type") or "").lower()
    if etype == "marquee":
        return True
    if etype in ("counter", "data_display"):
        return bool(((element or {}).get("props") or {}).get("scroll"))
    return False


def _gradient_css(props: Dict[str, Any]) -> str:
    joined = _gradient_stops_css(props)
    kind = str(props.get("gradient_kind") or "linear").strip().lower()
    if kind == "radial":
        return f"radial-gradient(circle, {joined})"
    try:
        angle = int(float(props.get("angle", 90)))
    except (TypeError, ValueError, OverflowError):
        angle = 90
    return f"linear-gradient({angle}deg, {joined})"


def _gradient_stops_css(props: Dict[str, Any]) -> str:
    """The ``color pct%`` stop list of a gradient element."""
    stops_raw = props.get("color_stops")
    stops: List[Dict[str, Any]] = (
        [s for s in stops_raw if isinstance(s, dict)]
        if isinstance(stops_raw, list)
        else []
    )
    if not stops:
        stops = [{"color": "#a855f7", "stop": 0}, {"color": "#1e293b", "stop": 100}]
    parts: List[str] = []
    for stop in stops:
        color = str(stop.get("color") or "#000000")
        try:
            pct = int(float(stop.get("stop", 0)))
        except (TypeError, ValueError, OverflowError):
            pct = 0
        parts.append(f"{color} {pct}%")
    return ", ".join(parts)


def _counter_first_paint(element: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str]]]:
    """A counter's format and what its ``{value}``, ``{min}`` and ``{max}`` show at the start."""
    cfg = (
        element.get("counter")
        if isinstance(element.get("counter"), dict)
        else {}
    )
    fmt = str(cfg.get("format") or "{value}")
    init = cfg.get("initial_value", 0)
    max_bound = cfg.get("max")
    if cfg.get("progressive"):
        shown = progressive_goal_state(init, cfg.get("goals"), cfg.get("min"))
        if shown:
            init = shown["value"]
            max_bound = shown["active_goal"]

    number_format = block_style.number_format(element)

    def _shown(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, float) and v.is_integer():
            v = int(v)  # 75.0 reads as 75, like the overlay's own text
        return block_style.format_number(v, *number_format) if any(number_format) or number_format[0] == 0 else str(v)

    return fmt, [("{value}", _shown(init)), ("{min}", _shown(cfg.get("min"))), ("{max}", _shown(max_bound))]


def _text_element_markup(
    element: Dict[str, Any],
    eid: str,
    text_mode: str,
    props: Dict[str, Any],
) -> str:
    """Jinja for a text-like block's text when the page loads.

    A counter's or data display's Source Settings field holds its *format*, so printing that
    field would show the raw ``{value}/{max}`` until the overlay's script repaints it (for a
    saved counter, only once the database answers). Counters print the format with the start
    value filled in instead; data displays print their "no value yet" text.

    Typed text goes through the ``spore_text`` filter: simple formatting tags work, the rest shows
    as typed. The check keeps the page loading in a Mycelian that doesn't have the filter yet.
    """
    jinja_var, text_default = _text_element_display(element, eid, text_mode, props)
    fallback = json.dumps(text_default, ensure_ascii=False)
    if text_mode == "data_display":
        return f"{{{{ {fallback}|e }}}}"
    if text_mode == "counter":
        fmt, tokens = _counter_first_paint(element)
        expr = f"({jinja_var}|default({json.dumps(fmt, ensure_ascii=False)}))|string"
        for token, shown_text in tokens:
            expr += f"|replace({json.dumps(token)}, {json.dumps(shown_text, ensure_ascii=False)})"
        return f"{{{{ ({expr})|e }}}}"
    text = f"{jinja_var}|default({fallback})"
    return f'{{{{ {text}|spore_text if "spore_text" is filter else {text}|safe }}}}'


def _text_element_display(
    element: Dict[str, Any],
    eid: str,
    text_mode: str,
    props: Dict[str, Any],
) -> Tuple[str, str]:
    """Resolve Jinja variable and default inner text for text-like elements."""
    text_var = _element_var(element, "text_var", eid + "Text")
    text_default = str(props.get("text", ""))
    jinja_var = text_var
    if text_mode == "counter":
        fmt, tokens = _counter_first_paint(element)
        text_default = fmt
        for token, shown_text in tokens:
            text_default = text_default.replace(token, shown_text)
        jinja_var = counter_format_config_id(eid)
    elif text_mode == "data_display":
        cfg = (
            element.get("data_display")
            if isinstance(element.get("data_display"), dict)
            else {}
        )
        text_default = str(
            cfg.get("default_text") if cfg.get("default_text") is not None else "—"
        )
        jinja_var = counter_format_config_id(eid)
    return jinja_var, text_default


def _widget_jinja(eid: str, key: str, default: Any) -> str:
    """Jinja expression for a Source Settings field, safe to place in an attribute.

    Checkbox fields (a bool default, or the ``"true"`` / ``"false"`` strings from
    :func:`_on_attr`) are stored in the config as JSON booleans, which Jinja prints as
    ``True`` / ``False``; widget CSS matches ``[data-spore-...="false"]``, so they are
    lowercased.
    """
    expr = f"{eid}_{key}|default({json.dumps(default, ensure_ascii=False)})"
    if isinstance(default, bool) or default in ("true", "false"):
        expr += "|string|lower"
    return "{{ " + expr + " }}"


def _on_attr(props: Dict[str, Any], key: str, default: bool = True) -> str:
    """Serialize a widget boolean the way the overlay runtime reads it."""
    raw = props.get(key, default)
    if isinstance(raw, str):
        return "false" if raw.strip().lower() in ("false", "0", "no", "off") else "true"
    return "true" if bool(raw) else "false"


def _result_font_css_family(element: Dict[str, Any], props: Dict[str, Any]) -> str:
    """CSS font-family for the wheel result label, matching emitted @font-face names."""
    raw = str(props.get("result_font_family") or "Arial").strip() or "Arial"
    filename = own_font_url(raw) or resolve_font_filename(raw)
    if not filename:
        return raw
    if _result_font_bound(element, props):
        return f"spore-el-{_slugify_id(element.get('id'))}-result"
    return font_css_family_name(filename)


def _field_attrs(eid: str, props: Dict[str, Any], fields: Tuple[Tuple[Any, ...], ...]) -> str:
    """``data-spore-*`` attributes for a widget whose settings are a field table: one per prop,
    each a Source Settings value (``ap_max_lines`` -> ``data-spore-ap-max-lines``)."""
    attrs = []
    for key, kind, default, *opts in fields:
        if kind == "checkbox":
            value: Any = _on_attr(props, key, default)
        elif kind == "number":
            value = _num_or(props.get(key), default)
        else:
            raw = props.get(key)
            value = default if raw is None else str(raw)
            if opts and value not in opts[0]:
                value = default
        attrs.append(f'data-spore-{key.replace("_", "-")}="{_widget_jinja(eid, key, value)}"')
    return " ".join(attrs)


def _num_or(value: Any, default: float) -> Any:
    """Return ``value`` as a number, or ``default`` when it is blank or invalid."""
    try:
        if value in (None, ""):
            return default
        num = float(value)
    except (TypeError, ValueError):
        return default
    return int(num) if num == int(num) else num


# Who a Leaderboard or Credits block leaves out (spore_stats.py).
_SKIP_NAME_ATTRS: Dict[str, Tuple[str, Any]] = {"skip_names": ("skip-names", ""), "skip_hidden": ("skip-hidden", False)}


def _widget_extra_attrs(element: Dict[str, Any], eid: str, settings: Dict[str, Tuple[str, Any]]) -> str:
    """Attributes of settings a widget got later, and the end of its opening tag.

    *settings*: setting -> (attribute after ``data-spore-``, default). A widget that doesn't have the
    setting gets no attribute, so an overlay saved before compiles to the page it always was.
    """
    props = element.get("props") or {}
    out = []
    for key, (attr, default) in settings.items():
        if key not in props:
            continue
        value = props[key]
        if isinstance(default, bool):
            value = _on_attr(props, key, default)
        elif isinstance(default, (int, float)):
            value = _num_or(value, default)
        else:
            value = str(value if value is not None else default)
        out.append(f' data-spore-{attr}="{_widget_jinja(eid, key, value)}"')
    return "".join(out) + ">"


def _render_widget_element(
    element: Dict[str, Any],
    *,
    eid: str,
    etype: str,
    style: str,
    classes: str,
    hidden_attr: str,
    anim_attrs: str,
) -> Optional[str]:
    """HTML for list, wheel, now playing, QR, embed, and stat card. None if not a widget."""
    props = element.get("props") or {}
    open_tag = (
        f'<div id="{_attr_text(eid)}" class="{classes} spore-widget spore-{_attr_text(etype)}" '
        f'style="{_attr_text(style)}"{hidden_attr} '
        f"{anim_attrs} "
    )

    if etype == "list":
        # Rows come from the list's Data feed (generated overlays always set
        # __sporeFeedsCompiled), so the old source / event / alert-type attributes are gone.
        # Text / value field names are still read when a feed adds a row.
        return (
            open_tag
            + 'data-spore-type="list" '
            + f'data-spore-list-max="{_widget_jinja(eid, "max_items", int(_num_or(props.get("max_items"), 8) or 8))}" '
            + f'data-spore-list-newest="{_widget_jinja(eid, "newest", str(props.get("newest") or "top"))}" '
            + f'data-spore-list-template="{_widget_jinja(eid, "row_template", str(props.get("row_template") or "{username}"))}" '
            + f'data-spore-list-gap="{_widget_jinja(eid, "row_gap", int(_num_or(props.get("row_gap"), 4)))}" '
            + f'data-spore-list-text="{_widget_jinja(eid, "text_field", str(props.get("text_field") or "username"))}" '
            + f'data-spore-list-value="{_widget_jinja(eid, "value_field", str(props.get("value_field") or "value"))}" '
            + f'data-spore-list-add="{_widget_jinja(eid, "add_animation", str(props.get("add_animation") or "fade"))}" '
            + f'data-spore-list-remove="{_widget_jinja(eid, "remove_animation", str(props.get("remove_animation") or "fade"))}" '
            + f'data-spore-list-lifetime="{_widget_jinja(eid, "row_lifetime_s", _num_or(props.get("row_lifetime_s"), 0))}" '
            + f'data-spore-list-row-bg="{_widget_jinja(eid, "row_background", str(props.get("row_background") or ""))}" '
            + f'data-spore-list-row-pad="{_widget_jinja(eid, "row_padding", _num_or(props.get("row_padding"), 0))}" '
            + f'data-spore-list-row-radius="{_widget_jinja(eid, "row_radius", _num_or(props.get("row_radius"), 0))}"'
            + _widget_extra_attrs(element, eid, {"fill_last": ("list-fill", 0)})
            + '<div class="spore-list-rows"></div></div>'
        )

    if etype == "confetti":
        return (
            open_tag
            + 'data-spore-type="confetti" '
            + f'data-spore-confetti-count="{_widget_jinja(eid, "particle_count", _num_or(props.get("particle_count"), 150))}" '
            + f'data-spore-confetti-duration="{_widget_jinja(eid, "duration_s", _num_or(props.get("duration_s"), 5))}" '
            + f'data-spore-confetti-spread="{_widget_jinja(eid, "spread", _num_or(props.get("spread"), 70))}" '
            + f'data-spore-confetti-origin="{_widget_jinja(eid, "origin", str(props.get("origin") or "sides"))}" '
            + f'data-spore-confetti-size="{_widget_jinja(eid, "particle_size", _num_or(props.get("particle_size"), 10))}" '
            + f'data-spore-confetti-gravity="{_widget_jinja(eid, "gravity", _num_or(props.get("gravity"), 1))}" '
            + f'data-spore-confetti-colors="{_widget_jinja(eid, "colors", str(props.get("colors") or ""))}">'
            + '<canvas class="spore-confetti-canvas"></canvas></div>'
        )

    if etype == "subathon_timer":
        label = props.get("subathon_label")
        return (
            open_tag
            + 'data-spore-type="subathon_timer" '
            + f'data-spore-subathon-initial="{_widget_jinja(eid, "initial_s", _num_or(props.get("initial_s"), 3600))}" '
            + f'data-spore-subathon-cap="{_widget_jinja(eid, "cap_s", _num_or(props.get("cap_s"), 0))}" '
            + f'data-spore-subathon-format="{_widget_jinja(eid, "time_format", str(props.get("time_format") or "{h}:{mm}:{ss}"))}" '
            + f'data-spore-subathon-ended="{_widget_jinja(eid, "ended_text", str(props.get("ended_text") or "Subathon over!"))}" '
            + f'data-spore-subathon-flash="{_widget_jinja(eid, "show_added", _on_attr(props, "show_added", True))}" '
            + f'data-spore-subathon-autostart="{_widget_jinja(eid, "subathon_autostart", _on_attr(props, "subathon_autostart", False))}">'
            + f'<div class="spore-subathon-label">{_widget_jinja(eid, "subathon_label", str(label if label is not None else "Subathon"))}</div>'
            + '<div class="spore-subathon-time"></div><div class="spore-subathon-added"></div></div>'
        )

    if etype == "viewer_queue":
        title = props.get("vq_title")
        return (
            open_tag.replace('class="', 'class="is-closed ', 1)
            + 'data-spore-type="viewer_queue" '
            + f'data-spore-vq-title="{_widget_jinja(eid, "vq_title", str(title if title is not None else "Queue"))}" '
            + f'data-spore-vq-rows="{_widget_jinja(eid, "vq_rows", _num_or(props.get("vq_rows"), 8))}" '
            + f'data-spore-vq-notes="{_widget_jinja(eid, "show_notes", _on_attr(props, "show_notes", True))}" '
            + f'data-spore-vq-hide-closed="{_widget_jinja(eid, "hide_closed", _on_attr(props, "hide_closed", False))}" '
            + f'data-spore-vq-closed="{_widget_jinja(eid, "closed_text", str(props.get("closed_text") if props.get("closed_text") is not None else "The queue is closed"))}" '
            + f'data-spore-vq-empty="{_widget_jinja(eid, "empty_text", str(props.get("empty_text") if props.get("empty_text") is not None else "Type {command} to get in line"))}">'
            + '<div class="spore-vq-head"><span class="spore-vq-title"></span><span class="spore-vq-count"></span></div>'
            + '<div class="spore-vq-playing"></div><div class="spore-vq-list"></div><div class="spore-vq-foot"></div></div>'
        )

    if etype == "ad_countdown":
        return (
            open_tag.replace('class="', 'class="is-idle ', 1)
            + 'data-spore-type="ad_countdown" '
            + f'data-spore-ad-warn="{_widget_jinja(eid, "warn_format", str(props.get("warn_format") or "Ad break in {time}"))}" '
            + f'data-spore-ad-break="{_widget_jinja(eid, "break_format", str(props.get("break_format") or "Ads playing · back in {time}"))}" '
            + f'data-spore-ad-bar="{_widget_jinja(eid, "show_bar", _on_attr(props, "show_bar", True))}">'
            + '<div class="spore-ad-text"></div><div class="spore-ad-bar"><i></i></div></div>'
        )

    if etype == "live_chart":
        style = str(props.get("chart_style") or "area")
        return (
            open_tag
            + 'data-spore-type="live_chart" '
            + f'data-spore-chart-style="{_widget_jinja(eid, "chart_style", style if style in ("line", "area", "bars") else "area")}" '
            + f'data-spore-chart-window="{_widget_jinja(eid, "window_s", _num_or(props.get("window_s"), 300))}" '
            + f'data-spore-chart-format="{_widget_jinja(eid, "value_format", str(props.get("value_format") if props.get("value_format") is not None else "{value}"))}" '
            + f'data-spore-chart-minmax="{_widget_jinja(eid, "show_minmax", _on_attr(props, "show_minmax", True))}" '
            + f'data-spore-chart-ymin="{_widget_jinja(eid, "y_min", str(props.get("y_min") if props.get("y_min") is not None else ""))}" '
            + f'data-spore-chart-ymax="{_widget_jinja(eid, "y_max", str(props.get("y_max") if props.get("y_max") is not None else ""))}">'
            + '<div class="spore-chart-head">'
            + f'<span class="spore-chart-title">{_widget_jinja(eid, "chart_title", str(props.get("chart_title") or ""))}</span>'
            + '<span class="spore-chart-value"></span></div>'
            + '<svg class="spore-chart-svg" viewBox="0 0 100 40" preserveAspectRatio="none">'
            + '<path class="spore-chart-area" d=""></path><path class="spore-chart-line" d=""></path></svg>'
            + '<div class="spore-chart-foot"><span class="spore-chart-min"></span><span class="spore-chart-max"></span></div>'
            + "</div>"
        )

    if etype == "cam_frame":
        fstyle = str(props.get("frame_style") or "neon")
        ring = (
            f'--frame-w:{_widget_jinja(eid, "frame_width", _num_or(props.get("frame_width"), 8))}px;'
            f'--frame-radius:{_widget_jinja(eid, "frame_radius", _num_or(props.get("frame_radius"), 18))}px;'
            f'--frame-color:{_widget_jinja(eid, "frame_color", str(props.get("frame_color") or "#a855f7"))};'
            f'--frame-react:{_widget_jinja(eid, "react_color", str(props.get("react_color") or "#facc15"))};'
            f'--frame-pulse-ms:{_widget_jinja(eid, "pulse_ms", _num_or(props.get("pulse_ms"), 1200))}ms'
        )
        return (
            open_tag
            + 'data-spore-type="cam_frame" '
            + f'data-spore-frame-style="{_widget_jinja(eid, "frame_style", fstyle if fstyle in ("solid", "neon", "gradient") else "neon")}">'
            + f'<div class="spore-frame-ring" style="{ring}"></div>'
            + f'<div class="spore-frame-label">{_widget_jinja(eid, "frame_label", str(props.get("frame_label") or ""))}</div>'
            + "</div>"
        )

    if etype in ("trivia", "marble_race", "bar_race", "plinko"):
        head = ('<div class="spore-mg-head"><span class="spore-mg-title"></span><span class="spore-mg-sub"></span>'
                '<span class="spore-mg-left"></span></div><div class="spore-mg-timer"><i></i></div>')
        attrs = f'data-spore-mg-title="{_widget_jinja(eid, "mg_title", str(props.get("mg_title") or ""))}" '
        if etype == "trivia":
            attrs += f'data-spore-mg-board="{_widget_jinja(eid, "show_board", _on_attr(props, "show_board", True))}"'
            body = '<div class="spore-trivia-q"></div><div class="spore-trivia-choices"></div>'
        elif etype == "marble_race":
            attrs += (f'data-spore-marble-names="{_widget_jinja(eid, "show_names", _on_attr(props, "show_names", True))}" '
                      f'data-spore-marble-track="{_widget_jinja(eid, "track_color", str(props.get("track_color") or "rgba(255,255,255,0.14)"))}" '
                      f'data-spore-marble-join="{_widget_jinja(eid, "join_text", str(props.get("join_text") or "Type !join to enter"))}"')
            body = '<canvas class="spore-marble-canvas"></canvas>'
        elif etype == "plinko":
            attrs += (f'data-spore-plinko-names="{_widget_jinja(eid, "show_names", _on_attr(props, "show_names", True))}" '
                      f'data-spore-plinko-pegs="{_widget_jinja(eid, "peg_color", str(props.get("peg_color") or "rgba(255,255,255,0.55)"))}" '
                      f'data-spore-mg-board="{_widget_jinja(eid, "show_board", _on_attr(props, "show_board", True))}"')
            body = '<canvas class="spore-plinko-canvas"></canvas>'
        else:
            attrs += f'data-spore-bar-format="{_widget_jinja(eid, "value_format", str(props.get("value_format") or "{value}"))}"'
            body = '<div class="spore-bars"></div>'
        return (
            open_tag.replace('class="', 'class="is-hidden ', 1)
            + f'data-spore-type="{etype}" '
            + attrs
            + ">"
            + head
            + body
            + '<div class="spore-mg-foot"></div></div>'
        )

    if etype == "qa_card":
        return (
            open_tag.replace('class="', 'class="is-empty ', 1)
            + 'data-spore-type="qa_card" '
            + f'data-spore-qa-name-format="{_widget_jinja(eid, "qa_name_format", str(props.get("qa_name_format") if props.get("qa_name_format") is not None else "{username} asks"))}" '
            + f'data-spore-qa-count-format="{_widget_jinja(eid, "qa_count_format", str(props.get("qa_count_format") or "{queued} more waiting"))}" '
            + f'data-spore-qa-show-count="{_widget_jinja(eid, "show_count", _on_attr(props, "show_count", True))}" '
            + f'data-spore-qa-hide-empty="{_widget_jinja(eid, "hide_empty", _on_attr(props, "hide_empty", True))}" '
            + f'data-spore-qa-empty="{_widget_jinja(eid, "empty_text", str(props.get("empty_text") if props.get("empty_text") is not None else "Ask with !ask in chat"))}">'
            + '<div class="spore-qa-name"></div><div class="spore-qa-text"></div><div class="spore-qa-count"></div></div>'
        )

    if etype == "song_queue":
        title = props.get("sq_title")
        return (
            open_tag.replace('class="', 'class="is-empty ', 1)
            + 'data-spore-type="song_queue" '
            + f'data-spore-sq-title="{_widget_jinja(eid, "sq_title", str(title if title is not None else "Song requests"))}" '
            + f'data-spore-sq-now-format="{_widget_jinja(eid, "sq_now_format", str(props.get("sq_now_format") or "{title} · {artist}"))}" '
            + f'data-spore-sq-by-format="{_widget_jinja(eid, "sq_by_format", str(props.get("sq_by_format") if props.get("sq_by_format") is not None else "requested by {username}"))}" '
            + f'data-spore-sq-rows="{_widget_jinja(eid, "sq_rows", _num_or(props.get("sq_rows"), 3))}" '
            + f'data-spore-sq-hide-empty="{_widget_jinja(eid, "hide_empty", _on_attr(props, "hide_empty", False))}" '
            + f'data-spore-sq-empty="{_widget_jinja(eid, "empty_text", str(props.get("empty_text") if props.get("empty_text") is not None else "Request a song with !sr in chat"))}">'
            + '<div class="spore-sq-title"></div><div class="spore-sq-now"></div><div class="spore-sq-by"></div>'
            + '<div class="spore-sq-list"></div></div>'
        )

    if etype == "instant_replay":
        return (
            open_tag.replace('class="', 'class="is-hidden ', 1)
            + 'data-spore-type="instant_replay" '
            + f'data-spore-replay-label="{_widget_jinja(eid, "replay_label", str(props.get("replay_label") if props.get("replay_label") is not None else "Instant replay"))}" '
            + f'data-spore-replay-volume="{_widget_jinja(eid, "replay_volume", _num_or(props.get("replay_volume"), 100))}" '
            + f'data-spore-replay-muted="{_widget_jinja(eid, "replay_muted", _on_attr(props, "replay_muted", False))}" '
            + f'data-spore-replay-rate="{_widget_jinja(eid, "playback_rate", _num_or(props.get("playback_rate"), 1))}" '
            + f'data-spore-replay-max="{_widget_jinja(eid, "max_seconds", _num_or(props.get("max_seconds"), 0))}" '
            + f'data-spore-replay-fit="{_widget_jinja(eid, "video_fit", "contain" if props.get("video_fit") == "contain" else "cover")}">'
            + '<video class="spore-replay-video" playsinline preload="auto"></video><div class="spore-replay-label"></div></div>'
        )

    if etype == "shoutout_card":
        return (
            open_tag.replace('class="', 'class="is-hidden ', 1)
            + 'data-spore-type="shoutout_card" '
            + f'data-spore-so-title="{_widget_jinja(eid, "so_title", str(props.get("so_title") or "{username} is here!"))}" '
            + f'data-spore-so-sub="{_widget_jinja(eid, "so_sub", str(props.get("so_sub") if props.get("so_sub") is not None else "Last seen playing {game}"))}" '
            + f'data-spore-so-seconds="{_widget_jinja(eid, "so_seconds", _num_or(props.get("so_seconds"), 20))}" '
            + f'data-spore-so-clip="{_widget_jinja(eid, "show_clip", _on_attr(props, "show_clip", True))}" '
            + f'data-spore-so-clip-max="{_widget_jinja(eid, "clip_max_s", _num_or(props.get("clip_max_s"), 60))}" '
            + f'data-spore-so-muted="{_widget_jinja(eid, "clip_muted", _on_attr(props, "clip_muted", False))}">'
            + '<div class="spore-so-head"><img class="spore-so-avatar" alt="" style="visibility:hidden">'
            + '<div class="spore-so-text"><div class="spore-so-title"></div><div class="spore-so-sub"></div></div></div>'
            + '<div class="spore-so-clip"></div></div>'
        )

    if etype == "leaderboard":
        title = props.get("lb_title")
        return (
            open_tag
            + 'data-spore-type="leaderboard" '
            + f'data-spore-lb-metric="{_widget_jinja(eid, "metric", str(props.get("metric") or "bits"))}" '
            + f'data-spore-lb-period="{_widget_jinja(eid, "period", str(props.get("period") or "session"))}" '
            + f'data-spore-lb-rows="{_widget_jinja(eid, "max_rows", _num_or(props.get("max_rows"), 5))}" '
            + f'data-spore-lb-row-format="{_widget_jinja(eid, "row_format", str(props.get("row_format") or "{rank}. {username}"))}" '
            + f'data-spore-lb-value-format="{_widget_jinja(eid, "value_format", str(props.get("value_format") or "{value}"))}" '
            + f'data-spore-lb-empty="{_widget_jinja(eid, "empty_text", str(props.get("empty_text") or "No one yet"))}" '
            + f'data-spore-lb-refresh="{_widget_jinja(eid, "refresh_s", _num_or(props.get("refresh_s"), 30))}" '
            + f'data-spore-lb-first="{_widget_jinja(eid, "first_color", str(props.get("first_color") or "#facc15"))}"'
            + _widget_extra_attrs(element, eid, _SKIP_NAME_ATTRS)
            + f'<div class="spore-lb-title">{_widget_jinja(eid, "lb_title", str(title if title is not None else "Top cheerers"))}</div>'
            + '<div class="spore-lb-rows"></div></div>'
        )

    if etype == "credits":
        return (
            open_tag
            + 'data-spore-type="credits" '
            + f'data-spore-credits-period="{_widget_jinja(eid, "period", str(props.get("period") or "session"))}" '
            + f'data-spore-credits-title="{_widget_jinja(eid, "credits_title", str(props.get("credits_title") if props.get("credits_title") is not None else "Thanks for watching!"))}" '
            + f'data-spore-credits-end="{_widget_jinja(eid, "end_text", str(props.get("end_text") if props.get("end_text") is not None else "See you next stream!"))}" '
            + f'data-spore-credits-speed="{_widget_jinja(eid, "scroll_speed", _num_or(props.get("scroll_speed"), 60))}" '
            + f'data-spore-credits-loop="{_widget_jinja(eid, "loop", _on_attr(props, "loop", False))}" '
            + f'data-spore-credits-amounts="{_widget_jinja(eid, "show_amounts", _on_attr(props, "show_amounts", True))}" '
            + f'data-spore-credits-autostart="{_widget_jinja(eid, "auto_start", _on_attr(props, "auto_start", True))}" '
            + f'data-spore-credits-heading-color="{_widget_jinja(eid, "heading_color", str(props.get("heading_color") or "#c4b5fd"))}" '
            + f'data-spore-credits-heading-size="{_widget_jinja(eid, "heading_size", _num_or(props.get("heading_size"), 30))}"'
            + _widget_extra_attrs(element, eid, {"no_names_text": ("credits-empty", ""), **_SKIP_NAME_ATTRS})
            + '<div class="spore-credits-reel"></div></div>'
        )

    if etype == "train_meter":
        title = props.get("train_title")
        return (
            open_tag
            + 'data-spore-type="train_meter" '
            + f'data-spore-train-window="{_widget_jinja(eid, "window_s", _num_or(props.get("window_s"), 60))}" '
            + f'data-spore-train-per-level="{_widget_jinja(eid, "per_level", _num_or(props.get("per_level"), 5))}" '
            + f'data-spore-train-hide-idle="{_widget_jinja(eid, "hide_when_idle", _on_attr(props, "hide_when_idle", True))}" '
            + f'data-spore-train-level-format="{_widget_jinja(eid, "level_format", str(props.get("level_format") or "Level {level}"))}" '
            + f'data-spore-train-count-format="{_widget_jinja(eid, "count_format", str(props.get("count_format") or "{progress} / {goal}"))}" '
            + f'data-spore-train-done-format="{_widget_jinja(eid, "done_format", str(props.get("done_format") or "Level {level} reached!"))}">'
            + '<div class="spore-train-head">'
            + f'<span class="spore-train-title">{_widget_jinja(eid, "train_title", str(title if title is not None else "Hype Train"))}</span>'
            + '<span class="spore-train-level"></span></div>'
            + f'<div class="spore-train-bar" style="background:{_widget_jinja(eid, "track_color", str(props.get("track_color") or "rgba(255,255,255,0.15)"))}">'
            + f'<div class="spore-train-fill" style="background:{_widget_jinja(eid, "bar_color", str(props.get("bar_color") or "#a855f7"))}"></div></div>'
            + '<div class="spore-train-foot"><span class="spore-train-count"></span><span class="spore-train-time"></span></div>'
            + '<div class="spore-train-timer">'
            + f'<div class="spore-train-timer-fill" style="background:{_widget_jinja(eid, "timer_color", str(props.get("timer_color") or "#f59e0b"))}"></div></div>'
            + "</div>"
        )

    if etype == "emote_rain":
        return (
            open_tag
            + 'data-spore-type="emote_rain" '
            + f'data-spore-emote-size="{_widget_jinja(eid, "emote_size", _num_or(props.get("emote_size"), 56))}" '
            + f'data-spore-emote-per-message="{_widget_jinja(eid, "per_message", _num_or(props.get("per_message"), 8))}" '
            + f'data-spore-emote-burst="{_widget_jinja(eid, "burst_count", _num_or(props.get("burst_count"), 30))}" '
            + f'data-spore-emote-duration="{_widget_jinja(eid, "emote_duration_s", _num_or(props.get("emote_duration_s"), 5))}" '
            + f'data-spore-emote-max="{_widget_jinja(eid, "max_on_screen", _num_or(props.get("max_on_screen"), 120))}" '
            + f'data-spore-emote-motion="{_widget_jinja(eid, "motion", str(props.get("motion") or "fall"))}" '
            + "".join(f'data-spore-emote-{service}="{_widget_jinja(eid, f"rain_{service}", _on_attr(props, f"rain_{service}", False))}" '
                      for service in ("kick", "7tv", "bttv", "ffz"))
            + f'data-spore-emote-list="{_widget_jinja(eid, "burst_emotes", str(props.get("burst_emotes") or "25"))}">'
            + "</div>"
        )

    if etype == "wheel":
        raw_segments = element.get("wheel_segments")
        segments: List[Dict[str, Any]] = []
        if isinstance(raw_segments, list):
            for row in raw_segments:
                if not isinstance(row, dict):
                    continue
                segment: Dict[str, Any] = {
                    "label": str(row.get("label") or ""),
                    "color": str(row.get("color") or "#a855f7"),
                }
                chance = _num_or(row.get("chance"), 1)
                if chance != 1:
                    segment["chance"] = min(1000, max(0.1, chance))
                segments.append(segment)
        if not segments:
            segments = [
                {"label": "One", "color": "#a855f7"},
                {"label": "Two", "color": "#22c55e"},
            ]
        seg_attr = _attr_text(json.dumps(segments))
        try:
            spin_ms = int(float(props.get("spin_ms", 4000)))
        except (TypeError, ValueError, OverflowError):
            spin_ms = 4000
        if _result_font_bound(element, props):
            # Follows Source Settings: the font file's @font-face family, or a system font.
            raw_rf = str(props.get("result_font_family") or "").strip()
            rf_var = f"_spore_rfa_{eid}"
            result_font = (
                "{% set " + rf_var + " = "
                + _font_value_jinja(f"{eid}_result_font_family", resolve_font_filename(raw_rf) or raw_rf)
                + " %}{% if " + _font_file_test(rf_var) + " %}spore-el-" + eid + "-result"
                + "{% else %}{{ " + rf_var + " }}{% endif %}"
            )
        else:
            result_font = _attr_text(_result_font_css_family(element, props))
        return (
            open_tag
            + 'data-spore-type="wheel" '
            + f'data-spore-wheel-ms="{_widget_jinja(eid, "spin_ms", spin_ms)}" '
            + f'data-spore-wheel-easing="{_widget_jinja(eid, "easing", str(props.get("easing") or "ease-out"))}" '
            + f'data-spore-wheel-pointer="{_widget_jinja(eid, "pointer", str(props.get("pointer") or "top"))}" '
            + f'data-spore-wheel-source="{_widget_jinja(eid, "source", str(props.get("source") or "static"))}" '
            + f'data-spore-wheel-variance="{_widget_jinja(eid, "variance", _on_attr(props, "variance", True))}" '
            + f'data-spore-wheel-click="{_widget_jinja(eid, "click_sound", _on_attr(props, "click_sound", True))}" '
            + f'data-spore-wheel-click-volume="{_widget_jinja(eid, "click_volume", _num_or(props.get("click_volume", 0.2), 0.2))}" '
            + f'data-spore-wheel-click-file="{_widget_jinja(eid, "click_file", str(props.get("click_file") or "click.mp3"))}" '
            + f'data-spore-wheel-result="{_widget_jinja(eid, "show_result", _on_attr(props, "show_result", True))}" '
            + f'data-spore-wheel-result-place="{_widget_jinja(eid, "result_place", str(props.get("result_place") or "bottom"))}" '
            + f'data-spore-wheel-result-size="{_widget_jinja(eid, "result_font_size", _num_or(props.get("result_font_size", 14), 14))}" '
            + f'data-spore-wheel-result-font="{result_font}" '
            + f'data-spore-wheel-result-color="{_widget_jinja(eid, "result_color", str(props.get("result_color") or "#ffffff"))}" '
            + f'data-spore-wheel-result-bold="{_widget_jinja(eid, "result_bold", _on_attr(props, "result_bold", False))}" '
            + f'data-spore-wheel-result-format="{_widget_jinja(eid, "result_format", str(props.get("result_format") or "{label}"))}" '
            + f'data-spore-wheel-result-hold="{_widget_jinja(eid, "result_hold_s", _num_or(props.get("result_hold_s", 0), 0))}" '
            + f'data-spore-wheel-segments="{seg_attr}">'
            + '<div class="spore-wheel-rotor"></div>'
            + '<div class="spore-wheel-pointer"></div>'
            + '<div class="spore-wheel-label"></div></div>'
        )

    if etype == "now_playing":
        def _flag(key: str, default: bool = True) -> str:
            raw = props.get(key, default)
            return "true" if bool(raw) else "false"

        return (
            open_tag
            + 'data-spore-type="now_playing" '
            + f'data-spore-np-layout="{_widget_jinja(eid, "layout", str(props.get("layout") or "row"))}" '
            + f'data-spore-np-art="{_widget_jinja(eid, "show_art", _flag("show_art"))}" '
            + f'data-spore-np-title="{_widget_jinja(eid, "show_title", _flag("show_title"))}" '
            + f'data-spore-np-artist="{_widget_jinja(eid, "show_artist", _flag("show_artist"))}" '
            + f'data-spore-np-progress="{_widget_jinja(eid, "show_progress", _flag("show_progress"))}" '
            + f'data-spore-np-title-color="{_widget_jinja(eid, "title_color", str(props.get("title_color") or "#ffffff"))}" '
            + f'data-spore-np-artist-color="{_widget_jinja(eid, "artist_color", str(props.get("artist_color") or "#94a3b8"))}" '
            + f'data-spore-np-bar="{_widget_jinja(eid, "bar_color", str(props.get("bar_color") or "#1db954"))}"'
            + _widget_extra_attrs(element, eid, {"hide_idle": ("np-hide-idle", False)})
            + '<img class="spore-np-art" alt="">'
            + '<div class="spore-np-meta">'
            + '<div class="spore-np-title">Not playing</div>'
            + '<div class="spore-np-artist"></div>'
            + '<div class="spore-np-bar"><div class="spore-np-fill"></div></div>'
            + "</div></div>"
        )

    if etype == "archipelago_feed":
        return (
            open_tag
            + 'data-spore-type="archipelago_feed" '
            + _field_attrs(eid, props, _AP_FIELDS)
            + '><div class="spore-ap-rows"></div></div>'
        )

    if etype == "hype_cup":
        # hype_cup.js fills the block (cup, marbles, names) when the overlay loads.
        return open_tag + 'data-spore-type="hype_cup" ' + _field_attrs(eid, props, HYPE_CUP_FIELDS) + "></div>"

    if etype in KIT_FIELDS:
        # kit/<type>.js fills the block when the overlay loads.
        return open_tag + f'data-spore-type="{etype}" data-spore-kit="{etype}" ' + _field_attrs(eid, props, KIT_FIELDS[etype]) + "></div>"

    if etype == "game_panel":
        keys = props.get("game_keys") or ""
        if isinstance(keys, (list, tuple)):
            keys = ",".join(str(k) for k in keys)
        return (
            open_tag
            + 'data-spore-type="game_panel" '
            + f'data-spore-game-source="{_widget_jinja(eid, "game_source", str(props.get("game_source") or "selected"))}" '
            + f'data-spore-game-keys="{_widget_jinja(eid, "game_keys", str(keys))}" '
            + f'data-spore-game-rotate-seconds="{_widget_jinja(eid, "rotate_seconds", _num_or(props.get("rotate_seconds"), 10))}" '
            + f'data-spore-game-rotate-anim="{_widget_jinja(eid, "rotate_animation", str(props.get("rotate_animation") or "fade"))}" '
            + f'data-spore-game-cover="{_widget_jinja(eid, "show_cover", _on_attr(props, "show_cover"))}" '
            + f'data-spore-game-trophies="{_widget_jinja(eid, "show_trophies", _on_attr(props, "show_trophies"))}" '
            + f'data-spore-game-goals="{_widget_jinja(eid, "show_goals", _on_attr(props, "show_goals"))}" '
            + f'data-spore-game-played="{_widget_jinja(eid, "show_last_played", _on_attr(props, "show_last_played"))}" '
            + f'data-spore-game-dots="{_widget_jinja(eid, "show_dots", _on_attr(props, "show_dots"))}" '
            + f'data-spore-game-auto="{_widget_jinja(eid, "auto_size", _on_attr(props, "auto_size"))}" '
            + f'data-spore-game-speedrun="{_widget_jinja(eid, "show_speedrun", _on_attr(props, "show_speedrun"))}" '
            + f'data-spore-game-max-goals="{_widget_jinja(eid, "max_goals", _num_or(props.get("max_goals"), 4))}" '
            + f'data-spore-game-title-color="{_widget_jinja(eid, "title_color", str(props.get("title_color") or "#ffffff"))}" '
            + f'data-spore-game-muted="{_widget_jinja(eid, "muted_color", str(props.get("muted_color") or "#94a3b8"))}" '
            + f'data-spore-game-bar="{_widget_jinja(eid, "bar_color", str(props.get("bar_color") or "#a855f7"))}" '
            + f'data-spore-game-goal-bar="{_widget_jinja(eid, "goal_bar_color", str(props.get("goal_bar_color") or "#38bdf8"))}" '
            + f'data-spore-game-done="{_widget_jinja(eid, "done_color", str(props.get("done_color") or "#22c55e"))}">'
            + '<div class="spore-gp-host"><div class="spore-gp-empty">Loading games…</div></div>'
            + "</div>"
        )

    if etype == "qr":
        return (
            open_tag
            + 'data-spore-type="qr" '
            + f'data-spore-qr-text="{_widget_jinja(eid, "text", str(props.get("text") or "https://"))}" '
            + f'data-spore-qr-fg="{_widget_jinja(eid, "foreground", str(props.get("foreground") or "#000000"))}" '
            + f'data-spore-qr-bg="{_widget_jinja(eid, "background_color", str(props.get("background_color") or "#ffffff"))}">'
            + '<div class="spore-qr-host"></div></div>'
        )

    if etype == "embed":
        try:
            scale = float(props.get("scale", 1))
        except (TypeError, ValueError):
            scale = 1.0
        try:
            refresh = int(float(props.get("refresh_seconds", 0)))
        except (TypeError, ValueError, OverflowError):
            refresh = 0
        return (
            open_tag
            + 'data-spore-type="embed" '
            + f'data-spore-embed-url="{_widget_jinja(eid, "url", str(props.get("url") or ""))}" '
            + f'data-spore-embed-scale="{_widget_jinja(eid, "scale", scale)}" '
            + f'data-spore-embed-refresh="{_widget_jinja(eid, "refresh_seconds", refresh)}">'
            + '<iframe class="spore-embed-frame" sandbox="allow-scripts allow-same-origin allow-popups" '
            + 'referrerpolicy="no-referrer"></iframe></div>'
        )

    if etype == "stat_card":
        return (
            open_tag
            + 'data-spore-type="stat_card" '
            + f'data-spore-stat-label="{_widget_jinja(eid, "label", str(props.get("label") or "Stat"))}" '
            + f'data-spore-stat-format="{_widget_jinja(eid, "format", str(props.get("format") or "{value}"))}" '
            + f'data-spore-stat-icon="{_widget_jinja(eid, "icon", str(props.get("icon") or ""))}" '
            + f'data-spore-stat-value-color="{_widget_jinja(eid, "value_color", str(props.get("value_color") or "#ffffff"))}" '
            + f'data-spore-stat-label-color="{_widget_jinja(eid, "label_color", str(props.get("label_color") or "#94a3b8"))}">'
            + '<div class="spore-stat-icon"></div>'
            + '<div class="spore-stat-copy"><div class="spore-stat-label"></div>'
            + '<div class="spore-stat-value">—</div></div></div>'
        )

    if etype == "poll":
        def _flag(key: str, default: bool) -> str:
            raw = props.get(key, default)
            if isinstance(raw, str):
                return "false" if raw.strip().lower() in ("false", "0", "no", "off") else "true"
            return "true" if bool(raw) else "false"

        return (
            open_tag
            + 'data-spore-type="poll" '
            + f'data-spore-poll-layout="{_widget_jinja(eid, "layout", str(props.get("layout") or "vertical"))}" '
            + f'data-spore-poll-display="{_widget_jinja(eid, "display_mode", str(props.get("display_mode") or "bars"))}" '
            + f'data-spore-poll-max="{_widget_jinja(eid, "max_items", _num_or(props.get("max_items"), 6))}" '
            + f'data-spore-poll-rotator="{_widget_jinja(eid, "rotator_enabled", _flag("rotator_enabled", False))}" '
            + f'data-spore-poll-rotator-seconds="{_widget_jinja(eid, "rotator_seconds", _num_or(props.get("rotator_seconds"), 5))}" '
            + f'data-spore-poll-rotator-anim="{_widget_jinja(eid, "rotator_animation", str(props.get("rotator_animation") or "slide horizontal"))}" '
            + f'data-spore-poll-rotator-anim-ms="{_widget_jinja(eid, "rotator_animation_ms", _num_or(props.get("rotator_animation_ms"), 400))}" '
            + f'data-spore-poll-timer="{_widget_jinja(eid, "show_timer", _flag("show_timer", True))}" '
            + f'data-spore-poll-timer-bar="{_widget_jinja(eid, "show_timer_bar", _flag("show_timer_bar", True))}" '
            + f'data-spore-poll-counts="{_widget_jinja(eid, "show_counts", _flag("show_counts", True))}" '
            + f'data-spore-poll-percent="{_widget_jinja(eid, "show_percent", _flag("show_percent", True))}" '
            + f'data-spore-poll-winner-mode="{_widget_jinja(eid, "winner_mode", str(props.get("winner_mode") or "highlight"))}" '
            + f'data-spore-poll-autohide="{_widget_jinja(eid, "autohide_seconds", _num_or(props.get("autohide_seconds"), 0))}" '
            + f'data-spore-poll-font-size="{_widget_jinja(eid, "font_size", _num_or(props.get("font_size"), 22))}" '
            + f'data-spore-poll-color="{_widget_jinja(eid, "color", str(props.get("color") or "#ffffff"))}" '
            + f'data-spore-poll-font="{_widget_jinja(eid, "font_family", str(props.get("font_family") or "Arial"))}" '
            + f'data-spore-poll-weight="{_widget_jinja(eid, "font_weight", str(props.get("font_weight") or "normal"))}" '
            + f'data-spore-poll-gap="{_widget_jinja(eid, "row_gap", _num_or(props.get("row_gap"), 8))}" '
            + f'data-spore-poll-bg="{_widget_jinja(eid, "background_color", str(props.get("background_color") if props.get("background_color") is not None else "rgba(15,23,42,0.85)"))}" '
            + f'data-spore-poll-bar="{_widget_jinja(eid, "bar_color", str(props.get("bar_color") or "#a855f7"))}" '
            + f'data-spore-poll-track="{_widget_jinja(eid, "track_color", str(props.get("track_color") or "rgba(255,255,255,0.15)"))}" '
            + f'data-spore-poll-winner="{_widget_jinja(eid, "winner_color", str(props.get("winner_color") or "#facc15"))}" '
            + f'data-spore-poll-style="{_widget_jinja(eid, "style", str(props.get("style") or "bars"))}" '
            + f'data-spore-poll-title="{_widget_jinja(eid, "title", str(props.get("title") or ""))}" '
            + f'data-spore-poll-keywords="{_widget_jinja(eid, "show_keywords", _flag("show_keywords", True))}" '
            + f'data-spore-poll-rank="{_widget_jinja(eid, "show_rank", _flag("show_rank", False))}" '
            + f'data-spore-poll-total="{_widget_jinja(eid, "show_total", _flag("show_total", True))}" '
            + f'data-spore-poll-foot-text="{_widget_jinja(eid, "foot_text", str(props.get("foot_text") or ""))}" '
            + f'data-spore-poll-bar-height="{_widget_jinja(eid, "bar_height", _num_or(props.get("bar_height"), 12))}" '
            + f'data-spore-poll-bar-radius="{_widget_jinja(eid, "bar_radius", _num_or(props.get("bar_radius"), 12))}" '
            + f'data-spore-poll-bar2="{_widget_jinja(eid, "bar_color_2", str(props.get("bar_color_2") or ""))}" '
            + f'data-spore-poll-leader="{_widget_jinja(eid, "highlight_leader", _flag("highlight_leader", True))}" '
            + f'data-spore-poll-animate="{_widget_jinja(eid, "animate_bars", _flag("animate_bars", True))}" '
            + f'data-spore-poll-winner-fx="{_widget_jinja(eid, "winner_effect", str(props.get("winner_effect") or "glow"))}" '
            + f'data-spore-poll-dim="{_widget_jinja(eid, "dim_losers", _flag("dim_losers", True))}" '
            + f'data-spore-poll-shadow="{_widget_jinja(eid, "panel_shadow", _flag("panel_shadow", True))}">'
            + '<div class="spore-poll-head" hidden><div class="spore-poll-title"></div><div class="spore-poll-chip" hidden></div></div>'
            + '<div class="spore-poll-timer" hidden>'
            + '<div class="spore-poll-timer-track"><div class="spore-poll-timer-fill"></div></div>'
            + "</div>"
            + '<div class="spore-poll-options"></div>'
            + '<div class="spore-poll-foot" hidden><span class="spore-poll-foot-text"></span><span class="spore-poll-total"></span></div>'
            + "</div>"
        )

    if etype == "prediction":
        def _pflag(key: str, default: bool) -> str:
            return _widget_jinja(eid, key, _on_attr(props, key, default))

        def _ptext(key: str, default: str) -> str:
            value = props.get(key)
            return _widget_jinja(eid, key, default if value is None else str(value))

        return (
            open_tag
            + 'data-spore-type="prediction" '
            + f'data-spore-pred-title="{_ptext("title", "")}" '
            + f'data-spore-pred-timer="{_pflag("show_timer", True)}" '
            + f'data-spore-pred-timer-bar="{_pflag("show_timer_bar", True)}" '
            + f'data-spore-pred-points="{_pflag("show_points", True)}" '
            + f'data-spore-pred-users="{_pflag("show_users", True)}" '
            + f'data-spore-pred-percent="{_pflag("show_percent", True)}" '
            + f'data-spore-pred-ratio="{_pflag("show_ratio", True)}" '
            + f'data-spore-pred-top="{_pflag("show_top", False)}" '
            + f'data-spore-pred-total="{_pflag("show_total", True)}" '
            + f'data-spore-pred-foot-text="{_ptext("foot_text", "")}" '
            + f'data-spore-pred-locked-text="{_ptext("locked_text", "Predictions locked")}" '
            + f'data-spore-pred-won-text="{_ptext("won_text", "{winner} won!")}" '
            + f'data-spore-pred-refund-text="{_ptext("refund_text", "Refunded")}" '
            + f'data-spore-pred-autohide="{_widget_jinja(eid, "autohide_seconds", _num_or(props.get("autohide_seconds"), 60))}" '
            + f'data-spore-pred-font-size="{_widget_jinja(eid, "font_size", _num_or(props.get("font_size"), 20))}" '
            + f'data-spore-pred-color="{_ptext("color", "#ffffff")}" '
            + f'data-spore-pred-font="{_ptext("font_family", "Arial")}" '
            + f'data-spore-pred-weight="{_ptext("font_weight", "normal")}" '
            + f'data-spore-pred-gap="{_widget_jinja(eid, "row_gap", _num_or(props.get("row_gap"), 10))}" '
            + f'data-spore-pred-bg="{_ptext("background_color", "rgba(15,23,42,0.85)")}" '
            + f'data-spore-pred-color-1="{_ptext("color_1", "#387aff")}" '
            + f'data-spore-pred-color-2="{_ptext("color_2", "#f5009b")}" '
            + f'data-spore-pred-extra-colors="{_ptext("extra_colors", "")}" '
            + f'data-spore-pred-track="{_ptext("track_color", "rgba(255,255,255,0.15)")}" '
            + f'data-spore-pred-winner="{_ptext("winner_color", "#facc15")}" '
            + f'data-spore-pred-bar-height="{_widget_jinja(eid, "bar_height", _num_or(props.get("bar_height"), 12))}" '
            + f'data-spore-pred-bar-radius="{_widget_jinja(eid, "bar_radius", _num_or(props.get("bar_radius"), 12))}" '
            + f'data-spore-pred-winner-fx="{_ptext("winner_effect", "glow")}" '
            + f'data-spore-pred-dim="{_pflag("dim_losers", True)}" '
            + f'data-spore-pred-animate="{_pflag("animate_bars", True)}" '
            + f'data-spore-pred-shadow="{_pflag("panel_shadow", True)}">'
            + '<div class="spore-pred-head" hidden><div class="spore-pred-title"></div><div class="spore-pred-chip" hidden></div></div>'
            + '<div class="spore-pred-timer" hidden><div class="spore-pred-timer-track"><div class="spore-pred-timer-fill"></div></div></div>'
            + '<div class="spore-pred-outcomes"></div>'
            + '<div class="spore-pred-foot" hidden><span class="spore-pred-foot-text"></span><span class="spore-pred-total"></span></div>'
            + "</div>"
        )

    return None


# An Image block with no file yet (``src=""``, which the counter-image runtime also sets)
# draws nothing, like the editor canvas, instead of the browser's broken-image frame. The
# animation runtime only ever clears inline visibility, so this rule keeps working after a
# show, and the image appears as soon as a file is set.
EMPTY_IMAGE_CSS = (
    'img.spore-element[data-spore-type="image"][src=""],\n'
    'img.spore-element[data-spore-type="image"]:not([src]) { visibility: hidden; }'
)


def _render_element(
    element: Dict[str, Any],
    *,
    children_inner_markup: str = "",
    parent: Optional[Dict[str, Any]] = None,
    font_map: Optional[Dict[str, str]] = None,
    slot: Optional[Tuple[int, int]] = None,
) -> str:
    """
    Render one editor element as the HTML snippet inserted into the DOM block.

    For ``container`` types, optional ``children_inner_markup`` is inserted
    verbatim before the closing ``</div>`` (typically leading with a newline
    when nesting children).

    Note: the snippet uses the renderer's existing ``{{ Identifier }}`` Jinja
    convention for the element's text/src so that values can be overridden via
    the JSON config without regenerating HTML — for example, ``ContainerWidth``
    in alerts.json drives the rendered element directly.
    """
    eid = _slugify_id(element.get("id"))
    etype = (element.get("type") or "container").lower()
    props = element.get("props") or {}
    style = _element_style(element, parent=parent, font_map=font_map, slot=slot)
    classes = "spore-element"
    hidden_attr = ' data-spore-hidden="true"' if _element_start_hidden(element) else ""
    hidden_attr += stack_attrs(element, parent)
    anim_attrs = _fmt_anim_data_attrs(element) + block_style.block_attrs(
        element, lambda key, value: _bound_value(element, key, value)
    )
    text_mode = _effective_text_mode(element)
    mode_attr = f' data-spore-text-mode="{_attr_text(text_mode)}"'
    scrolling = _wants_scroll(element)

    if etype in ("text", "counter", "data_display") and not scrolling:
        text_markup = _text_element_markup(element, eid, text_mode, props)
        return (
            f'<div id="{_attr_text(eid)}" class="{classes}" '
            f'style="{_attr_text(style)}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="{_attr_text(etype)}"{mode_attr}>'
            f"{text_markup}"
            f"</div>"
        )

    if etype == "image":
        src_var = _element_var(element, "src_var", eid + "Src")
        src_mode = str(element.get("src_mode") or "static").strip().lower()
        counter_attrs = ""
        jinja_src_var = src_var
        if src_mode == "from_counter":
            cs = (
                element.get("counter_src")
                if isinstance(element.get("counter_src"), dict)
                else {}
            )
            src_default = str(cs.get("default_src") or props.get("src") or "")
            cid = _slugify_id(str(cs.get("counter_id") or ""))
            jinja_src_var = counter_image_default_src_id(eid)
            counter_attrs = (
                f' data-spore-src-mode="counter" '
                f'data-spore-counter-id="{_attr_text(cid)}"'
            )
        else:
            src_default = props.get("src", "")
        return (
            f'<img id="{_attr_text(eid)}" class="{classes}" '
            f'style="{_attr_text(style)}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="image"{counter_attrs} '
            f'src="{{{{ {jinja_src_var}|default({json.dumps(src_default, ensure_ascii=False)}) }}}}" '
            f'alt="" />'
        )

    if etype == "video":
        src_var = _element_var(element, "src_var", eid + "Src")
        src_default = props.get("src", "")
        visual_kind = str(props.get("visual_kind") or "video").strip().lower()
        if visual_kind != "image":
            visual_kind = "video"
        # Same defaults as the Source Settings fields (_derived_json_config).
        autoplay = _bound_attr_flag(element, "autoplay", bool(props.get("autoplay", True)), "autoplay")
        loop = _bound_attr_flag(element, "loop", bool(props.get("loop", False)), "loop")
        muted = _bound_attr_flag(element, "muted", bool(props.get("muted", True)), "muted")
        own_sound = ""
        if media_sound.has_video_sound(element):
            own_sound = _bound_audio_data_attrs(element, *media_sound.VIDEO_KEYS) + " "

        audio_src_default = props.get("audio_src") or ""
        audio_src_var = _element_var(element, "audio_src_var", eid + "AudioSrc")
        audio_attrs = _bound_audio_data_attrs(
            element, "audio_volume", "audio_fade_in_ms", "audio_fade_out_ms"
        )
        img_inner = (
            f'<img class="spore-video-visual" '
            f'src="{{{{ {src_var}|default({json.dumps(src_default, ensure_ascii=False)}) }}}}" '
            f'alt="" />'
        )
        video_inner = (
            f'<video class="spore-video-visual" '
            f'data-spore-type="video" '
            f"{autoplay}{loop}{muted}{own_sound}playsinline>"
            f'<source src="{{{{ {src_var}|default({json.dumps(src_default, ensure_ascii=False)}) }}}}">'
            f"</video>"
        )
        if _field_bound(element, "visual_kind"):
            kind_expr = f'({eid}_visual_kind|default("{visual_kind}"))|string|lower|trim'
            inner = (
                "{% if " + kind_expr + ' == "image" %}' + img_inner
                + "{% else %}" + video_inner + "{% endif %}"
            )
            kind_attr = "{% if " + kind_expr + ' == "image" %}image{% else %}video{% endif %}'
        else:
            inner = img_inner if visual_kind == "image" else video_inner
            kind_attr = _attr_text(visual_kind)
        nested_audio = (
            f'<audio id="{_attr_text(eid)}_sporeAudio" '
            f'class="spore-element-nested-audio" preload="auto" {audio_attrs}>'
            f'<source src="{{{{ {audio_src_var}|default({json.dumps(audio_src_default, ensure_ascii=False)}) }}}}">'
            f"</audio>"
        )
        return (
            f'<div id="{_attr_text(eid)}" class="{classes}" '
            f'style="{_attr_text(style)}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="video" '
            f'data-spore-visual-kind="{kind_attr}">'
            f"{inner}{nested_audio}"
            f"</div>"
        )

    if etype == "audio":
        src_var = _element_var(element, "src_var", eid + "Src")
        src_default = props.get("src", "")
        audio_attrs = _bound_audio_data_attrs(element, "volume", "fade_in_ms", "fade_out_ms")
        # The overlay starts it (the browser's own autoplay knows no volume, fade or hidden block).
        by_itself = "".join(
            _bound_attr_flag(element, key, bool(props[key]), attr)
            for key, attr in (("autoplay", 'data-spore-audio-auto="true"'), ("loop", "loop"))
            if props.get(key) is not None
        )
        return (
            f'<audio id="{_attr_text(eid)}" class="{classes}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="audio" {by_itself}preload="auto" {audio_attrs}>'
            f'<source src="{{{{ {src_var}|default({json.dumps(src_default, ensure_ascii=False)}) }}}}">'
            f"</audio>"
        )

    if etype == "progress_bar":
        ps = (
            element.get("progress_source")
            if isinstance(element.get("progress_source"), dict)
            else {}
        )
        cid = _slugify_id(str(ps.get("counter_id") or ""))
        max_kind = str(ps.get("max_kind") or "fixed").strip().lower()
        if max_kind not in ("fixed", "counter"):
            max_kind = "fixed"
        max_counter_id = _slugify_id(str(ps.get("max_counter_id") or ""))
        try:
            br = int(float(props.get("border_radius", 8)))
        except (TypeError, ValueError, OverflowError):
            br = 8
        try:
            bw = int(float(props.get("border_width", 0)))
        except (TypeError, ValueError, OverflowError):
            bw = 0
        try:
            fad = int(float(props.get("fill_animation_duration_ms", 500)))
        except (TypeError, ValueError, OverflowError):
            fad = 500
        fe_default = str(props.get("fill_animation_easing") or "ease-out")
        track_default = str(props.get("track_color") or "#1e293b")
        fill_default = str(props.get("fill_color") or "#a855f7")
        bc_default = str(props.get("border_color") or "#000000")
        max_counter_attr = ""
        if max_kind == "counter" and max_counter_id:
            max_counter_attr = f' data-spore-max-counter-id="{_attr_text(max_counter_id)}"'
        track_border = (
            "border:"
            + str(bw)
            + "px solid {{ "
            + eid
            + "_border_color|default("
            + json.dumps(bc_default, ensure_ascii=False)
            + ") }};"
            if bw > 0
            else ""
        )
        if _field_bound(element, "border_width"):
            # A Source Settings width can turn the border on, so always write it.
            track_border = (
                "border:{{ " + _style_jinja_value(f"{eid}_border_width", bw) + " }}px solid {{ "
                + eid + "_border_color|default(" + json.dumps(bc_default, ensure_ascii=False) + ") }};"
            )
        radius_css = (
            "{{ " + _style_jinja_value(f"{eid}_border_radius", br) + " }}"
            if _field_bound(element, "border_radius")
            else str(br)
        )
        max_kind_attr = (
            _widget_jinja(eid, "max_kind", max_kind)
            if _field_bound(element, "max_kind")
            else _attr_text(max_kind)
        )
        near_goal_attrs = ""
        for ng_key, ng_attr, ng_default in (
            ("near_goal_threshold", "data-spore-near-goal-threshold", _num_or(props.get("near_goal_threshold"), 90)),
            ("near_goal_effect", "data-spore-near-goal-effect", str(props.get("near_goal_effect") or "none")),
        ):
            near_goal_attrs += f' {ng_attr}="{_bound_value(element, ng_key, ng_default)}"'
        track_bg = (
            "{{ " + eid + "_track_color|default(" + json.dumps(track_default, ensure_ascii=False) + ") }}"
        )
        fill_bg = (
            "{{ " + eid + "_fill_color|default(" + json.dumps(fill_default, ensure_ascii=False) + ") }}"
        )
        bar_text = bar_text_attr = ""
        if props.get("bar_text"):
            bar_text = '<div class="spore-progress-text"></div>'
            bar_text_attr = f' data-spore-bar-text="{_bound_value(element, "bar_text", str(props["bar_text"]))}"'
        fill_dur = (
            "{{ " + eid + "_fill_animation_duration_ms|default(" + str(fad) + ") }}"
        )
        fill_ease = (
            "{{ "
            + eid
            + "_fill_animation_easing|default("
            + json.dumps(fe_default, ensure_ascii=False)
            + ") }}"
        )
        shape = bar_shape(props)
        if shape:
            near_goal_attrs += f' data-spore-bar-shape="{shape}"'
            # The ring draws its own border: an inline one would be a square around it.
            thick = ring_thickness(props)
            width_css = (
                "{{ " + _style_jinja_value(f"{eid}_border_width", bw) + " }}"
                if _field_bound(element, "border_width")
                else str(bw)
            )
            track_border += (
                f"--spore-bar-thickness:{_bound_value(element, 'thickness', thick)}px;"
                f"--spore-bar-border:{width_css}px;--spore-bar-line:"
                "{{ " + eid + "_border_color|default(" + json.dumps(bc_default, ensure_ascii=False) + ") }};"
            )
        return (
            f'<div id="{_attr_text(eid)}" class="{classes} spore-progress-bar" '
            f'style="{_attr_text(style)}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="progress_bar" '
            f'data-spore-counter-id="{_attr_text(cid)}" '
            f'data-spore-max-kind="{max_kind_attr}"'
            f"{max_counter_attr}{near_goal_attrs}{bar_text_attr}>"
            f'<div class="spore-progress-track" style="background:{track_bg};'
            f'border-radius:{radius_css}px;overflow:hidden;{track_border}">'
            f'<div class="spore-progress-fill" style="width:0%;background:{fill_bg};'
            f'border-radius:{radius_css}px;transition:width {fill_dur}ms {fill_ease};">'
            f"</div></div>{bar_text}"
            f"</div>"
        )

    if etype == "shape":
        shape_kind = str(props.get("shape_kind") or "rectangle").strip().lower()
        if shape_kind not in ("rectangle", "ellipse"):
            shape_kind = "rectangle"
        shape_extra = ""
        br_s: Optional[int] = None
        if props.get("border_radius") not in (None, ""):
            try:
                br_s = int(float(props.get("border_radius")))
            except (TypeError, ValueError, OverflowError):
                br_s = None
        if shape_kind == "ellipse":
            shape_extra = "border-radius:50%;"
        elif br_s is not None:
            shape_extra = f"border-radius:{br_s}px;"
        kind_attr = _attr_text(shape_kind)
        radius_bound = br_s is not None and "border_radius" in _exposed_style_keys(element)
        if _field_bound(element, "shape_kind"):
            # Kind and radius follow Source Settings (an ellipse ignores the radius).
            kind_expr = f'({eid}_shape_kind|default("{shape_kind}"))|string|lower|trim'
            if radius_bound:
                rect_radius = "{{ " + _style_jinja_value(f"{eid}_border_radius", br_s) + " }}px"
            else:
                rect_radius = f"{_attr_text(br_s)}px" if br_s is not None else ""
            shape_extra = (
                "{% if " + kind_expr + ' == "ellipse" %}border-radius:50%;'
                + ("{% else %}border-radius:" + rect_radius + ";" if rect_radius else "")
                + "{% endif %}"
            )
            kind_attr = "{% if " + kind_expr + ' == "ellipse" %}ellipse{% else %}rectangle{% endif %}'
        elif radius_bound and shape_kind != "ellipse":
            # The #eid rule from _exposed_style_css carries the radius; inline would beat it.
            shape_extra = ""
        style_attr = _attr_text(style)
        if shape_extra:
            # With the kind in Source Settings it is template code of ours, escaped above.
            style_attr += ";" + (shape_extra if _field_bound(element, "shape_kind") else _attr_text(shape_extra))
        return (
            f'<div id="{_attr_text(eid)}" class="{classes} spore-shape" '
            f'style="{style_attr}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="shape" '
            f'data-spore-shape-kind="{kind_attr}"></div>'
        )

    if etype == "divider":
        orient = str(props.get("orientation") or "horizontal").strip().lower()
        if orient not in ("horizontal", "vertical"):
            orient = "horizontal"
        try:
            thick = max(1, int(float(props.get("thickness", 2))))
        except (TypeError, ValueError, OverflowError):
            thick = 2
        col = str(props.get("color") or "#64748b")
        line_style = _attr_text(
            f"background:{col};"
            + (
                f"height:{thick}px;width:100%;"
                if orient == "horizontal"
                else f"width:{thick}px;height:100%;"
            )
        )
        orient_attr = _attr_text(orient)
        if any(_field_bound(element, k) for k in ("color", "thickness", "orientation")):
            # The line reads its colour, thickness and orientation from Source Settings.
            col_css = (
                "{{ " + _style_jinja_value(f"{eid}_color", col) + " }}"
                if _field_bound(element, "color") and props.get("color") not in (None, "")
                else _attr_text(col)
            )
            thick_css = (
                "{{ " + _style_jinja_value(f"{eid}_thickness", thick) + " }}"
                if _field_bound(element, "thickness")
                else str(thick)
            )
            if _field_bound(element, "orientation"):
                vertical = f'({eid}_orientation|default("{orient}"))|string|lower|trim == "vertical"'
                line_style = (
                    f"background:{col_css};"
                    + "{% if " + vertical + " %}"
                    + f"width:{thick_css}px;height:100%;"
                    + "{% else %}"
                    + f"height:{thick_css}px;width:100%;"
                    + "{% endif %}"
                )
                orient_attr = "{% if " + vertical + " %}vertical{% else %}horizontal{% endif %}"
            else:
                line_style = f"background:{col_css};" + (
                    f"height:{thick_css}px;width:100%;"
                    if orient == "horizontal"
                    else f"width:{thick_css}px;height:100%;"
                )
        return (
            f'<div id="{_attr_text(eid)}" class="{classes} spore-divider" '
            f'style="{_attr_text(style)}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="divider" '
            f'data-spore-orientation="{orient_attr}">'
            f'<div class="spore-divider-line" style="{line_style}"></div>'
            f"</div>"
        )

    if etype == "gradient":
        grad = _gradient_css(props)
        grad_extra = f"background:{grad};"
        style_grad_attr = _attr_text(style + ";" + grad_extra)
        if _field_bound(element, "gradient_kind") or _field_bound(element, "angle"):
            # Kind and angle follow Source Settings; the colour stops stay as designed.
            stops = _attr_text(_gradient_stops_css(props))
            kind = str(props.get("gradient_kind") or "linear").strip().lower()
            kind = "radial" if kind == "radial" else "linear"
            try:
                angle = int(float(props.get("angle", 90)))
            except (TypeError, ValueError, OverflowError):
                angle = 90
            angle_css = (
                "{{ " + _style_jinja_value(f"{eid}_angle", angle) + " }}"
                if _field_bound(element, "angle")
                else str(angle)
            )
            kind_expr = (
                f'({eid}_gradient_kind|default("{kind}"))|string|lower|trim'
                if _field_bound(element, "gradient_kind")
                else f'"{kind}"'
            )
            style_grad_attr = (
                _attr_text(style) + ";background:"
                + "{% if " + kind_expr + ' == "radial" %}radial-gradient(circle, ' + stops + ")"
                + "{% else %}linear-gradient(" + angle_css + "deg, " + stops + "){% endif %};"
            )
        return (
            f'<div id="{_attr_text(eid)}" class="{classes} spore-gradient" '
            f'style="{style_grad_attr}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="gradient"></div>'
        )

    if etype == "marquee" or scrolling:
        text_markup = _text_element_markup(element, eid, text_mode, props)
        spore_type = etype if etype in ("counter", "data_display", "marquee") else "marquee"
        try:
            spd = max(1, int(float(props.get("speed", 8))))
        except (TypeError, ValueError, OverflowError):
            spd = 8
        direction = str(props.get("direction") or "left").strip().lower()
        if direction not in ("left", "right"):
            direction = "left"
        try:
            gap = max(0, int(float(props.get("gap", 48))))
        except (TypeError, ValueError, OverflowError):
            gap = 48
        speed_css = _bound_value(element, "speed", spd)
        gap_css = _bound_value(element, "gap", gap)
        direction_attr = _bound_value(element, "direction", direction)
        inner = (
            f'<div class="spore-marquee-inner" style="--spore-marquee-gap:{gap_css}px;">'
            f'<span class="spore-marquee-text">{text_markup}</span>'
            f'<span class="spore-marquee-text">{text_markup}</span>'
            f"</div>"
        )
        return (
            f'<div id="{_attr_text(eid)}" class="{classes} spore-marquee" '
            f'style="{_attr_text(style)};--spore-marquee-duration:{speed_css}s"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="{_attr_text(spore_type)}"{mode_attr} '
            f'data-spore-marquee-speed="{speed_css}" '
            f'data-spore-marquee-direction="{direction_attr}" '
            f'data-spore-marquee-gap="{gap_css}">'
            f"{inner}</div>"
        )

    if etype == "clock":
        fmt_default = str(props.get("format") or "HH:mm:ss")
        tz = clock_timezone(props)
        try:
            off = int(float(props.get("timezone_offset_minutes", 0)))
        except (TypeError, ValueError, OverflowError):
            off = 0
        fmt_var = counter_format_config_id(eid)
        return (
            f'<div id="{_attr_text(eid)}" class="{classes} spore-clock" '
            f'style="{_attr_text(style)}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="clock" '
            f'data-spore-clock-format="{{{{ {fmt_var}|default({json.dumps(fmt_default, ensure_ascii=False)}) }}}}" '
            f'data-spore-clock-tz="{_attr_text(tz)}" '
            f'data-spore-clock-offset="{off}">'
            f"00:00:00</div>"
        )

    if etype == "timer":
        mode = timer_mode(props)
        start = timer_start_seconds(props)
        limit = timer_limit_seconds(props)
        auto = bool(props.get("auto_start", True))
        fmt_default = timer_format(props)
        ids = timer_config_ids(eid)
        mode_j = _html_jinja_default(ids["mode"], mode)
        start_j = _html_jinja_default(ids["start_seconds"], start)
        limit_j = _html_jinja_default(ids["limit_seconds"], limit)
        auto_j = _html_jinja_default(ids["auto_start"], auto)
        fmt_j = _html_jinja_default(ids["format"], fmt_default)
        scene_j = _html_jinja_default(ids["end_scene"], str(props.get("end_scene") or "").strip())
        return (
            f'<div id="{_attr_text(eid)}" class="{classes} spore-timer" '
            f'style="{_attr_text(style)}"{hidden_attr} '
            f"{anim_attrs} "
            f'data-spore-type="timer" '
            f'data-spore-timer-mode="{mode_j}" '
            f'data-spore-timer-start="{start_j}" '
            f'data-spore-timer-limit="{limit_j}" '
            f'data-spore-timer-duration="{start_j}" '
            f'data-spore-timer-autostart="{auto_j}" '
            f'data-spore-timer-end-scene="{scene_j}" '
            f'data-spore-timer-format="{fmt_j}">'
            f"00:00</div>"
        )

    widget_html = _render_widget_element(
        element,
        eid=eid,
        etype=etype,
        style=style,
        classes=classes,
        hidden_attr=hidden_attr,
        anim_attrs=anim_attrs,
    )
    if widget_html is not None:
        return widget_html

    return (
        f'<div id="{_attr_text(eid)}" class="{classes}" '
        f'style="{_attr_text(style)}"{hidden_attr} '
        f"{anim_attrs} "
        f'data-spore-type="container">{children_inner_markup}</div>'
    )


_DOM_ROW_INDENT_BASE = "        "


def _partition_elements_for_dom(
    elements: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
    """
    Split canonical ``elements`` into DOM roots and ordered child buckets.

    Mirrors the editor-side rules: unknown / non-container parents behave as if
    the element had no ``parent_id`` (roots).
    """
    usable: List[Dict[str, Any]] = []
    by_id: Dict[str, Dict[str, Any]] = {}
    for raw in elements:
        if not isinstance(raw, dict):
            continue
        eid_raw = raw.get("id")
        if eid_raw is None or eid_raw == "":
            continue
        ks = str(eid_raw)
        usable.append(raw)
        by_id[ks] = raw

    roots: List[Dict[str, Any]] = []
    kids: Dict[str, List[Dict[str, Any]]] = {}

    for el in usable:
        pid = el.get("parent_id")
        if pid is None or str(pid).strip() == "":
            roots.append(el)
            continue
        pk = str(pid)
        parent = by_id.get(pk)
        if parent is None:
            roots.append(el)
            continue
        if str(parent.get("type") or "container").lower() != "container":
            roots.append(el)
            continue
        kids.setdefault(pk, []).append(el)

    return roots, kids


def _emit_dom_recursive(
    el: Dict[str, Any],
    children_map: Dict[str, List[Dict[str, Any]]],
    rel_indent: str,
    *,
    parent: Optional[Dict[str, Any]] = None,
    font_map: Optional[Dict[str, str]] = None,
    slot: Optional[Tuple[int, int]] = None,
) -> str:
    """Return fully-indented subtree markup beginning with ``_DOM_ROW_INDENT_BASE``."""
    etype = str(el.get("type") or "container").lower()
    eid_raw = el.get("id")
    cid_key = "" if eid_raw in (None, "") else str(eid_raw)

    if etype != "container":
        return (
            _DOM_ROW_INDENT_BASE
            + rel_indent
            + _render_element(el, parent=parent, font_map=font_map, slot=slot)
        )

    nested = children_map.get(cid_key, [])
    if not nested:
        return (
            _DOM_ROW_INDENT_BASE
            + rel_indent
            + _render_element(
                el, children_inner_markup="", parent=parent, font_map=font_map, slot=slot
            )
        )

    child_indent = rel_indent + "    "
    child_chunks = [
        _emit_dom_recursive(
            ch, children_map, child_indent, parent=el, font_map=font_map, slot=child_slot
        )
        for ch, child_slot in zip(nested, child_slots(el, nested))
    ]
    inner_markup = "\n" + "\n".join(child_chunks)
    return (
        _DOM_ROW_INDENT_BASE
        + rel_indent
        + _render_element(
            el, children_inner_markup=inner_markup, parent=parent, font_map=font_map, slot=slot
        )
    )


def _render_dom_tree(
    elements: Any,
    *,
    font_map: Optional[Dict[str, str]] = None,
) -> str:
    if not isinstance(elements, list):
        return ""
    dicts_only = [e for e in elements if isinstance(e, dict)]
    if not dicts_only:
        return ""
    roots, cmap = _partition_elements_for_dom(dicts_only)
    return "\n".join(_emit_dom_recursive(r, cmap, "", font_map=font_map) for r in roots)


def _boilerplate_path(alert_system: str) -> str:
    name = "queue_alert" if alert_system == "queue" else "instant_alert"
    return os.path.join(get_template_path("_boilerplates"), f"{name}.html")


def _load_boilerplate(alert_system: str) -> str:
    path = _boilerplate_path(alert_system)
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


_ALERT_SYSTEM_HEADER_RE = re.compile(r"Alert system:\s*(queue|instant)\b")
_ALERT_LISTENER_RE = re.compile(r"""socket\.on\(\s*['"](next_alert|instant_alert)['"]""")


def html_alert_system(html: Optional[str]) -> Optional[str]:
    """Which alert boilerplate a saved overlay was built on: ``"queue"``, ``"instant"`` or None.

    Reads the boilerplate's ``Alert system:`` header, else its own alert listener.
    The user code, generated rules and layout blocks are ignored, so a ``next_alert``
    listener in Advanced JS doesn't count.
    """
    if not html:
        return None
    rest = html
    for begin, end in ((_USER_BEGIN, _USER_END), (_AUTO_BEGIN, _AUTO_END), (_DOM_BEGIN, _DOM_END)):
        rest = _replace_block(rest, begin, end, "")
    head = _ALERT_SYSTEM_HEADER_RE.search(rest)
    if head:
        return head.group(1)
    found = set(_ALERT_LISTENER_RE.findall(rest))
    if found == {"next_alert"}:
        return "queue"
    if found == {"instant_alert"}:
        return "instant"
    return None


def _expose_field(element: Dict[str, Any], field_key: str) -> bool:
    """When False, the field is inlined in HTML only (omitted from template JSON)."""
    if field_key in _INERT_STYLE_KEYS.get(str(element.get("type") or "").lower(), ()):
        return False
    mm = element.get("source_settings_expose")
    if not isinstance(mm, dict):
        return True
    if field_key not in mm:
        return True
    return bool(mm[field_key])


def _sanitize_streamdeck_options(raw: Any, template_name: str = "") -> Dict[str, Any]:
    """
    Normalize editor ``streamdeck_options`` for ``template_configs/*.json``.

    Matches the shape used by templates like ``counter.json``: ``description``
    plus ``actions`` (mapping of action id to name/description/event/default_data).
    A key without an event name sends ``<template>_<action id>``.
    """
    out: Dict[str, Any] = {"description": "", "actions": {}}
    if not isinstance(raw, dict):
        return out
    desc = raw.get("description")
    if desc is not None:
        out["description"] = str(desc)
    actions_in = raw.get("actions")
    if not isinstance(actions_in, dict):
        return out
    actions_out: Dict[str, Any] = {}
    for action_id, spec in actions_in.items():
        aid = _slugify_id(str(action_id))
        if not aid or aid == "el":
            continue
        if not isinstance(spec, dict):
            continue
        event_name = str(spec.get("event") or "").strip() or (f"{template_name}_{aid}" if template_name else aid)
        default_data = spec.get("default_data")
        if default_data is None:
            dd: Dict[str, Any] = {}
        elif isinstance(default_data, dict):
            dd = dict(default_data)
        else:
            dd = {}
        actions_out[aid] = {
            "name": str(spec.get("name") or aid),
            "description": str(spec.get("description") or ""),
            "event": event_name,
            "default_data": dd,
        }
    out["actions"] = actions_out
    return out


def _merge_streamdeck_binding_args_into_actions(
    elements: Any, streamdeck_options: Dict[str, Any]
) -> None:
    """
    Copy binding ``args`` from Stream-Deck-triggered rows into each action's
    ``default_data`` so HTTP / plugin presses send the same payload shape as
    the editor (filters, ``streamdeck_template_action``, ``from_payload``, etc.).
    Merges the primary binding ``args`` and each ``chain`` step's ``args`` (later
    keys override earlier ones). Mutates ``streamdeck_options`` in place
    (post-:func:`_sanitize_streamdeck_options`).
    """
    actions = streamdeck_options.get("actions")
    if not isinstance(actions, dict) or not actions:
        return
    if not isinstance(elements, list):
        return
    for element in elements:
        if not isinstance(element, dict):
            continue
        for binding in element.get("bindings") or []:
            if not isinstance(binding, dict):
                continue
            if binding.get("trigger") != "streamdeck" or not binding_enabled(binding):
                continue
            aid_raw = binding.get("streamdeck_action")
            if not aid_raw:
                continue
            aid = _slugify_id(str(aid_raw))
            if aid not in actions or not isinstance(actions[aid], dict):
                continue
            merged_chunks: Dict[str, Any] = {}
            args = binding.get("args")
            if isinstance(args, dict):
                merged_chunks.update(args)
            for row in binding.get("chain") or []:
                if not isinstance(row, dict):
                    continue
                ca = row.get("args")
                if isinstance(ca, dict):
                    merged_chunks.update(ca)
            if not merged_chunks:
                continue
            spec = actions[aid]
            dd = spec.get("default_data")
            if not isinstance(dd, dict):
                dd = {}
            merged = dict(dd)
            merged.update(merged_chunks)
            spec["default_data"] = merged


def _merge_streamdeck_feed_checks_into_actions(
    elements: Any, streamdeck_options: Dict[str, Any]
) -> None:
    """
    Give each Stream Deck key the data its rules check for, so a press passes their checks.

    For every enabled rule whose source is a Stream Deck key, each "is" check (``eq``) the
    key's ``default_data`` doesn't have yet is added (field: value). Nothing else from the
    rule is copied (old rules leaked their step settings, like ``seconds``, into the press).
    Mutates ``streamdeck_options`` in place (post-:func:`_sanitize_streamdeck_options`).
    """
    actions = streamdeck_options.get("actions")
    if not isinstance(actions, dict) or not actions or not isinstance(elements, list):
        return
    for element in elements:
        if not isinstance(element, dict):
            continue
        for feed in element.get("data_feed") or []:
            if not isinstance(feed, dict) or feed.get("enabled") is False:
                continue
            src = feed.get("source") if isinstance(feed.get("source"), dict) else {}
            if src.get("kind") != "streamdeck" or not src.get("streamdeck_action"):
                continue
            aid = _slugify_id(str(src.get("streamdeck_action")))
            spec = actions.get(aid)
            if not isinstance(spec, dict):
                continue
            filters = feed.get("filters") if isinstance(feed.get("filters"), dict) else {}
            dd = spec.get("default_data") if isinstance(spec.get("default_data"), dict) else {}
            merged = dict(dd)
            for rule in filters.get("rules") or []:
                if not isinstance(rule, dict) or str(rule.get("op") or "eq") != "eq":
                    continue
                field = str(rule.get("field") or "").strip()
                if field and "." not in field and field not in merged:
                    merged[field] = rule.get("value", "")
            if merged != dd:
                spec["default_data"] = merged


_CSS_EASINGS = ("ease", "ease-in", "ease-out", "ease-in-out", "linear")


def _easing_description(what: str) -> str:
    return f"How {what} speeds up and slows down."
# Source Settings dropdowns for shared style props (a value outside the list stays selectable).
_STYLE_SELECT_OPTIONS: Dict[str, Tuple[str, ...]] = {
    "font_weight": ("normal", "bold"),
    "font_style": ("normal", "italic"),
    "text_align": ("left", "center", "right"),
}
_VAR_PROP_LABELS = {"accent_color": "accent color", "accent_background": "highlight background"}


_TIMER_EXTRA_FIELDS: Dict[str, Tuple[str, Dict[str, Any], str]] = {
    "until_time": ("text", {}, "Clock time the countdown '{0}' ends at on this computer, such as 19:00 or 7:30 pm."),
    "until_date": ("text", {}, "Day the countdown '{0}' ends, as year-month-day: 2027-03-01."),
    "stay_hours": ("number", {"min": 0, "max": 23}, "Hours '{0}' stays at zero before it counts to the next day's time."),
    "at_zero": ("select", {"options": ["stay", "text", "hide"]}, "What '{0}' does when its time is up."),
    "zero_text": ("text", {}, "Text '{0}' shows when its time is up."),
    "remember": ("checkbox", {}, "'{0}' goes on where it was when the overlay loads again."),
}


def _timer_extra_fields(
    element: Dict[str, Any], props: Dict[str, Any], ids: Dict[str, str], label: Any
) -> List[Dict[str, Any]]:
    """Source Settings fields of the later Timer settings, for a timer that has them."""
    return [
        {
            "type": kind,
            **extra,
            "id": ids[key],
            "label": f"{label}: {setting_name('timer', key)}",
            "value": timer_extra_default(props, key),
            "description": words.format(label),
        }
        for key, (kind, extra, words) in _TIMER_EXTRA_FIELDS.items()
        if key in props and _expose_field(element, key)
    ]


def _append_layout_config_fields(
    elements_out: List[Dict[str, Any]],
    element: Dict[str, Any],
    eid: str,
    etype: str,
) -> None:
    """Source Settings fields for clock format, shape / divider / gradient and scrolling.

    Each one is read back by :func:`_render_element` (``_field_bound``).
    """
    props = element.get("props") if isinstance(element.get("props"), dict) else {}
    label = str(element.get("id") or eid)

    def add(key: str, kind: str, value: Any, desc: str, **extra: Any) -> None:
        if not _expose_field(element, key):
            return
        row: Dict[str, Any] = {
            "type": kind,
            "id": f"{eid}_{key}",
            "label": f"{label} {key.replace('_', ' ')}",
            "value": value,
            "description": desc,
        }
        row.update(extra)
        elements_out.append(row)

    if etype == "clock":
        add("format", "text", str(props.get("format") or "HH:mm:ss"),
            f"Time format for '{label}'. HH, mm and ss are replaced, and {{h}}, {{ampm}}, {{weekday}}, {{date}} and more.")
        if clock_timezone(props) == "named":
            add("timezone_name", "text", str(props.get("timezone_name") or ""),
                f"Time zone of '{label}', such as Europe/London or America/New_York.", label=f"{label}: Time zone")
    elif etype == "shape":
        kind = str(props.get("shape_kind") or "rectangle").strip().lower()
        add("shape_kind", "select", kind if kind == "ellipse" else "rectangle",
            f"Shape of '{label}'.", options=["rectangle", "ellipse"])
    elif etype == "divider":
        orient = str(props.get("orientation") or "horizontal").strip().lower()
        add("orientation", "select", orient if orient == "vertical" else "horizontal",
            f"Direction of the line '{label}'.", options=["horizontal", "vertical"])
        add("thickness", "number", max(1, int(_num_or(props.get("thickness"), 2))),
            f"Line thickness of '{label}' (pixels).", min=1, max=4096)
    elif etype == "gradient":
        kind = str(props.get("gradient_kind") or "linear").strip().lower()
        add("gradient_kind", "select", "radial" if kind == "radial" else "linear",
            f"Gradient kind of '{label}'.", options=["linear", "radial"])
        add("angle", "number", int(_num_or(props.get("angle"), 90)),
            f"Angle of the linear gradient '{label}' (degrees).", min=0, max=360)
    elif etype == "container" and stack_direction(element):
        add("stack_gap", "number", stack_space(element, "stack_gap"),
            f"Space between the blocks in '{label}' (pixels).", label=f"{label}: gap", min=0, max=1000)
        add("stack_padding", "number", stack_space(element, "stack_padding"),
            f"Space between the edge of '{label}' and its blocks (pixels).", label=f"{label}: padding", min=0, max=1000)
    if _wants_scroll(element):
        direction = str(props.get("direction") or "left").strip().lower()
        add("speed", "number", max(1, int(_num_or(props.get("speed"), 8))),
            f"Seconds for one scroll loop of '{label}'.", min=1, max=600)
        add("direction", "select", direction if direction == "right" else "left",
            f"Scroll direction of '{label}'.", options=["left", "right"])
        add("gap", "number", max(0, int(_num_or(props.get("gap"), 48))),
            f"Space between repeats of '{label}' (pixels).", min=0, max=4096)


def _derived_json_config(model: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build the public ``templates/template_configs/{name}.json`` from the model.

    We emit:

    1. A ``Canvas`` separator with ``DesignWidth`` / ``DesignHeight`` /
       ``TemplateTitle`` so the existing Source Settings tab can edit them.
    2. One separator per distinct element ``category`` followed by the
       text/src/numeric properties exposed by that element. Element ids are
       suffixed by their property name to avoid collisions.

    The separator labels match the editor model's category names verbatim,
    which is the convention ``customsources.group_config_elements`` uses.
    """
    template_name = model.get("template_name") or "untitled"
    design = model.get("design") or {}
    width = int(design.get("width") or 800)
    height = int(design.get("height") or 200)

    elements_out: List[Dict[str, Any]] = [
        {"type": "separator", "label": "Canvas"},
        {
            "type": "number",
            "id": "DesignWidth",
            "label": "Design Width",
            "value": width,
            "min": DESIGN_CANVAS_MIN_PX,
            "max": 7680,
            "description": "Logical canvas width in pixels.",
        },
        {
            "type": "number",
            "id": "DesignHeight",
            "label": "Design Height",
            "value": height,
            "min": DESIGN_CANVAS_MIN_PX,
            "max": 4320,
            "description": "Logical canvas height in pixels.",
        },
        {
            "type": "text",
            "id": "TemplateTitle",
            "label": "Title",
            "value": str(model.get("title") or template_name),
            "description": "Browser title for this overlay.",
        },
        {
            "type": "number",
            "id": "Duration",
            "label": "Duration",
            "value": effective_duration_seconds(model),
            "min": 0.1,
            "max": 600,
            "step": 0.1,
            "description": (
                "Display duration in seconds. An alert tied to this overlay in "
                "Alert Settings uses its own Duration instead."
            ),
        },
        {
            "type": "checkbox",
            "id": "Queued",
            "label": "Queued",
            "value": bool(model.get("queued")),
            "description": (
                "When enabled, a channel point reward whose title matches this "
                "template name and has no alert in Alert Settings gets one tied "
                "to this overlay, lasting the Duration above."
            ),
        },
    ]

    seen_categories: List[str] = []
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for element in model.get("elements") or []:
        if not isinstance(element, dict):
            continue
        category = (element.get("category") or "Elements").strip() or "Elements"
        if category not in seen_categories:
            seen_categories.append(category)
        grouped.setdefault(category, []).append(element)

    for category in seen_categories:
        elements_out.append({"type": "separator", "label": category})
        for element in grouped[category]:
            eid = _slugify_id(element.get("id"))
            etype = (element.get("type") or "container").lower()
            props = element.get("props") or {}

            if etype in ("text", "marquee", "counter", "data_display"):
                text_mode = _effective_text_mode(element)
                if text_mode == "counter" and _expose_field(element, "text"):
                    cfg = (
                        element.get("counter")
                        if isinstance(element.get("counter"), dict)
                        else {}
                    )
                    fmt_id = counter_format_config_id(eid)
                    elements_out.append(
                        {
                            "type": "text",
                            "id": fmt_id,
                            "label": f"{element.get('id', eid)} format",
                            "value": str(cfg.get("format") or "{value}"),
                            "description": (
                                f"Display format for counter '{element.get('id', eid)}'. "
                                "Use {value}, {min}, and {max}."
                            ),
                        }
                    )
                elif text_mode == "data_display" and _expose_field(element, "text"):
                    cfg = (
                        element.get("data_display")
                        if isinstance(element.get("data_display"), dict)
                        else {}
                    )
                    fmt_id = counter_format_config_id(eid)
                    elements_out.append(
                        {
                            "type": "text",
                            "id": fmt_id,
                            "label": f"{element.get('id', eid)} format",
                            "value": str(cfg.get("format") or "{value}"),
                            "description": (
                                f"Display format for '{element.get('id', eid)}'. "
                                "Use {value} for the resolved data value."
                            ),
                        }
                    )
                elif text_mode == "static" and _expose_field(element, "text"):
                    text_var = _element_var(element, "text_var", eid + "Text")
                    elements_out.append(
                        {
                            # Line breaks need a field that can hold them.
                            "type": "textarea" if props.get("line_breaks") is True and "\n" in str(props.get("text", "")) else "text",
                            "id": text_var,
                            "label": f"{element.get('id', eid)} text",
                            "value": str(props.get("text", "")),
                            "description": f"Text shown by element '{element.get('id', eid)}'.",
                        }
                    )
            elif etype in ("image", "video", "audio"):
                src_mode = str(element.get("src_mode") or "static").strip().lower()
                if (
                    etype == "image"
                    and src_mode == "from_counter"
                    and _expose_field(element, "src")
                ):
                    cs = (
                        element.get("counter_src")
                        if isinstance(element.get("counter_src"), dict)
                        else {}
                    )
                    elements_out.append(
                        {
                            "type": "text",
                            "id": counter_image_default_src_id(eid),
                            "label": f"{element.get('id', eid)} default image",
                            "value": str(
                                cs.get("default_src") or props.get("src") or ""
                            ),
                            "description": (
                                f"Image URL when no counter range matches "
                                f"'{element.get('id', eid)}'."
                            ),
                        }
                    )
                    for ri, row in enumerate(cs.get("ranges") or []):
                        if not isinstance(row, dict):
                            continue
                        try:
                            lo = int(float(row.get("min", 0)))
                        except (TypeError, ValueError, OverflowError):
                            lo = 0
                        try:
                            hi = int(float(row.get("max", lo)))
                        except (TypeError, ValueError, OverflowError):
                            hi = lo
                        src_val = str(row.get("src") or "")
                        elements_out.append(
                            {
                                "type": "number",
                                "id": counter_image_range_min_id(eid, ri),
                                "label": (
                                    f"{element.get('id', eid)} range {ri + 1} min"
                                ),
                                "value": lo,
                                "min": -9999999999,
                                "max": 9999999999,
                                "description": "Counter value range minimum (inclusive).",
                            }
                        )
                        elements_out.append(
                            {
                                "type": "number",
                                "id": counter_image_range_max_id(eid, ri),
                                "label": (
                                    f"{element.get('id', eid)} range {ri + 1} max"
                                ),
                                "value": hi,
                                "min": -9999999999,
                                "max": 9999999999,
                                "description": "Counter value range maximum (inclusive).",
                            }
                        )
                        elements_out.append(
                            {
                                "type": "text",
                                "id": counter_image_range_src_id(eid, ri),
                                "label": (
                                    f"{element.get('id', eid)} range {ri + 1} image"
                                ),
                                "value": src_val,
                                "description": (
                                    f"Image URL when counter is between min and max "
                                    f"for '{element.get('id', eid)}'."
                                ),
                            }
                        )
                elif _expose_field(element, "src"):
                    src_var = _element_var(element, "src_var", eid + "Src")
                    elements_out.append(
                        {
                            "type": "text",
                            "id": src_var,
                            "label": f"{element.get('id', eid)} source URL",
                            "value": str(props.get("src", "")),
                            "description": f"Source URL or path for element "
                            f"'{element.get('id', eid)}'.",
                        }
                    )

            if etype == "audio":
                try:
                    vol_a = float(props.get("volume", 1))
                    vol_a = max(0.0, min(1.0, vol_a))
                except (TypeError, ValueError):
                    vol_a = 1.0
                if _expose_field(element, "volume"):
                    elements_out.append(
                        {
                            "type": "number",
                            "id": f"{eid}_volume",
                            "label": f"{element.get('id', eid)} volume",
                            "value": vol_a,
                            "min": 0,
                            "max": 1,
                            "step": 0.05,
                            "description": (
                                f"Playback volume (0–1) for '{element.get('id', eid)}'."
                            ),
                        }
                    )
                for fade_key, fade_label in (
                    ("fade_in_ms", "fade-in (ms)"),
                    ("fade_out_ms", "fade-out (ms)"),
                ):
                    if not _expose_field(element, fade_key):
                        continue
                    try:
                        fval = int(float(props.get(fade_key, 0)))
                    except (TypeError, ValueError, OverflowError):
                        fval = 0
                    fval = max(0, fval)
                    elements_out.append(
                        {
                            "type": "number",
                            "id": f"{eid}_{fade_key}",
                            "label": f"{element.get('id', eid)} {fade_label}",
                            "value": fval,
                            "min": 0,
                            "max": 120000,
                            "description": (
                                f"{fade_label.title()} for '{element.get('id', eid)}' "
                                f"(0 = disabled)."
                            ),
                        }
                    )

            if etype == "video":
                vdefaults = {"autoplay": True, "loop": False, "muted": True}
                for bkey, blabel in (
                    ("autoplay", "autoplay"),
                    ("loop", "loop"),
                    ("muted", "muted"),
                ):
                    if not _expose_field(element, bkey):
                        continue
                    raw = props.get(bkey, vdefaults[bkey])
                    elements_out.append(
                        {
                            "type": "checkbox",
                            "id": f"{eid}_{bkey}",
                            "label": f"{element.get('id', eid)} {blabel}",
                            "value": bool(raw),
                            "description": f"{blabel.title()} for "
                            f"'{element.get('id', eid)}'.",
                        }
                    )
                vk = str(props.get("visual_kind") or "video").strip().lower()
                if vk not in ("video", "image"):
                    vk = "video"
                if _expose_field(element, "visual_kind"):
                    elements_out.append(
                        {
                            "type": "select",
                            "id": f"{eid}_visual_kind",
                            "label": f"{element.get('id', eid)} visual kind",
                            "value": vk,
                            "options": ["video", "image"],
                            "description": (
                                f"Whether '{element.get('id', eid)}' plays a video or shows a picture "
                                f"(GIF or still)."
                            ),
                        }
                    )
                audio_src_var_v = _element_var(element, "audio_src_var", eid + "AudioSrc")
                if _expose_field(element, "audio_src"):
                    elements_out.append(
                        {
                            "type": "text",
                            "id": audio_src_var_v,
                            "label": f"{element.get('id', eid)} audio URL",
                            "value": str(props.get("audio_src", "")),
                            "description": (
                                f"Optional separate audio track for "
                                f"'{element.get('id', eid)}'."
                            ),
                        }
                    )
                try:
                    avol = float(props.get("audio_volume", 1))
                    avol = max(0.0, min(1.0, avol))
                except (TypeError, ValueError):
                    avol = 1.0
                if _expose_field(element, "audio_volume"):
                    elements_out.append(
                        {
                            "type": "number",
                            "id": f"{eid}_audio_volume",
                            "label": f"{element.get('id', eid)} audio volume",
                            "value": avol,
                            "min": 0,
                            "max": 1,
                            "step": 0.05,
                            "description": (
                                f"Nested audio volume for '{element.get('id', eid)}'."
                            ),
                        }
                    )
                for fade_key, vf_label in (
                    ("audio_fade_in_ms", "audio fade-in (ms)"),
                    ("audio_fade_out_ms", "audio fade-out (ms)"),
                ):
                    if not _expose_field(element, fade_key):
                        continue
                    try:
                        fval_v = int(float(props.get(fade_key, 0)))
                    except (TypeError, ValueError, OverflowError):
                        fval_v = 0
                    fval_v = max(0, fval_v)
                    elements_out.append(
                        {
                            "type": "number",
                            "id": f"{eid}_{fade_key}",
                            "label": f"{element.get('id', eid)} {vf_label}",
                            "value": fval_v,
                            "min": 0,
                            "max": 120000,
                            "description": (
                                f"{vf_label.title()} for nested audio "
                                f"(0 = disabled)."
                            ),
                        }
                    )

            if etype == "progress_bar":
                ps = (
                    element.get("progress_source")
                    if isinstance(element.get("progress_source"), dict)
                    else {}
                )
                if _expose_field(element, "max"):
                    try:
                        max_val = int(float(ps.get("max", 100)))
                    except (TypeError, ValueError, OverflowError):
                        max_val = 100
                    elements_out.append(
                        {
                            "type": "number",
                            "id": progress_bar_max_config_id(eid),
                            "label": f"{element.get('id', eid)} max",
                            "value": max_val,
                            "min": 0,
                            "max": 9999999999,
                            "description": (
                                f"Goal value (100% fill) for progress bar "
                                f"'{element.get('id', eid)}' when 100% comes from "
                                f"a number you set ('fixed')."
                            ),
                        }
                    )
                if _expose_field(element, "max_kind"):
                    mk = str(ps.get("max_kind") or "fixed").strip().lower()
                    if mk not in ("fixed", "counter"):
                        mk = "fixed"
                    elements_out.append(
                        {
                            "type": "select",
                            "id": progress_bar_max_kind_config_id(eid),
                            # Same words as the editor's "Where 100% comes from"; the values stay.
                            "label": f"{element.get('id', eid)}: where 100% comes from",
                            "value": mk,
                            "options": ["fixed", "counter"],
                            "description": (
                                f"Where 100% of '{element.get('id', eid)}' comes from: "
                                f"A number I set ('{element.get('id', eid)} max'), or "
                                f"Another counter (full at that counter's value)."
                            ),
                        }
                    )
                if _expose_field(element, "fill_animation_easing"):
                    elements_out.append(
                        {
                            "type": "select",
                            "options": list(_CSS_EASINGS),
                            "id": f"{eid}_fill_animation_easing",
                            "label": f"{element.get('id', eid)}: how the fill moves",
                            "value": str(
                                props.get("fill_animation_easing") or "ease-out"
                            ),
                            "description": _easing_description(
                                f"the fill of '{element.get('id', eid)}'"
                            ),
                        }
                    )
                # The shape itself is not offered: another one needs a box of another form.
                if bar_shape(props) == "ring" and _expose_field(element, "thickness"):
                    elements_out.append(
                        {
                            "type": "number",
                            "id": f"{eid}_thickness",
                            "label": f"{element.get('id', eid)}: ring thickness",
                            "value": ring_thickness(props),
                            "min": 1,
                            "max": 4096,
                            "description": f"How thick the ring of '{element.get('id', eid)}' is, in pixels.",
                        }
                    )
                if _expose_field(element, "near_goal_effect"):
                    effect = str(props.get("near_goal_effect") or "none").strip().lower()
                    if effect not in ("none", "pulse", "shimmer", "scroll"):
                        if props.get("near_goal_pulse"):
                            effect = "pulse"
                        else:
                            effect = "none"
                    elements_out.append(
                        {
                            "type": "select",
                            "options": ["none", "pulse", "shimmer", "scroll"],
                            "id": f"{eid}_near_goal_effect",
                            "label": f"{element.get('id', eid)} near-goal effect",
                            "value": effect,
                            "description": (
                                f"How '{element.get('id', eid)}' moves when it is almost full."
                            ),
                        }
                    )

            _append_layout_config_fields(elements_out, element, eid, etype)

            if etype == "timer":
                t_ids = timer_config_ids(eid)
                t_label = element.get("id", eid)
                if _expose_field(element, "mode"):
                    elements_out.append(
                        {
                            "type": "select",
                            "options": list(TIMER_MODES),
                            "id": t_ids["mode"],
                            "label": f"{t_label} mode",
                            "value": timer_mode(props),
                            "description": f"What '{t_label}' counts.",
                        }
                    )
                if _expose_field(element, "start_seconds"):
                    elements_out.append(
                        {
                            "type": "number",
                            "id": t_ids["start_seconds"],
                            "label": f"{t_label} start (seconds)",
                            "value": timer_start_seconds(props),
                            "min": 0,
                            "max": 8640000,
                            "description": (
                                f"Seconds the countdown '{t_label}' starts from."
                            ),
                        }
                    )
                if _expose_field(element, "limit_seconds"):
                    elements_out.append(
                        {
                            "type": "number",
                            "id": t_ids["limit_seconds"],
                            "label": f"{t_label} limit (seconds)",
                            "value": timer_limit_seconds(props),
                            "min": 0,
                            "max": 8640000,
                            "description": (
                                f"Seconds at which count-up '{t_label}' stops. "
                                "0 means no limit."
                            ),
                        }
                    )
                if _expose_field(element, "format"):
                    elements_out.append(
                        {
                            "type": "text",
                            "id": t_ids["format"],
                            "label": f"{t_label} format",
                            "value": timer_format(props),
                            "description": (
                                f"Display format for '{t_label}'. "
                                "Tokens: {d}, {hours_in_day}, {hh}, {h}, {mm}, {m}, {ss}, {s}, {time}, {total}."
                            ),
                        }
                    )
                if _expose_field(element, "end_scene"):
                    elements_out.append(
                        {
                            "type": "text",
                            "id": t_ids["end_scene"],
                            "label": f"{t_label} OBS scene at zero",
                            "value": str(props.get("end_scene") or ""),
                            "description": (
                                f"When '{t_label}' reaches zero, switch OBS to this scene "
                                "(exact name; empty: stay)."
                            ),
                        }
                    )
                if _expose_field(element, "auto_start"):
                    elements_out.append(
                        {
                            "type": "checkbox",
                            "id": t_ids["auto_start"],
                            "label": f"{t_label} auto start",
                            "value": bool(props.get("auto_start", True)),
                            "description": (
                                f"Start '{t_label}' when the overlay loads."
                            ),
                        }
                    )
                elements_out.extend(_timer_extra_fields(element, props, t_ids, t_label))

            for key in (
                "color",
                "background_color",
                "font_family",
                "track_color",
                "fill_color",
            ):
                if props.get(key) in (None, ""):
                    continue
                if not _expose_field(element, key):
                    continue
                export_val = str(props[key])
                field: Dict[str, Any] = {
                    "type": "color" if "color" in key else "text",
                    "id": f"{eid}_{key}",
                    "label": f"{element.get('id', eid)} {key.replace('_', ' ')}",
                    "value": export_val,
                    "description": f"{key.replace('_', ' ').title()} for "
                    f"'{element.get('id', eid)}'.",
                }
                if key == "font_family":
                    field["value"] = resolve_font_filename(export_val) or export_val
                    # Source Settings lists the overlay's own and the bundled fonts (and keeps a system font name).
                    field["type"] = "select"
                    field["options_from"] = "fonts"
                    field["own_fonts"] = True
                    field["options"] = []
                elements_out.append(field)

            for key in _EXPOSED_VAR_PROPS:  # accent / highlight colours
                if props.get(key) in (None, "") or not _expose_field(element, key):
                    continue
                elements_out.append(
                    {
                        "type": "color",
                        "id": f"{eid}_{key}",
                        "label": f"{element.get('id', eid)} {_VAR_PROP_LABELS[key]}",
                        "value": str(props[key]),
                        "description": f"{_VAR_PROP_LABELS[key].capitalize()} for "
                        f"'{element.get('id', eid)}'.",
                    }
                )

            for key in _DECO_KEYS:
                if props.get(key) is None or not _expose_field(element, key):
                    continue
                elements_out.append(
                    {
                        "type": "checkbox",
                        "id": f"{eid}_{key}",
                        "label": f"{element.get('id', eid)} {key.replace('text_', '')}",
                        "value": bool(props[key]),
                        "description": f"{key.replace('text_', '').title()} the text of "
                        f"'{element.get('id', eid)}'.",
                    }
                )

            for key in ("font_weight", "text_align", "font_style", "text_decoration"):
                if props.get(key) in (None, ""):
                    continue
                if not _expose_field(element, key):
                    continue
                field = {
                    "type": "text",
                    "id": f"{eid}_{key}",
                    "label": f"{element.get('id', eid)} {key.replace('_', ' ')}",
                    "value": str(props[key]),
                    "description": f"{key.replace('_', ' ').title()} for "
                    f"'{element.get('id', eid)}'.",
                }
                if key in _STYLE_SELECT_OPTIONS:
                    field["type"] = "select"
                    field["options"] = list(_STYLE_SELECT_OPTIONS[key])
                elements_out.append(field)

            for key in (
                "font_size",
                "letter_spacing",
                "line_height_px",
                "border_radius",
                "border_width",
                "padding",
                "fill_animation_duration_ms",
                "near_goal_threshold",
            ):
                if props.get(key) in (None, ""):
                    continue
                if not _expose_field(element, key):
                    continue
                try:
                    value = float(props[key])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(value):
                    continue
                # Keep fractions (1.5px letter spacing); whole numbers stay ints.
                if value.is_integer():
                    value = int(value)
                # Units and ranges: most of these are pixels; a few are not.
                # Letter spacing may be negative (tighter text).
                unit, min_value, max_value = {
                    "fill_animation_duration_ms": ("milliseconds", 0, 60000),
                    "near_goal_threshold": ("percent of the goal", 0, 100),
                    "letter_spacing": ("pixels", -100, 4096),
                }.get(key, ("pixels", 0, 4096))
                elements_out.append(
                    {
                        "type": "number",
                        "id": f"{eid}_{key}",
                        "label": f"{element.get('id', eid)} {key.replace('_', ' ')}",
                        "value": value,
                        "min": min_value,
                        "max": max_value,
                        "description": f"{key.replace('_', ' ').title()} for "
                        f"'{element.get('id', eid)}' ({unit}).",
                    }
                )

            if props.get("opacity") not in (None, "") and _expose_field(
                element, "opacity"
            ):
                try:
                    opv = float(props["opacity"])
                except (TypeError, ValueError):
                    opv = None
                if opv is not None:
                    elements_out.append(
                        {
                            "type": "number",
                            "id": f"{eid}_opacity",
                            "label": f"{element.get('id', eid)} opacity",
                            "value": opv,
                            "min": 0,
                            "max": 1,
                            "step": 0.05,
                            "description": f"Opacity for '{element.get('id', eid)}'.",
                        }
                    )

            if props.get("border_color") not in (None, "") and _expose_field(
                element, "border_color"
            ):
                elements_out.append(
                    {
                        "type": "color",
                        "id": f"{eid}_border_color",
                        "label": f"{element.get('id', eid)} border color",
                        "value": str(props["border_color"]),
                        "description": (
                            f"Border color for '{element.get('id', eid)}'."
                        ),
                    }
                )

            elements_out.extend(
                block_style.config_fields(element, eid, lambda key, el=element: _expose_field(el, key))
            )
            elements_out.extend(
                media_sound.config_fields(element, eid, lambda key, el=element: _expose_field(el, key))
            )
            _append_widget_config_fields(elements_out, element, eid)

    name_choices(elements_out)
    sdo = _sanitize_streamdeck_options(model.get("streamdeck_options"), str(model.get("template_name") or ""))
    _merge_streamdeck_feed_checks_into_actions(model.get("elements") or [], sdo)
    from .preview_mocks import derive_preview_mocks

    base: Dict[str, Any] = {
        "template_name": template_name,
        "spore_studio": True,
        "alert_system": str(model.get("alert_system") or "queue"),
        "elements": elements_out,
        "streamdeck_options": sdo,
        "preview_mocks": derive_preview_mocks(model),
    }
    dc = model.get("dynamic_controls")
    if isinstance(dc, dict) and isinstance(dc.get("elements"), list) and dc["elements"]:
        base["dynamic_controls"] = _clone_dynamic_controls(dc)
    connector_actions = build_timer_connector_actions(model.get("elements") or [])
    if connector_actions:
        base["connector_actions"] = connector_actions
    from .data_feed_registry import build_widget_outputs

    outputs = build_widget_outputs(model.get("elements") or [], template_name)
    if outputs:
        base["outputs"] = outputs
    return base


# (key, kind) or (key, "select", options)
# Settings a widget got later. A block that doesn't have one yet gets no Source Settings field
# for it either, so its page and its settings stay the same until it is saved in the editor.
_LATER_WIDGET_KEYS: Dict[str, frozenset] = {
    "list": frozenset({"fill_last"}),
    "now_playing": frozenset({"hide_idle"}),
    "leaderboard": frozenset({"skip_names", "skip_hidden"}),
    "credits": frozenset({"no_names_text", "skip_names", "skip_hidden"}),
}

_WIDGET_CONFIG_FIELDS: Dict[str, List[Tuple[Any, ...]]] = {
    "archipelago_feed": [(f[0], f[1], f[3]) if len(f) > 3 else (f[0], f[1]) for f in _AP_FIELDS],
    "hype_cup": [(f[0], f[1], f[3]) if len(f) > 3 else (f[0], f[1]) for f in HYPE_CUP_FIELDS],
    **{etype: [(f[0], f[1], f[3]) if len(f) > 3 else (f[0], f[1]) for f in fields] for etype, fields in KIT_FIELDS.items()},
    "list": [
        ("max_items", "number"),
        ("newest", "select", ["top", "bottom"]),
        ("fill_last", "number"),
        ("row_template", "text"),
        ("row_gap", "number"),
        ("add_animation", "select", ["none", "fade", "slide", "slide side", "bounce"]),
        ("remove_animation", "select", ["none", "fade"]),
        ("row_lifetime_s", "number"),
        ("row_background", "color"),
        ("row_padding", "number"),
        ("row_radius", "number"),
    ],
    "wheel": [
        ("spin_ms", "number"),
        ("easing", "select", list(_CSS_EASINGS)),
        ("pointer", "select", ["top", "right", "bottom", "left"]),
        ("variance", "checkbox"),
        ("click_sound", "checkbox"),
        ("click_volume", "number"),
        ("click_file", "text"),
        ("show_result", "checkbox"),
        ("result_place", "select", ["center", "top", "bottom", "above", "below"]),
        ("result_font_size", "number"),
        ("result_font_family", "select", "fonts"),
        ("result_color", "color"),
        ("result_bold", "checkbox"),
        ("result_format", "text"),
        ("result_hold_s", "number"),
    ],
    "now_playing": [
        ("layout", "select", ["row", "stack"]),
        ("show_art", "checkbox"),
        ("show_title", "checkbox"),
        ("show_artist", "checkbox"),
        ("show_progress", "checkbox"),
        ("hide_idle", "checkbox"),
        ("title_color", "color"),
        ("artist_color", "color"),
        ("bar_color", "color"),
    ],
    "qr": [
        ("text", "text"),
        ("foreground", "color"),
    ],
    "game_panel": [
        ("game_source", "select", ["selected", "backlog", "current"]),
        ("game_keys", "text"),
        ("rotate_seconds", "number"),
        ("rotate_animation", "select", ["fade", "slide_horizontal", "slide_vertical", "none"]),
        ("show_cover", "checkbox"),
        ("show_trophies", "checkbox"),
        ("show_goals", "checkbox"),
        ("show_speedrun", "checkbox"),
        ("show_last_played", "checkbox"),
        ("show_dots", "checkbox"),
        ("auto_size", "checkbox"),
        ("max_goals", "number"),
        ("title_color", "color"),
        ("muted_color", "color"),
        ("bar_color", "color"),
        ("goal_bar_color", "color"),
        ("done_color", "color"),
    ],
    "embed": [
        ("url", "text"),
        ("scale", "number"),
        ("refresh_seconds", "number"),
    ],
    "stat_card": [
        ("label", "text"),
        ("format", "text"),
        ("icon", "text"),
        ("value_color", "color"),
        ("label_color", "color"),
    ],
    "subathon_timer": [
        ("subathon_label", "text"),
        ("initial_s", "number"),
        ("cap_s", "number"),
        ("time_format", "text"),
        ("ended_text", "text"),
        ("show_added", "checkbox"),
        ("subathon_autostart", "checkbox"),
    ],
    "trivia": [
        ("mg_title", "text"),
        ("show_board", "checkbox"),
    ],
    "marble_race": [
        ("mg_title", "text"),
        ("show_names", "checkbox"),
        ("join_text", "text"),
        ("track_color", "color"),
    ],
    "bar_race": [
        ("mg_title", "text"),
        ("value_format", "text"),
    ],
    "plinko": [
        ("mg_title", "text"),
        ("show_names", "checkbox"),
        ("show_board", "checkbox"),
        ("peg_color", "color"),
    ],
    "viewer_queue": [
        ("vq_title", "text"),
        ("vq_rows", "number"),
        ("show_notes", "checkbox"),
        ("hide_closed", "checkbox"),
        ("closed_text", "text"),
        ("empty_text", "text"),
    ],
    "ad_countdown": [
        ("warn_format", "text"),
        ("break_format", "text"),
        ("show_bar", "checkbox"),
    ],
    "live_chart": [
        ("chart_title", "text"),
        ("chart_style", "select", ["line", "area", "bars"]),
        ("window_s", "number"),
        ("value_format", "text"),
        ("show_minmax", "checkbox"),
        ("y_min", "text"),
        ("y_max", "text"),
    ],
    "cam_frame": [
        ("frame_style", "select", ["solid", "neon", "gradient"]),
        ("frame_width", "number"),
        ("frame_radius", "number"),
        ("frame_color", "color"),
        ("react_color", "color"),
        ("pulse_ms", "number"),
        ("frame_label", "text"),
    ],
    "qa_card": [
        ("qa_name_format", "text"),
        ("qa_count_format", "text"),
        ("show_count", "checkbox"),
        ("hide_empty", "checkbox"),
        ("empty_text", "text"),
    ],
    "song_queue": [
        ("sq_title", "text"),
        ("sq_now_format", "text"),
        ("sq_by_format", "text"),
        ("sq_rows", "number"),
        ("hide_empty", "checkbox"),
        ("empty_text", "text"),
    ],
    "instant_replay": [
        ("replay_label", "text"),
        ("replay_volume", "number"),
        ("replay_muted", "checkbox"),
        ("playback_rate", "number"),
        ("max_seconds", "number"),
        ("video_fit", "select", ["cover", "contain"]),
    ],
    "shoutout_card": [
        ("so_title", "text"),
        ("so_sub", "text"),
        ("so_seconds", "number"),
        ("show_clip", "checkbox"),
        ("clip_max_s", "number"),
        ("clip_muted", "checkbox"),
    ],
    "leaderboard": [
        ("lb_title", "text"),
        ("metric", "select", ["bits", "gift_subs", "subs", "donations", "raids", "chat", "redeems", "watch_streaks"]),
        ("period", "select", ["session", "today", "week", "month", "all"]),
        ("max_rows", "number"),
        ("row_format", "text"),
        ("value_format", "text"),
        ("empty_text", "text"),
        ("skip_names", "text"),
        ("skip_hidden", "checkbox"),
        ("refresh_s", "number"),
        ("first_color", "color"),
    ],
    "credits": [
        ("period", "select", ["session", "today", "week", "month", "all"]),
        ("credits_title", "text"),
        ("end_text", "text"),
        ("no_names_text", "text"),
        ("skip_names", "text"),
        ("skip_hidden", "checkbox"),
        ("scroll_speed", "number"),
        ("loop", "checkbox"),
        ("show_amounts", "checkbox"),
        ("auto_start", "checkbox"),
        ("heading_color", "color"),
        ("heading_size", "number"),
    ],
    "train_meter": [
        ("train_title", "text"),
        ("window_s", "number"),
        ("per_level", "number"),
        ("hide_when_idle", "checkbox"),
        ("level_format", "text"),
        ("count_format", "text"),
        ("done_format", "text"),
        ("bar_color", "color"),
        ("track_color", "color"),
        ("timer_color", "color"),
    ],
    "emote_rain": [
        ("motion", "select", ["fall", "bounce", "float"]),
        ("emote_size", "number"),
        ("per_message", "number"),
        ("burst_count", "number"),
        ("emote_duration_s", "number"),
        ("max_on_screen", "number"),
        ("rain_kick", "checkbox"),
        ("rain_7tv", "checkbox"),
        ("rain_bttv", "checkbox"),
        ("rain_ffz", "checkbox"),
        ("burst_emotes", "text"),
    ],
    "confetti": [
        ("particle_count", "number"),
        ("duration_s", "number"),
        ("spread", "number"),
        ("origin", "select", ["sides", "center", "top"]),
        ("particle_size", "number"),
        ("gravity", "number"),
        ("colors", "text"),
    ],
    "poll": [
        ("style", "select", ["bars", "inside", "cards"]),
        ("title", "text"),
        ("foot_text", "text"),
        ("show_keywords", "checkbox"),
        ("show_rank", "checkbox"),
        ("show_total", "checkbox"),
        ("bar_height", "number"),
        ("bar_radius", "number"),
        ("bar_color_2", "color"),
        ("highlight_leader", "checkbox"),
        ("animate_bars", "checkbox"),
        ("winner_effect", "select", ["glow", "pulse", "none"]),
        ("dim_losers", "checkbox"),
        ("panel_shadow", "checkbox"),
        ("layout", "select", ["vertical", "horizontal"]),
        ("display_mode", "select", ["bars", "text"]),
        ("max_items", "number"),
        ("rotator_enabled", "checkbox"),
        ("rotator_seconds", "number"),
        ("rotator_animation", "select", ["slide horizontal", "slide vertical", "fade", "none"]),
        ("rotator_animation_ms", "number"),
        ("show_timer", "checkbox"),
        ("show_timer_bar", "checkbox"),
        ("show_counts", "checkbox"),
        ("show_percent", "checkbox"),
        ("winner_mode", "select", ["highlight", "winner_only"]),
        ("autohide_seconds", "number"),
        ("font_size", "number"),
        ("color", "color"),
        ("font_family", "select", "fonts"),
        ("font_weight", "select", ["normal", "bold"]),
        ("row_gap", "number"),
        ("background_color", "color"),
        ("bar_color", "color"),
        ("track_color", "color"),
        ("winner_color", "color"),
    ],
    "prediction": [
        ("title", "text"),
        ("show_timer", "checkbox"),
        ("show_timer_bar", "checkbox"),
        ("show_points", "checkbox"),
        ("show_users", "checkbox"),
        ("show_percent", "checkbox"),
        ("show_ratio", "checkbox"),
        ("show_top", "checkbox"),
        ("show_total", "checkbox"),
        ("foot_text", "text"),
        ("locked_text", "text"),
        ("won_text", "text"),
        ("refund_text", "text"),
        ("autohide_seconds", "number"),
        ("font_size", "number"),
        ("color", "color"),
        ("font_family", "select", "fonts"),
        ("font_weight", "select", ["normal", "bold"]),
        ("row_gap", "number"),
        ("background_color", "color"),
        ("color_1", "color"),
        ("color_2", "color"),
        ("extra_colors", "text"),
        ("track_color", "color"),
        ("winner_color", "color"),
        ("bar_height", "number"),
        ("bar_radius", "number"),
        ("winner_effect", "select", ["glow", "pulse", "none"]),
        ("dim_losers", "checkbox"),
        ("animate_bars", "checkbox"),
        ("panel_shadow", "checkbox"),
    ],
}


def _blank_field_defaults(element: Dict[str, Any], eid: str) -> Callable[[str], Any]:
    """Look up what the block's markup uses for a setting that was left empty.

    Source Settings wins over the markup's own default, so an empty setting has to be
    stored as that same default: a 0 would hide the text or the rows. The markup is made
    only when a setting is empty. ``None`` when the markup doesn't read the setting.
    """
    markup: List[str] = []

    def find(key: str) -> Any:
        if not markup:
            props = element.get("props")
            markup.append(_render_element({**element, "props": props if isinstance(props, dict) else {}}))
        found = re.search(r"(?<!\w)" + re.escape(f"{eid}_{key}|default("), markup[0])
        if not found:
            return None
        try:
            return json.JSONDecoder().raw_decode(markup[0], found.end())[0]
        except ValueError:
            return None

    return find


def _append_widget_config_fields(
    elements_out: List[Dict[str, Any]],
    element: Dict[str, Any],
    eid: str,
) -> None:
    """Expose widget-specific props in Source Settings when the checkbox is on."""
    etype = (element.get("type") or "").lower()
    fields = _WIDGET_CONFIG_FIELDS.get(etype)
    if not fields:
        return
    props = element.get("props") if isinstance(element.get("props"), dict) else {}
    label_base = str(element.get("id") or eid)
    # Shared style props (color, font size, ...) may already be exported above.
    taken = {row.get("id") for row in elements_out}
    section = ""
    blank_default = _blank_field_defaults(element, eid)
    for key, kind, *extra in fields:
        if etype == "hype_cup":
            section = group_start(key) or section
        if not _expose_field(element, key):
            continue
        if key not in props and key in _LATER_WIDGET_KEYS.get(etype, ()):
            continue
        if f"{eid}_{key}" in taken:
            continue
        value = props.get(key)
        if value is None and kind != "number":
            # Never set (the setting is newer than the block), which isn't the same as off.
            value = blank_default(key)
            if kind == "checkbox" and isinstance(value, str):
                value = value == "true"
        if kind == "number":
            try:
                stored: Any = float(value)
            except (TypeError, ValueError):
                fallback = blank_default(key)
                stored = fallback if type(fallback) in (int, float) else 0
        elif kind == "checkbox":
            stored = bool(value)
        else:
            stored = "" if value is None else str(value)
        # The Archipelago console's props carry an internal "ap_" prefix; labels leave it out.
        words = (key[len("ap_"):] if etype == "archipelago_feed" and key.startswith("ap_") else key).replace("_", " ")
        words = _EMOTE_SERVICE_WORDS.get(key, words)
        field = {
            "type": kind,
            "id": f"{eid}_{key}",
            "label": f"{label_base} {words}",
            "value": stored,
            "description": f"{words if key in _EMOTE_SERVICE_WORDS else words.title()} for '{label_base}'.",
        }
        if etype == "hype_cup":
            # Too many settings for one list: a section per event and topic, with plain labels.
            if section:
                elements_out.append({"type": "separator", "label": f"{label_base}: {section}"})
                section = ""
            field["label"] = field_label(key)
            field["description"] = f"{field_label(key)} ({label_base})."
        elif etype in KIT_FIELDS and key in KIT_LABELS:
            field["label"] = f"{label_base}: {KIT_LABELS[key]}"
            field["description"] = f"{KIT_LABELS[key]} ({label_base})."
        elif setting_name(etype, key):
            field["label"] = f"{label_base}: {setting_name(etype, key)}"
            field["description"] = f"{setting_name(etype, key)} ({label_base})."
        if kind == "select" and extra and list(extra[0]) == list(_CSS_EASINGS):
            field["label"] = f"{label_base}: how the spin slows down" if etype == "wheel" else f"{label_base}: how it moves"
            field["description"] = _easing_description(f"'{label_base}'" + (" spins" if etype == "wheel" else ""))
        if kind == "select" and extra:
            if extra[0] == "fonts":
                # Source Settings fills the list with the overlay's own and the bundled fonts.
                field["options_from"] = "fonts"
                field["own_fonts"] = True  # this overlay can load fonts from its own media folder
                field["options"] = []
                if key.endswith("font_family"):
                    field["value"] = resolve_font_filename(str(stored)) or stored
            else:
                field["options"] = list(extra[0])
        elements_out.append(field)


_EMOTE_SERVICE_WORDS = {"rain_kick": "Kick emotes", "rain_7tv": "7TV emotes", "rain_bttv": "BetterTTV emotes", "rain_ffz": "FrankerFaceZ emotes"}


def _clone_dynamic_controls(dc: Dict[str, Any]) -> Dict[str, Any]:
    """Sanitize dynamic_controls for public template JSON."""
    out: Dict[str, Any] = {"elements": []}
    for row in dc.get("elements") or []:
        if not isinstance(row, dict):
            continue
        cleaned = dict(row)
        ctype = str(cleaned.get("type") or "button").strip()
        cleaned["type"] = ctype
        if not cleaned.get("id"):
            continue
        if ctype == "counter_control":
            cleaned["action"] = str(cleaned.get("action") or "counter_adjust").strip()
            try:
                step = int(cleaned.get("step", 1))
            except (TypeError, ValueError):
                step = 1
            cleaned["step"] = max(1, step)
            for obsolete in ("operation", "button_text", "delta"):
                cleaned.pop(obsolete, None)
        elif ctype == "timer_control":
            cleaned["action"] = "timer_control"
            cleaned["target_timer_id"] = str(cleaned.get("target_timer_id") or "")
            for obsolete in ("operation", "button_text", "delta", "step"):
                cleaned.pop(obsolete, None)
        elif not cleaned.get("action"):
            cleaned["action"] = _slugify_id(str(cleaned.get("id")))
        out["elements"].append(cleaned)
    return out


def _normalize_model_font_families(model: Dict[str, Any]) -> None:
    """Resolve font labels (e.g. Renogare) to filenames in element props.

    The file name of a font in the overlay's own media folder becomes that file's address.
    """
    template = str(model.get("template_name") or "")
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        props = el.get("props")
        if not isinstance(props, dict):
            continue
        for key in ("font_family", "result_font_family"):
            raw = str(props.get(key) or "").strip()
            if not raw:
                continue
            resolved = resolve_font_filename(raw) or template_font_url(template, raw)
            if resolved:
                props[key] = resolved


def ensure_spore_template_logger(html: str, template_name: str) -> str:
    """Load template_logger.js and init it with the overlay's real name.

    Recompiles replace a stale boilerplate name (``instant_alert`` /
    ``queue_alert``) or a leftover ``__TEMPLATE_NAME__`` placeholder so
    client errors land in mycelian.log under the saved template.
    """
    name = str(template_name or "untitled")
    init = (
        "<script>MycelianLog.init({ templateName: "
        + json.dumps(name)
        + " });</script>"
    )
    html = _MYCELIAN_LOG_INIT_RE.sub("", html)
    if _TEMPLATE_LOGGER_SCRIPT not in html:
        block = f"    {_TEMPLATE_LOGGER_SCRIPT}\n    {init}\n"
        if "</head>" in html:
            return html.replace("</head>", block + "</head>", 1)
        if "</body>" in html:
            return html.replace("</body>", block + "</body>", 1)
        return html + "\n" + _TEMPLATE_LOGGER_SCRIPT + "\n" + init
    return html.replace(
        _TEMPLATE_LOGGER_SCRIPT,
        _TEMPLATE_LOGGER_SCRIPT + "\n    " + init,
        1,
    )


def migrate_rules(model: Dict[str, Any], existing_html: Optional[str] = None) -> None:
    """
    Old rules (bindings) become rules on the feed model before a compile or save.

    When "When an alert is already playing" changed since ``existing_html`` was built, rules
    that listen only to the other alert move to the one this overlay now gets first (as the
    editor does when the setting changes), so they keep running.
    """
    if not isinstance(model, dict) or model.get("legacy"):
        return
    from .data_feed_registry import migrate_alert_feeds, migrate_bindings_to_feeds

    system = "instant" if str(model.get("alert_system") or "queue") == "instant" else "queue"
    if existing_html and html_alert_system(existing_html) not in (None, system):
        migrate_alert_feeds(model, system)
    migrate_bindings_to_feeds(model)


def compile_model(
    model: Dict[str, Any],
    *,
    existing_html: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Compile an editor model into ``(html_text, json_config)``.

    Args:
        model: The editor sidecar dict (see ``modules/spore_studio/__init__.py``).
        existing_html: Current contents of ``templates/{name}.html`` if any.
            The user block (everything between ``SPORE_STUDIO:user-begin`` /
            ``-end``) becomes ``model["advanced_js"]`` (even when empty); it is
            only kept from this HTML when the model has no ``advanced_js`` key.
            Structural deltas the user made outside the auto/dom
            blocks are kept. When None, or when it was built for the other
            alert system, we start from the boilerplate matching
            ``model["alert_system"]``.

    Returns:
        Tuple of HTML string and JSON config dict, both ready to write.
    """
    if isinstance(model, dict) and not model.get("legacy"):
        from .data_feed_registry import (
            migrate_counter_rules,
            migrate_legacy_element_types,
            migrate_model_feeds,
        )

        migrate_model_feeds(model)
        migrate_legacy_element_types(model)
        migrate_counter_rules(model)
        migrate_rules(model, existing_html)

    alert_system = str(model.get("alert_system") or "queue")
    base_html = existing_html if existing_html else _load_boilerplate(alert_system)
    if existing_html and html_alert_system(existing_html) not in (None, alert_system):
        # "When an alert is already playing" changed since the last save: rebuild on the
        # other boilerplate. Advanced JS is in the model (or read from existing_html below).
        base_html = _load_boilerplate(alert_system)

    template_name = re.sub(r"[{}<>\r\n]", "", str(model.get("template_name") or "untitled"))
    base_html = base_html.replace("__TEMPLATE_NAME__", template_name)

    _normalize_model_font_families(model)
    elements = model.get("elements") or []
    font_css, font_map = _compile_spore_font_css(elements)
    dom_html = _render_dom_tree(elements, font_map=font_map)

    bindings = compile_bindings(elements)
    # The editor always sends advanced_js, so it is the source of truth (even when cleared).
    has_user_js = "advanced_js" in model
    advanced_js = _neutralize_user_markers(str(model.get("advanced_js") or "").rstrip())

    base_html = inject_data_runtime_block(base_html)
    base_html = inject_overlay_recovery(base_html)

    out_html = _replace_block(base_html, _DOM_BEGIN, _DOM_END, dom_html)

    data_js = compile_spore_data_features(model)
    auto_parts = [bindings["js"]]
    if data_js.strip():
        auto_parts.append(data_js)
    auto_replacement = "\n\n".join(auto_parts)
    out_html = _replace_block(out_html, _AUTO_BEGIN, _AUTO_END, auto_replacement)

    if existing_html and not has_user_js:
        existing_user = extract_user_js(existing_html)
        if existing_user:
            advanced_js = existing_user
    if has_user_js or advanced_js:
        out_html = _replace_block(out_html, _USER_BEGIN, _USER_END, _wrap_user_raw(advanced_js))

    style_parts: List[str] = []
    if font_css.strip():
        style_parts.append(font_css.strip())
    if bindings["css"].strip():
        style_parts.append(bindings["css"].strip())
    exposed_css = _exposed_style_css(elements)
    if exposed_css:
        style_parts.append(exposed_css)
    if any(
        isinstance(el, dict) and (el.get("type") or "").lower() == "image"
        for el in elements
    ):
        style_parts.append(EMPTY_IMAGE_CSS)
    block_css = block_style.style_rules(elements, _slugify_id, _bound_css_value, element_scale)
    if block_css:
        style_parts.append(block_css)
    if uses_stacks(elements):
        style_parts.append(STACK_CSS)
        for el in elements:
            rule = isinstance(el, dict) and bound_rule(
                el, _slugify_id(el.get("id")), lambda key, el=el: _field_bound(el, key), _style_jinja_value
            )
            if rule:
                style_parts.append(rule)
    json_config = _derived_json_config(model)
    head_parts: List[str] = []
    if style_parts:
        head_parts.append(
            '<style id="spore-studio-styles">\n'
            + "\n\n".join(style_parts)
            + "\n</style>"
        )
    config_script = _config_cache_script(json_config)
    if config_script:
        head_parts.append(config_script)
    out_html = _replace_block(out_html, _STYLES_BEGIN, _STYLES_END, "\n".join(head_parts))

    if any(
        isinstance(el, dict) and (el.get("type") or "").lower() == "qr"
        for el in elements
    ):
        qr_tag = '<script src="/assets/default_assets/spore_studio/qrcode.js"></script>'
        if qr_tag not in out_html:
            out_html = out_html.replace("</head>", qr_tag + "\n</head>", 1)
    if uses_shrinking(elements) and STACK_SCRIPT not in out_html:
        out_html = out_html.replace("</head>", STACK_SCRIPT + "\n</head>", 1)

    out_html = inject_overlay_recovery(out_html)
    out_html = ensure_spore_template_logger(out_html, str(template_name))
    return out_html, json_config


_CANVAS_FIELD_PATHS: Dict[str, Tuple[str, ...]] = {
    "DesignWidth": ("design", "width"),
    "DesignHeight": ("design", "height"),
    "TemplateTitle": ("title",),
    "Duration": ("duration_seconds",),
    "Queued": ("queued",),
}
_RANGE_FIELD_RE = re.compile(r"_range_(\d+)_(min|max|src)$")


def _element_field_path(element: Dict[str, Any], field_id: str) -> Optional[Tuple[Any, ...]]:
    """Where a Source Settings field of ``element`` lives in the element model."""
    eid = _slugify_id(element.get("id"))
    etype = str(element.get("type") or "container").lower()
    if field_id == (_element_var(element, "text_var", eid + "Text")):
        return ("props", "text")
    if field_id == (_element_var(element, "src_var", eid + "Src")):
        return ("props", "src")
    if field_id == (_element_var(element, "audio_src_var", eid + "AudioSrc")):
        return ("props", "audio_src")
    if not field_id.startswith(eid + "_"):
        return None
    if field_id == counter_image_default_src_id(eid):
        return ("counter_src", "default_src")
    rng = _RANGE_FIELD_RE.search(field_id)
    if rng and field_id == f"{eid}_range_{rng.group(1)}_{rng.group(2)}":
        return ("counter_src", "ranges", int(rng.group(1)), rng.group(2))
    if field_id == counter_format_config_id(eid) and etype in _TEXT_LIKE_TYPES:
        mode = _effective_text_mode(element)
        if mode == "counter":
            return ("counter", "format")
        if mode == "data_display":
            return ("data_display", "format")
    if etype == "progress_bar" and field_id == progress_bar_max_config_id(eid):
        return ("progress_source", "max")
    if etype == "progress_bar" and field_id == progress_bar_max_kind_config_id(eid):
        return ("progress_source", "max_kind")
    return ("props", field_id[len(eid) + 1:])


def source_settings_field_targets(model: Dict[str, Any]) -> Dict[str, Tuple[Optional[int], Tuple[Any, ...]]]:
    """Map each Source Settings field the model exports to where its value lives.

    Returns ``{field_id: (element_index_or_None, path)}``; ``None`` means a model-level
    value (canvas size, title, duration, queued). Used to pull Source Settings edits
    back into the editor model when a template is opened (save regenerates the config
    from the model).
    """
    targets: Dict[str, Tuple[Optional[int], Tuple[Any, ...]]] = {
        fid: (None, path) for fid, path in _CANVAS_FIELD_PATHS.items()
    }
    base = {k: v for k, v in model.items() if k not in ("elements", "streamdeck_options", "dynamic_controls")}
    for index, element in enumerate(model.get("elements") or []):
        if not isinstance(element, dict) or element.get("legacy"):
            continue
        cfg = _derived_json_config(dict(base, elements=[json.loads(json.dumps(element))]))
        for row in cfg.get("elements") or []:
            fid = row.get("id") if isinstance(row, dict) else None
            if not fid or fid in _CANVAS_FIELD_PATHS:
                continue
            path = _element_field_path(element, str(fid))
            if path is not None:
                targets.setdefault(str(fid), (index, path))
    return targets


def _jinja_literal(value: Any) -> Optional[str]:
    """A Jinja literal for a scalar config value, or None when it has no simple literal."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value) if math.isfinite(value) else None
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return None


def _config_cache_script(json_config: Dict[str, Any]) -> str:
    """``window.__sporeConfigCache``: every Source Settings value, as the overlay renders it.

    The "Source Settings field" data source (``config.<id>``) reads this cache. Values are
    filled in at render time with ``|tojson``, which escapes ``<`` / ``>`` / ``&`` so a value
    can't close the script.
    """
    entries: List[str] = []
    for row in json_config.get("elements") or []:
        if not isinstance(row, dict) or "id" not in row or "value" not in row:
            continue
        fid = str(row["id"])
        literal = _jinja_literal(row["value"])
        if literal is None or not _JINJA_IDENT_RE.match(fid):
            continue
        entries.append(f"{json.dumps(fid)}: {{{{ {fid}|default({literal})|tojson }}}}")
    if not entries:
        return ""
    return (
        '<script id="spore-config-cache">window.__sporeConfigCache = '
        "Object.assign(window.__sporeConfigCache || {}, {"
        + ", ".join(entries)
        + "});</script>"
    )


def _neutralize_user_markers(js: str) -> str:
    """Advanced JS can't contain the block markers, or the next save would cut the block short."""
    return js.replace(_USER_BEGIN, "// (SPORE_STUDIO user-begin marker)").replace(
        _USER_END, "// (SPORE_STUDIO user-end marker)"
    )


# The overlay is served through Jinja, so Advanced JS is wrapped in a raw block: `{{`,
# `{%` and `{#` in user code reach the page unchanged. The wrapper lines are JS comments,
# so the unrendered file (checker, js-context) is still valid JavaScript.
_USER_RAW_OPEN = "// {% raw %}"
_USER_RAW_CLOSE = "// {% endraw %}"
# An `endraw` tag inside the user code would end the raw block early: close the block,
# print the `{%` through Jinja and reopen it.
_USER_RAW_ENDRAW_RE = re.compile(r"\{%(?=[-+]?\s*endraw\b)")
_USER_RAW_ENDRAW_ESC = '{% endraw %}{{ "{%" }}{% raw %}'


def _wrap_user_raw(js: str) -> str:
    """Wrap Advanced JS in ``{% raw %}`` so Jinja leaves it alone (empty stays empty)."""
    if not js.strip():
        return js
    body = _USER_RAW_ENDRAW_RE.sub(lambda _m: _USER_RAW_ENDRAW_ESC, js)
    return _USER_RAW_OPEN + "\n" + body + "\n" + _USER_RAW_CLOSE


def _unwrap_user_raw(block: str) -> str:
    """Undo :func:`_wrap_user_raw`; blocks saved before the wrapper come back unchanged."""
    lines = block.strip().split("\n")
    if len(lines) < 2 or lines[0].strip() != _USER_RAW_OPEN or lines[-1].strip() != _USER_RAW_CLOSE:
        return block
    return "\n".join(lines[1:-1]).replace(_USER_RAW_ENDRAW_ESC, "{%")


def extract_user_js(html_text: str) -> str:
    """Public helper exposing the user-block extraction for round-tripping."""
    return _unwrap_user_raw(_extract_block(html_text, _USER_BEGIN, _USER_END).strip()).strip()
