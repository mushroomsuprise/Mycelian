# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""OBS connector action catalog — operations and argument metadata for the Connectors UI.

Scene/source names populate from :mod:`modules.obs_service` snapshots at UI time.
"""

from __future__ import annotations

from typing import Any, Dict, List

# OBS scene item transform — snake_case kwargs map to OBS camelCase in obs_service.

_TRANSFORM_FIELDS: List[Dict[str, Any]] = [
    {
        "name": "merge_with_current_transform",
        "type": "text",
        "label": "Merge with current transform",
        "control": "select",
        "options": {"1": "Yes (recommended)", "0": "No — only supplied fields"},
    },
    {"name": "position_x", "type": "text", "label": "positionX"},
    {"name": "position_y", "type": "text", "label": "positionY"},
    {"name": "rotation", "type": "text", "label": "rotation"},
    {"name": "scale_x", "type": "text", "label": "scaleX"},
    {"name": "scale_y", "type": "text", "label": "scaleY"},
    {"name": "alignment", "type": "text", "label": "alignment (OBS align int)"},
    {
        "name": "bounds_type",
        "type": "text",
        "label": "boundsType (e.g. OBS_BOUNDS_NONE)",
    },
    {
        "name": "bounds_alignment",
        "type": "text",
        "label": "boundsAlignment",
    },
    {"name": "bounds_width", "type": "text", "label": "boundsWidth"},
    {"name": "bounds_height", "type": "text", "label": "boundsHeight"},
    {"name": "crop_left", "type": "text", "label": "cropLeft"},
    {"name": "crop_top", "type": "text", "label": "cropTop"},
    {"name": "crop_right", "type": "text", "label": "cropRight"},
    {"name": "crop_bottom", "type": "text", "label": "cropBottom"},
    {"name": "width", "type": "text", "label": "width"},
    {"name": "height", "type": "text", "label": "height"},
]

_FILTER_ARGS: List[Dict[str, Any]] = [
    {"name": "source_name", "type": "text", "label": "Source or scene", "control": "select", "dynamic": "source"},
    {"name": "filter_name", "type": "text", "label": "Filter", "control": "select", "dynamic": "filter",
     "source_arg": "source_name"},
]

OBS_CONNECTOR_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "set_program_scene",
        "label": "OBS — Set program scene",
        "description": "Switch OBS program (live) output scene.",
        "args": [
            {
                "name": "scene_name",
                "type": "text",
                "label": "Scene",
                "control": "select",
                "dynamic": "scene",
            },
        ],
    },
    {
        "id": "set_preview_scene",
        "label": "OBS — Set preview scene",
        "description": "Switch studio-mode preview scene.",
        "args": [
            {
                "name": "scene_name",
                "type": "text",
                "label": "Scene",
                "control": "select",
                "dynamic": "scene",
            },
        ],
    },
    {
        "id": "set_source_enabled",
        "label": "OBS — Show/hide scene item",
        "description": "Enable or disable a source within a scene.",
        "args": [
            {
                "name": "scene_name",
                "type": "text",
                "label": "Scene",
                "control": "select",
                "dynamic": "scene",
            },
            {
                "name": "source_name",
                "type": "text",
                "label": "Source",
                "control": "select",
                "dynamic": "scene_item",
                "scene_arg": "scene_name",
            },
            {
                "name": "enabled",
                "type": "text",
                "label": "Visible",
                "control": "select",
                "options": {"true": "Show", "false": "Hide"},
            },
            {
                "name": "search_offset",
                "type": "text",
                "label": "Item search offset",
                "hint": "Use when duplicate sources exist (usually 0 or empty).",
            },
        ],
    },
    {
        "id": "toggle_source",
        "label": "OBS — Toggle scene item visibility",
        "description": "Flip enabled state for a scene item.",
        "args": [
            {
                "name": "scene_name",
                "type": "text",
                "label": "Scene",
                "control": "select",
                "dynamic": "scene",
            },
            {
                "name": "source_name",
                "type": "text",
                "label": "Source",
                "control": "select",
                "dynamic": "scene_item",
                "scene_arg": "scene_name",
            },
            {
                "name": "search_offset",
                "type": "text",
                "label": "Item search offset",
            },
        ],
    },
    {
        "id": "set_source_transform",
        "label": "OBS — Set scene item transform",
        "description": "Updates transform/crop fields. Uses merge unless merge_with_current=no.",
        "args": [
            {
                "name": "scene_name",
                "type": "text",
                "label": "Scene",
                "control": "select",
                "dynamic": "scene",
            },
            {
                "name": "source_name",
                "type": "text",
                "label": "Source",
                "control": "select",
                "dynamic": "scene_item",
                "scene_arg": "scene_name",
            },
            {
                "name": "search_offset",
                "type": "text",
                "label": "Item search offset",
            },
            *_TRANSFORM_FIELDS,
        ],
    },
    {
        "id": "set_input_mute",
        "label": "OBS — Set input mute",
        "description": "Mute or unmute an audio input.",
        "args": [
            {
                "name": "input_name",
                "type": "text",
                "label": "Input",
                "control": "select",
                "dynamic": "input",
            },
            {
                "name": "muted",
                "type": "text",
                "label": "Muted",
                "control": "select",
                "options": {"true": "Muted", "false": "Unmuted"},
            },
        ],
    },
    {
        "id": "toggle_input_mute",
        "label": "OBS — Toggle input mute",
        "description": "Toggle mute for an audio input.",
        "args": [
            {
                "name": "input_name",
                "type": "text",
                "label": "Input",
                "control": "select",
                "dynamic": "input",
            },
        ],
    },
    {
        "id": "start_stream",
        "label": "OBS — Start stream",
        "description": "Start OBS streaming.",
        "args": [],
    },
    {
        "id": "stop_stream",
        "label": "OBS — Stop stream",
        "description": "Stop OBS streaming.",
        "args": [],
    },
    {
        "id": "toggle_stream",
        "label": "OBS — Toggle stream",
        "description": "Toggle OBS streaming output.",
        "args": [],
    },
    {
        "id": "start_record",
        "label": "OBS — Start recording",
        "description": "Start OBS recording.",
        "args": [],
    },
    {
        "id": "stop_record",
        "label": "OBS — Stop recording",
        "description": "Stop OBS recording.",
        "args": [],
    },
    {
        "id": "toggle_record",
        "label": "OBS — Toggle recording",
        "description": "Toggle OBS recording.",
        "args": [],
    },
    {
        "id": "set_filter_enabled",
        "label": "OBS — Turn filter on/off",
        "description": "Enable or disable a filter on a source or scene.",
        "args": [*_FILTER_ARGS, {"name": "enabled", "type": "text", "label": "Filter", "control": "select",
                                 "options": {"true": "On", "false": "Off"}}],
    },
    {
        "id": "toggle_filter",
        "label": "OBS — Toggle filter",
        "description": "Flip a filter between on and off.",
        "args": list(_FILTER_ARGS),
    },
    {
        "id": "set_filter_settings",
        "label": "OBS — Change filter settings",
        "description": "Write filter settings as JSON, e.g. {\"opacity\": 0.5} for a Color Correction filter. "
                       "Placeholders work inside the JSON.",
        "args": [*_FILTER_ARGS,
                 {"name": "settings", "type": "text", "label": "Settings (JSON)", "default": "{}"},
                 {"name": "overlay", "type": "text", "label": "Keep other settings", "control": "select",
                  "options": {"1": "Yes (only change these keys)", "0": "No (reset the rest to defaults)"}}],
    },
    {
        "id": "media_action",
        "label": "OBS — Media source control",
        "description": "Play, pause, restart or stop a Media Source (or move in a VLC playlist).",
        "args": [
            {"name": "input_name", "type": "text", "label": "Media source", "control": "select", "dynamic": "input"},
            {"name": "media_action", "type": "text", "label": "Action", "control": "select",
             "options": {"play": "Play", "pause": "Pause", "restart": "Restart", "stop": "Stop",
                         "next": "Next (playlist)", "previous": "Previous (playlist)"}},
        ],
    },
    {
        "id": "start_replay_buffer",
        "label": "OBS — Start replay buffer",
        "description": "Start the replay buffer (enable it in OBS Settings → Output → Replay Buffer).",
        "args": [],
    },
    {
        "id": "stop_replay_buffer",
        "label": "OBS — Stop replay buffer",
        "description": "Stop the replay buffer.",
        "args": [],
    },
    {
        "id": "toggle_replay_buffer",
        "label": "OBS — Toggle replay buffer",
        "description": "Start or stop the replay buffer.",
        "args": [],
    },
    {
        "id": "save_replay_buffer",
        "label": "OBS — Save replay",
        "description": "Save the last seconds held by the replay buffer to a file. The \"OBS replay saved\" "
                       "trigger fires with the file path.",
        "args": [],
    },
    {
        "id": "instant_replay",
        "label": "OBS — Instant replay",
        "description": "Save the replay buffer and play it on Instant replay overlay blocks. Needs OBS on this "
                       "computer with the replay buffer running; MP4 or Fragmented MP4 recordings play best.",
        "args": [{"name": "mode", "type": "text", "label": "Replay", "control": "select",
                  "options": {"save": "Save a new replay", "last": "Play the last saved replay"}}],
    },
    {
        "id": "start_virtual_cam",
        "label": "OBS — Start virtual camera",
        "description": "Start the OBS virtual camera.",
        "args": [],
    },
    {
        "id": "stop_virtual_cam",
        "label": "OBS — Stop virtual camera",
        "description": "Stop the OBS virtual camera.",
        "args": [],
    },
    {
        "id": "toggle_virtual_cam",
        "label": "OBS — Toggle virtual camera",
        "description": "Start or stop the OBS virtual camera.",
        "args": [],
    },
    {
        "id": "set_studio_mode",
        "label": "OBS — Studio mode on/off",
        "description": "Turn Studio Mode on or off.",
        "args": [{"name": "enabled", "type": "text", "label": "Studio mode", "control": "select",
                  "options": {"true": "On", "false": "Off"}}],
    },
    {
        "id": "studio_transition",
        "label": "OBS — Studio mode transition",
        "description": "Send the preview scene to program (the Transition button). Needs Studio Mode on.",
        "args": [],
    },
    {
        "id": "save_screenshot",
        "label": "OBS — Save screenshot",
        "description": "Save a screenshot of a source or scene. The path is on the computer running OBS; "
                       "a folder gets a timestamped file name, and {timestamp} works inside a file name.",
        "args": [
            {"name": "source_name", "type": "text", "label": "Source or scene", "control": "select",
             "dynamic": "source"},
            {"name": "file_path", "type": "text", "label": "Folder or file path"},
            {"name": "image_format", "type": "text", "label": "Format", "control": "select",
             "options": {"png": "PNG", "jpg": "JPG", "webp": "WebP", "bmp": "BMP"}},
            {"name": "width", "type": "text", "label": "Width (optional)"},
            {"name": "height", "type": "text", "label": "Height (optional)"},
        ],
    },
    {
        "id": "set_text",
        "label": "OBS — Set text source text",
        "description": "Change the text of a Text (GDI+ / FreeType 2) source. Placeholders work.",
        "args": [
            {"name": "input_name", "type": "text", "label": "Text source", "control": "select", "dynamic": "input"},
            {"name": "text", "type": "text", "label": "Text"},
        ],
    },
]


def obs_connector_catalog_by_id() -> Dict[str, Dict[str, Any]]:
    return {entry["id"]: entry for entry in OBS_CONNECTOR_CATALOG}
