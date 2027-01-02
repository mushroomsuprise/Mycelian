# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Field schemas for connector actions, shared by the editor's render, save and edit-load.

Each simple action type is described by a list of ``Field``\\ s. The editor draws them,
writes every visible field's default into the config as soon as it is shown (so what you
see is what gets saved), drops keys of fields that are hidden (so switching a mode never
leaves stale values behind), and converts the config to and from the action's dataclass
fields. Types marked ``custom`` (template control, Discord, OBS, game hooks) have their
own builders in ``connector_editor`` but still use ``config_to_kwargs`` /
``action_to_config`` from here.

No NiceGUI import: this module is unit-tested on its own.
"""

from __future__ import annotations

import dataclasses
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

Options = Union[Dict[str, str], Callable[[dict], Dict[str, str]]]


@dataclass
class Field:
    key: str
    label: str
    kind: str = "text"  # text | textarea | number | select | toggle | json | targets | pills | slider
    default: Any = ""
    options: Optional[Options] = None
    variables: bool = False  # offers the insert-variable button and is substituted at runtime
    preview: bool = False  # shows a live preview with example values
    show: Optional[Callable[[dict], bool]] = None
    width: str = "full"  # full | half | third
    unit: str = ""
    help: str = ""
    placeholder: str = ""
    required: bool = False
    rerender: bool = False  # other fields depend on this one
    min: Optional[float] = None
    max: Optional[float] = None
    step: Optional[float] = None
    integer: bool = False
    strict: bool = True  # select: replace a stored value that is not one of the options
    clears: Tuple[str, ...] = ()  # keys to forget when this field changes

    def visible(self, cfg: dict) -> bool:
        return self.show is None or bool(self.show(cfg))

    def option_map(self, cfg: dict) -> Dict[str, str]:
        if self.options is None:
            return {}
        return dict(self.options(cfg) if callable(self.options) else self.options)


@dataclass
class ActionSpec:
    value: str
    label: str
    group: str
    icon: str  # material icon or service brand key
    hint: str = ""
    fields: List[Field] = field(default_factory=list)
    custom: bool = False
    warning: str = ""


def _is(key: str, *values: str) -> Callable[[dict], bool]:
    return lambda cfg: str(cfg.get(key, "")) in values


def _not(key: str, *values: str) -> Callable[[dict], bool]:
    return lambda cfg: str(cfg.get(key, "")) not in values


# ---------------------------------------------------------------------------
#  Option providers (runtime lists are looked up lazily)
# ---------------------------------------------------------------------------


def _alert_type_options(_cfg: dict) -> Dict[str, str]:
    try:
        from ..connector_variables import ALERT_TYPES

        return {v: label for v, label in ALERT_TYPES}
    except Exception:
        return {
            "bit": "Bits", "sub": "Subscription", "resub": "Resub", "giftsub": "Gift sub", "streak": "Watch streak",
            "donation": "Donation", "raid": "Raid", "follow": "Follow", "point": "Channel Points",
        }


_OPTION_CACHE: Dict[str, Tuple[float, Dict[str, str]]] = {}
_OPTION_TTL = 30.0


def _cached_options(name: str, load: Callable[[], Dict[str, str]]) -> Dict[str, str]:
    """Device and app lists shell out on some platforms; reuse them for a short while."""
    now = time.monotonic()
    hit = _OPTION_CACHE.get(name)
    if hit and now - hit[0] < _OPTION_TTL:
        return dict(hit[1])
    try:
        opts = dict(load() or {})
    except Exception:
        opts = {}
    _OPTION_CACHE[name] = (now, opts)
    return dict(opts)


def _audio_device_options(cfg: dict) -> Dict[str, str]:
    from ..audio_targets import get_available_audio_devices, with_saved_device

    devices = _cached_options("audio_devices", get_available_audio_devices) or {"": "Default device"}
    return with_saved_device(devices, str((cfg or {}).get("target_device") or ""))


def _audio_app_options(_cfg: dict) -> Dict[str, str]:
    def load() -> Dict[str, str]:
        from ..audio_targets import get_available_applications

        return get_available_applications()

    return _cached_options("audio_apps", load)


def _audio_mode_options(cfg: dict) -> Dict[str, str]:
    if cfg.get("control_type") == "application":
        return {"set": "Set volume", "mute": "Mute", "unmute": "Unmute", "toggle_mute": "Toggle mute"}
    return {
        "set": "Set volume", "set_random": "Set a random volume", "increase": "Turn up", "decrease": "Turn down",
        "mute": "Mute", "unmute": "Unmute", "toggle_mute": "Toggle mute",
    }


def _audio_control_types() -> Dict[str, str]:
    """App volume needs Windows' per-app mixer; other systems only change devices."""
    import sys

    if sys.platform == "win32":
        return {"device": "Audio device", "application": "An app"}
    return {"device": "Audio device"}


def _poll_template_options(_cfg: dict) -> Dict[str, str]:
    def load() -> Dict[str, str]:
        from ..poll_manager import list_poll_template_names

        return {name: name for name in list_poll_template_names()}

    return _cached_options("poll_templates", load)


def _prediction_template_options(_cfg: dict) -> Dict[str, str]:
    def load() -> Dict[str, str]:
        from ..prediction_manager import list_prediction_template_names

        return {name: name for name in list_prediction_template_names()}

    return _cached_options("prediction_templates", load)


_COLOR_OPTIONS = {"primary": "Channel colour", "blue": "Blue", "green": "Green", "orange": "Orange", "purple": "Purple"}
_HTTP_METHODS = {m: m for m in ("GET", "POST", "PUT", "PATCH", "DELETE")}
_MOUSE_BUTTONS = {"left_click": "Left click", "right_click": "Right click", "middle_click": "Middle click"}


# ---------------------------------------------------------------------------
#  Specs
# ---------------------------------------------------------------------------

ACTION_GROUPS: Tuple[Tuple[str, str], ...] = (
    ("Chat & social", "forum"),
    ("Chatbot features", "smart_toy"),
    ("Twitch", "twitch"),
    ("Alerts & overlays", "notifications_active"),
    ("OBS", "obs"),
    ("Input & audio", "keyboard"),
    ("Lights & avatar", "lightbulb"),
    ("Files & web", "language"),
    ("Games", "sports_esports"),
    ("Logic & variables", "account_tree"),
)

ACTION_SPECS: Dict[str, ActionSpec] = {}


def _add(spec: ActionSpec) -> None:
    ACTION_SPECS[spec.value] = spec


_add(ActionSpec("send_chat_message", "Send chat message", "Chat & social", "chat", "Post in Twitch, YouTube or Kick chat", [
    Field("message", "Message", "textarea", variables=True, preview=True, required=True,
          placeholder="Thanks {username}!"),
    Field("reply_targets", "Send to", "targets", default=["twitch"]),
]))
_add(ActionSpec("send_announcement", "Send announcement", "Chat & social", "campaign", "Highlighted Twitch announcement", [
    Field("message", "Announcement", "textarea", variables=True, preview=True, required=True),
    Field("color", "Colour", "select", default="primary", options=_COLOR_OPTIONS, width="half"),
]))
_add(ActionSpec("send_discord_message", "Send Discord message", "Chat & social", "discord", "Post to Discord channels", [
    Field("message", "Message", "textarea", variables=True, preview=True, required=True),
], custom=True))
_add(ActionSpec("add_greeting", "Add greeting", "Chat & social", "waving_hand", "Save a custom greeting for a viewer", [
    Field("username", "Viewer name", default="{username}", variables=True, width="half", required=True),
    Field("user_id", "Viewer ID", default="{user_id}", variables=True, width="half", required=True,
          help="Later actions can use {actionN.greeting_id}, for example in Update greeting."),
    Field("greeting_text", "Greeting", "textarea", variables=True, preview=True, required=True),
    Field("greeting_enabled", "Greeting turned on", "toggle", default=True),
]))
_add(ActionSpec("update_greeting", "Update greeting", "Chat & social", "edit_note", "Change a saved greeting", [
    Field("greeting_id", "Greeting ID", variables=True, required=True, placeholder="{action1.greeting_id}",
          help="Use {actionN.greeting_id} from an earlier Add greeting action."),
    Field("greeting_text", "New greeting (leave empty to keep)", "textarea", variables=True, preview=True),
    Field("greeting_enabled", "Greeting on/off", "select", default="",
          options={"": "Don't change", "on": "Turn on", "off": "Turn off"}, width="half"),
]))
_add(ActionSpec("send_greeting", "Send greeting", "Chat & social", "record_voice_over", "Post a viewer's saved greeting", [
    Field("username", "Viewer name", default="{username}", variables=True, width="half", required=True),
    Field("user_id", "Viewer ID", default="{user_id}", variables=True, width="half", required=True),
    Field("force_send", "Send even if greeted recently", "toggle", default=True),
]))

_add(ActionSpec("twitch_shoutout", "Shoutout", "Twitch", "campaign", "Give a channel a Twitch shoutout", [
    Field("target", "Channel", default="{username}", variables=True, required=True,
          help="A Twitch name, or a variable such as {username}. You must be live; Twitch allows one shoutout "
               "every 2 minutes."),
]))
_add(ActionSpec("twitch_raid", "Start a raid", "Twitch", "groups_2", "Raid another channel", [
    Field("target", "Channel to raid", variables=True, required=True, placeholder="friendlystreamer"),
]))
_add(ActionSpec("twitch_stream_marker", "Add stream marker", "Twitch", "bookmark_add",
                "Mark this moment for highlights (you must be live)", [
    Field("description", "Description", variables=True, placeholder="{username} raided"),
]))
_add(ActionSpec("twitch_set_title", "Change stream title", "Twitch", "title", "Set a new stream title", [
    Field("title", "New title", variables=True, required=True, placeholder="Speedrunning all day!"),
]))
_add(ActionSpec("twitch_set_game", "Change category", "Twitch", "category", "Switch the stream category", [
    Field("game", "Category", variables=True, required=True, placeholder="Just Chatting",
          help="The closest Twitch category match is used."),
]))


def _sound_options(_cfg: dict) -> Dict[str, str]:
    try:
        from ..soundboard import options

        return options()
    except Exception:
        return {}


_add(ActionSpec("play_sound", "Play a sound", "Alerts & overlays", "graphic_eq", "Play a pad from your soundboard", [
    Field("operation", "What to do", "select", default="play", rerender=True,
          options={"play": "Play a sound", "stop": "Stop all soundboard sounds"}),
    Field("pad", "Sound", "select", options=_sound_options, required=True, strict=False, show=_is("operation", "play"),
          help="Add sounds with the Soundboard button (top right of the window). They play through the alerts overlay."),
]))


def _light_options(_cfg: dict) -> Dict[str, str]:
    try:
        from ..smart_lights import options

        return options()
    except Exception:
        return {}


def _vtube_options(what: str) -> Callable[[dict], Dict[str, str]]:
    def options(_cfg: dict) -> Dict[str, str]:
        try:
            from ..vtube_studio_service import ANY_ITEM, get_vtube_studio_service

            service = get_vtube_studio_service()
            if what == "hotkeys":
                return {h["id"]: h["name"] for h in service.hotkeys}
            if what == "expressions":
                return {x["file"]: x["name"].removesuffix(".exp3.json") for x in service.expressions}
            return {ANY_ITEM: "Any item (random)", **{name: name for name in service.items}}
        except Exception:
            return {}

    return options


_add(ActionSpec("set_lights", "Set lights", "Lights & avatar", "lightbulb", "Color, flash or switch your Hue, Govee and WLED lights", [
    Field("lights", "Lights", "pills", default=[], options=_light_options,
          help="Pick none to use them all. Add lights in Settings → Smart Lights."),
    Field("operation", "Do", "select", default="color", rerender=True, width="half",
          options={"color": "Set a color", "flash": "Flash", "on": "Turn on", "off": "Turn off"}),
    Field("color", "Color", variables=True, default="#8b5cf6", required=True, width="half", placeholder="#8b5cf6",
          show=_is("operation", "color", "flash"),
          help="A name (red, hot pink), a code (#8b5cf6) or random. {message} lets a viewer pick the color."),
    Field("brightness", "Brightness", "slider", default=100, min=1, max=100, unit="%", integer=True, show=_is("operation", "color", "flash")),
    Field("flashes", "Flashes", "number", default=3, min=1, max=20, integer=True, width="half", show=_is("operation", "flash"),
          help="One a second. Faster flashing can be dangerous for viewers with epilepsy."),
    Field("seconds", "Go back after", "number", default=10, min=0, max=3600, unit="seconds", width="half", show=_not("operation", "flash"),
          help="0 leaves the lights this way. A flash always goes back."),
]))
_add(ActionSpec("vtube_studio", "VTube Studio", "Lights & avatar", "face", "Press a hotkey, switch an expression or throw an item at your model", [
    Field("operation", "Do", "select", default="hotkey", rerender=True,
          options={"hotkey": "Press a hotkey", "expression": "Switch an expression", "throw": "Throw an item"}),
    Field("hotkey", "Hotkey", "select", options=_vtube_options("hotkeys"), required=True, strict=False, show=_is("operation", "hotkey"),
          help="Hotkeys of the model that is loaded now. Connect in Settings → VTube Studio to see them."),
    Field("expression", "Expression", "select", options=_vtube_options("expressions"), required=True, strict=False,
          show=_is("operation", "expression"), help="Expressions of the model that is loaded now."),
    Field("mode", "Switch it", "select", default="on", width="half", rerender=True, show=_is("operation", "expression"),
          options={"on": "On", "off": "Off", "toggle": "On or off (the other way)"}),
    Field("seconds", "Off again after", "number", default=0, min=0, max=3600, unit="seconds", width="half", help="0 leaves it on.",
          show=lambda cfg: cfg.get("operation") == "expression" and cfg.get("mode") != "off"),
    Field("item", "Item", "select", default="*", options=_vtube_options("items"), strict=False, show=_is("operation", "throw"),
          help="Pictures and GIFs from VTube Studio's Items folder."),
    Field("count", "How many", variables=True, default="1", width="half", show=_is("operation", "throw"), help="Up to 30 in the air at once."),
    Field("side", "From", "select", default="random", width="half", show=_is("operation", "throw"),
          options={"random": "Either side", "left": "The left", "right": "The right"}),
    Field("size", "Size", "slider", default=25, min=5, max=100, unit="%", show=_is("operation", "throw")),
    Field("height", "Aim", "slider", default=25, min=-100, max=100, step=5, unit="%", show=_is("operation", "throw"),
          help="0 is the middle of your model, higher numbers are closer to the head."),
]))


def _stream_preset_options(_cfg: dict) -> Dict[str, str]:
    try:
        from ..stream_presets import options

        return options()
    except Exception:
        return {}


def _stream_profile_options(_cfg: dict) -> Dict[str, str]:
    try:
        from ..stream_profiles import options

        return options()
    except Exception:
        return {}


_add(ActionSpec("stream_profile", "Switch the stream profile", "Logic & variables", "switch_account",
                "Turn a saved set of connectors, commands and alerts on and off", [
    Field("profile", "Profile", "select", options=_stream_profile_options, required=True, strict=False,
          help="Make profiles in Settings > Stream Profiles. Default is your normal setup. A connector that "
               "the profile turns off can't switch back."),
]))
_add(ActionSpec("twitch_stream_preset", "Apply a stream preset", "Twitch", "live_tv",
                "Set the title, category and tags you saved", [
    Field("preset", "Preset", "select", options=_stream_preset_options, required=True, strict=False,
          help="Make presets in Settings > Stream Profiles. Their titles can use "
               "this connector's variables."),
]))
_add(ActionSpec("twitch_snooze_ad", "Snooze next ad", "Twitch", "snooze", "Push the next scheduled ad back 5 minutes"))
_add(ActionSpec("twitch_create_clip", "Create a clip", "Twitch", "movie",
                "Clip the last 30 seconds of your stream (you must be live)", [
    Field("has_delay", "Account for my stream delay", "toggle", default=False,
          help="Later actions can use {actionN.clip_url}, for example in a chat message. Needs a Twitch sign-in "
               "made after this update."),
]))
_REWARD_CHANGES = {
    "pause": "Pause", "unpause": "Unpause", "toggle_pause": "Pause / unpause (toggle)",
    "enable": "Turn on", "disable": "Turn off", "toggle_enable": "Turn on / off (toggle)",
    "cost": "Set the cost", "title": "Set the title", "prompt": "Set the description",
}
_add(ActionSpec("twitch_update_reward", "Change a channel point reward", "Twitch", "redeem",
                "Pause, turn on or off, or edit a reward", [
    Field("reward", "Reward", variables=True, required=True, placeholder="Hydrate!", width="half",
          help="The reward's title or ID. Twitch only lets Mycelian change rewards created in Mycelian "
               "(Alerts → Channel Points)."),
    Field("change", "Change", "select", default="pause", options=_REWARD_CHANGES, width="half", rerender=True),
    Field("value", "New value", variables=True, placeholder="500",
          show=lambda c: c.get("change") in ("cost", "title", "prompt")),
]))
_add(ActionSpec("twitch_timeout_user", "Time out a viewer", "Twitch", "timer_off",
                "Stop someone chatting for a while", [
    Field("user", "Viewer", variables=True, required=True, default="{username}", width="half",
          help="Their name, @name or user ID"),
    Field("seconds", "Seconds", variables=True, default="600", width="half", help="1 to 1209600 (14 days)"),
    Field("reason", "Reason", variables=True, placeholder="Spam", help="Shown to your mods. Optional."),
]))
_add(ActionSpec("twitch_ban_user", "Ban a viewer", "Twitch", "block", "Ban someone from your chat", [
    Field("user", "Viewer", variables=True, required=True, default="{username}", width="half",
          help="Their name, @name or user ID"),
    Field("reason", "Reason", variables=True, placeholder="Spam bot", width="half", help="Shown to your mods. Optional."),
]))
_add(ActionSpec("twitch_unban_user", "Unban a viewer", "Twitch", "how_to_reg", "Lift a ban or timeout", [
    Field("user", "Viewer", variables=True, required=True, default="{username}", help="Their name, @name or user ID"),
]))
_add(ActionSpec("twitch_delete_message", "Delete a chat message", "Twitch", "delete_sweep",
                "Remove the message that started this connector", [
    Field("message_id", "Message ID", variables=True, default="{message_id}",
          help="{message_id} is the message from a Twitch Chat message trigger. Kick and YouTube messages "
               "can't be deleted this way."),
]))
_add(ActionSpec("twitch_start_poll", "Start a poll", "Twitch", "ballot", "Start an overlay's poll from Chatbot → Polls", [
    Field("template", "Poll overlay", "select", options=_poll_template_options, required=True, strict=False),
]))
_add(ActionSpec("twitch_end_poll", "End a poll", "Twitch", "how_to_vote", "End an overlay's running poll", [
    Field("template", "Poll overlay", "select", options=_poll_template_options, required=True, strict=False),
]))
_add(ActionSpec("twitch_start_prediction", "Start a prediction", "Twitch", "casino",
                "Start an overlay's prediction from Chatbot → Predictions", [
    Field("template", "Prediction overlay", "select", options=_prediction_template_options, required=True, strict=False),
]))
_add(ActionSpec("twitch_lock_prediction", "Lock prediction bets", "Twitch", "lock",
                "Stop taking bets on the running prediction"))
_add(ActionSpec("twitch_resolve_prediction", "Pay out prediction", "Twitch", "emoji_events",
                "Pick the winning outcome of the running prediction", [
    Field("outcome", "Winning outcome", default="1", variables=True, required=True,
          help="The outcome's name, or its number (1 is the first outcome)."),
]))
_add(ActionSpec("twitch_cancel_prediction", "Cancel prediction", "Twitch", "money_off",
                "Cancel the running prediction and refund every bet"))

_add(ActionSpec("trigger_alert", "Play an alert", "Alerts & overlays", "notifications_active",
                "Play one of your Alerts tab alerts", [
    Field("alert_type", "Alert", "select", default="bit", options=_alert_type_options, width="half", required=True),
    Field("amount", "Amount", default="{amount}", variables=True, width="half",
          help="Picks which alert plays (bits, months, gifts, viewers or donation amount). When the event has "
               "no {amount}, its own number is used (raid viewers, gift count or months)."),
    Field("username", "Viewer name", default="{username}", variables=True, width="half"),
    Field("reward_name", "Reward name", default="{reward_name}", variables=True, width="half",
          show=_is("alert_type", "point")),
    Field("tier", "Sub tier", "select", default="", width="half", show=_is("alert_type", "sub", "resub"),
          options={"": "From the event", "1000": "Tier 1", "2000": "Tier 2", "3000": "Tier 3", "prime": "Prime"}),
    Field("currency", "Currency", variables=True, default="", width="half", placeholder="USD",
          show=_is("alert_type", "donation"), help="Empty: your alert currency (Alerts → Donations)."),
    Field("message", "Message", "textarea", default="{message}", variables=True, preview=True,
          help="Variables this event doesn't have (like {message} on a follow) are left out."),
]))
_add(ActionSpec("display_banner", "Show a banner", "Alerts & overlays", "featured_video", "Scroll a message on the banner overlay", [
    Field("message", "Banner text", "textarea", variables=True, preview=True, required=True),
    Field("permanent", "Keep showing until replaced", "toggle", default=False, rerender=True),
    Field("duration", "Show for", "number", default=10, unit="sec", min=1, step=1, width="third",
          show=lambda cfg: not cfg.get("permanent")),
]))
_add(ActionSpec("template_control", "Control an overlay", "Alerts & overlays", "widgets", "Run an action on a template overlay", custom=True))
_add(ActionSpec("websocket_emit", "Send overlay event", "Alerts & overlays", "settings_ethernet", "Advanced: emit a custom WebSocket event", [
    Field("event_name", "Event name", required=True, placeholder="custom_event", width="half"),
    Field("event_data", "Event data (JSON)", "json", default="{}", variables=True,
          placeholder='{"user": "{username}", "amount": {amount}}'),
]))

_add(ActionSpec("obs_control", "OBS action", "OBS", "obs", "Switch scenes, toggle sources, start/stop and more", custom=True))

_add(ActionSpec("key_press", "Press keys / click", "Input & audio", "keyboard", "Simulate keyboard or mouse input", [
    Field("input_type", "Input", "select", default="key", width="third", rerender=True, clears=("key_sequence",),
          options={"key": "Keyboard", "mouse": "Mouse", "macro": "Macro (sequence)"}),
    Field("action_mode", "Mode", "select", default="press", width="third", rerender=True,
          options=lambda cfg: ({"press": "Single click", "hold": "Press and hold", "repeat": "Several clicks"}
                               if cfg.get("input_type") == "mouse" else
                               {"press": "Press and release", "hold": "Press and hold", "repeat": "Repeat",
                                "release": "Let go (release held keys)"}),
          show=_not("input_type", "macro")),
    Field("key_sequence", "Keys", variables=True, required=True, width="third", placeholder="ctrl+shift+b",
          help="Use + to combine keys: ctrl+c, alt+tab, f12, up.", show=_is("input_type", "key")),
    Field("key_sequence", "Button", "select", default="left_click", options=_MOUSE_BUTTONS, width="third",
          show=_is("input_type", "mouse")),
    Field("hold_duration", "Hold for", "number", default=0.5, unit="sec", min=0.05, step=0.1, width="third",
          show=lambda cfg: cfg.get("input_type") != "macro" and cfg.get("action_mode") == "hold"),
    Field("repeat_count", "Times", "number", default=3, min=1, step=1, integer=True, width="third",
          show=lambda cfg: cfg.get("input_type") != "macro" and cfg.get("action_mode") == "repeat"),
    Field("repeat_interval", "Every", "number", default=0.1, unit="sec", min=0.01, step=0.05, width="third",
          show=lambda cfg: cfg.get("input_type") != "macro" and cfg.get("action_mode") == "repeat"),
    Field("macro_sequence", "Steps", "macro", default="[]", show=_is("input_type", "macro")),
]))
_add(ActionSpec("audio_control", "Change volume", "Input & audio", "volume_up", "Set, mute or change a device or app volume", [
    Field("control_type", "Control", "select", default="device", width="third", rerender=True,
          options=lambda _cfg: _audio_control_types()),
    Field("target_device", "Device", "select", default="", options=_audio_device_options, width="third",
          show=_is("control_type", "device"), strict=False),
    Field("target_application", "App", "select", default="", options=_audio_app_options, width="third",
          show=_is("control_type", "application"), help="Pick a running app.", strict=False),
    Field("action_mode", "Do", "select", default="set", options=_audio_mode_options, width="third", rerender=True),
    Field("volume_level", "Volume", "slider", default=50, unit="%", min=0, max=100, step=1,
          show=_is("action_mode", "set")),
    Field("volume_step", "By", "number", default=10, unit="%", min=1, max=100, step=1, width="third",
          show=_is("action_mode", "increase", "decrease")),
    Field("duration", "Undo after", "number", default=0, unit="sec (0 = keep)", min=0, step=1, width="third",
          help="Restore the previous volume after this many seconds."),
]))

_add(ActionSpec("api_call", "Web request", "Files & web", "http", "Call a URL (webhooks, home automation, APIs)", [
    Field("method", "Method", "select", default="POST", options=_HTTP_METHODS, width="third", rerender=True),
    Field("url", "URL", variables=True, required=True, placeholder="https://example.com/hook", width="full"),
    Field("headers", "Headers (JSON)", "json", default="{}", variables=True, placeholder='{"Authorization": "Bearer …"}'),
    Field("body", "Body", "json", default="", variables=True, show=_not("method", "GET"),
          placeholder='{"user": "{username}", "amount": {amount}}',
          help="JSON is sent as JSON; anything else is sent as plain text."),
    Field("timeout_seconds", "Give up after", "number", default=15, unit="sec", min=1, max=120, step=1,
          integer=True, width="third"),
]))
_add(ActionSpec("write_file", "Write to a file", "Files & web", "description", "Write or append text to a file", [
    Field("file_path", "File", variables=True, required=True, placeholder="logs/events.txt",
          help="Relative paths are inside the Mycelian folder."),
    Field("content", "Text", "textarea", variables=True, preview=True, placeholder="{time} {username}: {message}"),
    Field("append", "Add to the end instead of replacing", "toggle", default=True),
]))
_SPOTIFY_OPS = {"toggle": "Play / pause", "play": "Play", "pause": "Pause", "next": "Next song",
                "previous": "Previous song", "volume": "Set the volume", "queue": "Add a song to the queue"}
_add(ActionSpec("spotify_control", "Control Spotify", "Input & audio", "spotify",
                "Play, pause, skip, set the volume or queue a song (Spotify Premium)", [
    Field("operation", "Action", "select", default="toggle", options=_SPOTIFY_OPS, width="half", rerender=True,
          clears=("value",)),
    Field("value", "Volume (%)", variables=True, default="50", width="half", placeholder="50",
          show=lambda c: c.get("operation") == "volume"),
    Field("value", "Song", variables=True, placeholder="{message} or a Spotify link",
          show=lambda c: c.get("operation") == "queue",
          help="A song name (the best match is used) or a Spotify track link. Later actions can use "
               "{actionN.title}, {actionN.artist} and {actionN.url}."),
]))
_add(ActionSpec("execute_command", "Run a command", "Files & web", "terminal", "Run a program or script on this computer", [
    Field("command", "Command", variables=True, required=True, placeholder='say "Thanks {username}"',
          help="Variables are inserted as safe, quoted text, so viewers can't run extra commands."),
    Field("working_directory", "Run in folder", variables=True, width="half", placeholder="(Mycelian folder)"),
    Field("timeout_seconds", "Stop after", "number", default=30, unit="sec", min=1, step=1, integer=True, width="third"),
], warning="Runs programs on your computer. Only use commands you trust."))

_add(ActionSpec("game_hook", "Game hook", "Games", "sports_esports", "Change values in a supported game (FF7)", custom=True))
_add(ActionSpec("game_lookup", "Look up game progress", "Games", "emoji_events",
                "Read a tracked game's completion for later actions (Games Tracker)", [
    Field("game", "Game", variables=True, placeholder="{game_title}",
          help="A game's name, or a variable such as {game_title}. Leave empty for the most recently played game. "
               "Later actions can use {actionN.title}, {actionN.progress} and the other results."),
    Field("platform", "Platform", "select", default="", options={"": "Any", "psn": "PlayStation", "steam": "Steam", "retro": "RetroAchievements"},
          width="half"),
]))
_GOAL_OPS = {"add": "Count up", "subtract": "Count down", "set": "Set the count to", "complete": "Mark done", "reset": "Reset to 0"}
_add(ActionSpec("game_goal_update", "Update game goal", "Games", "flag",
                "Count a manual goal up or down, or mark it done (Games Tracker)", [
    Field("game", "Game", variables=True, placeholder="Elden Ring",
          help="A game's name, or a variable such as {command_message}. Leave empty for the most recently played game."),
    Field("platform", "Platform", "select", default="", options={"": "Any", "psn": "PlayStation", "steam": "Steam", "retro": "RetroAchievements"},
          width="half"),
    Field("goal", "Goal", variables=True, placeholder="Get all endings",
          help="The goal's name (part of it is enough). Leave empty for the game's first open manual goal. "
               "Only manual goals change; automatic goals follow the game. Later actions can use {actionN.goal_current} "
               "and the other results."),
    Field("operation", "Change", "select", default="add", options=_GOAL_OPS, width="half", rerender=True),
    Field("amount", "By", variables=True, default="1", width="third", placeholder="1",
          show=lambda c: c.get("operation", "add") in ("add", "subtract", "set")),
]))


_LOGIC_OPS = {
    "equal": "is", "not_equal": "is not", "greater_than": "more than (>)", "greater_than_or_equal": "at least (≥)",
    "less_than": "less than (<)", "less_than_or_equal": "at most (≤)", "contains": "contains",
    "not_contains": "does not contain", "begins_with": "starts with", "ends_with": "ends with",
    "regex_match": "matches pattern",
}
_LOGIC_SYMBOLS = {"equal": "=", "not_equal": "≠", "greater_than": ">", "greater_than_or_equal": "≥", "less_than": "<",
                  "less_than_or_equal": "≤", "contains": "contains", "not_contains": "doesn't contain",
                  "begins_with": "starts with", "ends_with": "ends with", "regex_match": "matches"}


def _compare_fields(left_help: str) -> List[Field]:
    return [
        Field("left", "Value", variables=True, required=True, placeholder="{amount}", width="third", help=left_help),
        Field("operator", "Check", "select", default="equal", options=_LOGIC_OPS, width="third"),
        Field("right", "Compare with", variables=True, placeholder="100", width="third"),
    ]


_add(ActionSpec("logic_if", "If / otherwise", "Logic & variables", "call_split",
                "Run the next actions only when a check is true", [
    *_compare_fields("Text or a variable, e.g. {amount} or {global.deaths}. Numbers compare as numbers; text "
                     "ignores upper and lower case."),
    Field("then_count", "When true, run the next", "number", default=1, unit="actions", min=0, max=50, step=1,
          integer=True, width="half"),
    Field("else_count", "Otherwise, run the following", "number", default=0, unit="actions", min=0, max=50, step=1,
          integer=True, width="half",
          help="Counts go by position below this action. Actions outside both blocks always run. "
               "Later actions can use {actionN.result} (true or false)."),
]))
_add(ActionSpec("logic_random", "Pick at random", "Logic & variables", "casino",
                "Run one of the next actions, chosen at random", [
    Field("count", "Choose one of the next", "number", default=2, unit="actions", min=2, max=50, step=1, integer=True,
          width="half"),
    Field("weights", "Chances (optional)", width="half", placeholder="3, 1, 1",
          help="One number per action: 3, 1, 1 makes the first three times as likely as each of the others. "
               "Empty: all equally likely. Later actions can use {actionN.picked}."),
]))
_add(ActionSpec("wait_until", "Wait until", "Logic & variables", "hourglass_top",
                "Pause until a check is true, then carry on", [
    *_compare_fields("Checked every half second, so variables that change meanwhile (such as {global.name}) count."),
    Field("timeout_seconds", "Give up after", "number", default=30, unit="sec", min=1, max=600, step=1,
          integer=True, width="half"),
    Field("on_timeout", "Then", "select", default="continue", width="half",
          options={"continue": "Run the rest anyway", "stop": "Stop this connector"},
          help="While it waits, other connectors keep running."),
]))
_add(ActionSpec("set_variable", "Set a variable", "Logic & variables", "data_object",
                "Save a value every connector and chat command can use", [
    Field("variable", "Name", required=True, placeholder="last_raider", width="half",
          help="Letters, digits and _. Use it anywhere as {global.name}, also in Chatbot responses. Kept after restarts."),
    Field("value", "Value", variables=True, preview=True, placeholder="{username}", width="half"),
]))
_COUNTER_OPS = {"add": "Count up", "subtract": "Count down", "reset": "Reset to 0"}
_add(ActionSpec("change_counter", "Change a counter", "Logic & variables", "exposure_plus_1",
                "Count a global variable up or down", [
    Field("variable", "Name", required=True, placeholder="deaths", width="half",
          help="Shown as {global.name} in any connector or chat command."),
    Field("operation", "Change", "select", default="add", options=_COUNTER_OPS, width="third", rerender=True),
    Field("amount", "By", variables=True, default="1", width="third", placeholder="1",
          show=lambda c: c.get("operation", "add") != "reset"),
]))


_add(ActionSpec("delete_variable", "Delete a variable", "Logic & variables", "backspace",
                "Remove a saved global variable", [
    Field("variable", "Name", required=True, placeholder="last_raider",
          help="The {global.name} to remove. Deleting one that doesn't exist does nothing."),
]))


def _connector_options(_cfg: dict) -> Dict[str, str]:
    try:
        from ..connector_actions import connector_options

        return connector_options()
    except Exception:
        return {}


_add(ActionSpec("run_connector", "Run another connector", "Logic & variables", "play_circle",
                "Run another connector's actions with this event", [
    Field("connector", "Connector", "select", options=_connector_options, required=True, strict=False,
          help="Its actions run with this event's variables; its trigger is skipped. It runs alongside this one, "
               "so this connector doesn't wait for it. Up to 3 connectors can run each other in a row."),
    Field("check_conditions", "Only when its own conditions pass", "toggle", default=False, width="half"),
    Field("even_if_off", "Run it even when it's off", "toggle", default=False, width="half"),
]))
_add(ActionSpec("set_connector_enabled", "Turn a connector on or off", "Logic & variables", "toggle_on",
                "Switch a connector on, off, or the other way", [
    Field("connector", "Connector", "select", options=_connector_options, required=True, strict=False, width="half"),
    Field("state", "Turn it", "select", default="off", width="half",
          options={"on": "On", "off": "Off", "toggle": "The other way (on ↔ off)"},
          help="A connector can turn itself off, for example to run only once."),
]))

_add(ActionSpec("alert_control", "Alert controls", "Alerts & overlays", "tune",
                "Pause, resume, skip, clear or mute alerts", [
    Field("operation", "Do", "select", default="pause", options={
        "pause": "Pause alerts", "resume": "Resume alerts", "toggle_pause": "Pause / resume",
        "skip": "Skip the current alert", "clear_queue": "Clear the alert queue",
        "mute": "Mute alert sounds", "unmute": "Unmute alert sounds", "toggle_mute": "Mute / unmute",
        "refresh_overlays": "Refresh overlays"}),
]))
_add(ActionSpec("clear_banner", "Clear banner", "Alerts & overlays", "playlist_remove",
                "Take the chat overlay's banner down"))


def _scene_options(_cfg: dict) -> Dict[str, str]:
    try:
        from ..spore_studio.containers import list_container_models

        return {model["route"]: model["name"] for model in list_container_models() if model["slots"]}
    except Exception:
        return {}


def _scene_box_options(cfg: dict) -> Dict[str, str]:
    try:
        from ..spore_studio.containers import box_label, load_container

        model = load_container(str(cfg.get("scene") or ""))
        labels = [(slot["id"], box_label(slot)) for slot in (model or {}).get("slots") or []]
    except Exception:
        return {}
    names = [label for _box, label in labels]
    out: Dict[str, str] = {}
    for at, (box, label) in enumerate(labels):
        # Two boxes with one name get a number, in the order of the editor's list.
        out[box] = f"{label} ({names[:at + 1].count(label)})" if names.count(label) > 1 else label
    return out


_add(ActionSpec("scene_box", "Show or hide a scene's box", "Alerts & overlays", "dashboard",
                "Show or hide one template of a Spore Studio scene", [
    Field("scene", "Scene", "select", options=_scene_options, required=True, strict=False, rerender=True, clears=("box",),
          width="half", help="Make scenes in Spore Studio \u2192 Scenes."),
    Field("box", "Box", "select", options=_scene_box_options, required=True, strict=False, width="half",
          help="Give a box its own name in Spore Studio to tell two apart."),
    Field("operation", "Do", "select", default="toggle", width="half",
          options={"show": "Show it", "hide": "Hide it", "toggle": "Show / hide"},
          help="A hidden box is silent and its template keeps running. The saved scene doesn't change, and restarting "
               "Mycelian goes back to it."),
]))

_add(ActionSpec("giveaway_control", "Giveaway", "Chatbot features", "redeem",
                "Start a giveaway, close entries or draw winners (Chatbot → Giveaways)", [
    Field("operation", "Do", "select", default="draw", rerender=True, width="half", clears=("keyword",), options={
        "start": "Start (open entries)", "stop_entries": "Close entries", "draw": "Draw winners",
        "announce": "Announce the winners again", "clear": "Clear the giveaway"},
        help="Draw winners gives later actions {actionN.winner} and {actionN.winners}."),
    Field("keyword", "Entry keyword (optional)", variables=True, width="half", placeholder="!enter",
          show=_is("operation", "start"), help="Leave empty to keep the keyword set in Chatbot → Giveaways."),
]))
_add(ActionSpec("viewer_queue_control", "Viewer queue", "Chatbot features", "groups",
                "Pick the next viewer, open or close the queue, or add someone (Chatbot → Queue)", [
    Field("operation", "Do", "select", default="next", rerender=True, width="half", clears=("user", "note"), options={
        "next": "Pick the next viewer", "random": "Pick a random viewer", "open": "Open the queue",
        "close": "Close the queue", "toggle": "Open / close", "clear": "Empty the queue",
        "clear_playing": "Clear who's playing", "add": "Add a viewer", "remove": "Remove a viewer"},
        help="Picking gives later actions {actionN.viewer} (and {actionN.picked} for several)."),
    Field("user", "Viewer", variables=True, default="{username}", width="half", required=True,
          show=_is("operation", "add", "remove")),
    Field("note", "Note (optional)", variables=True, placeholder="{message_after_conditions}",
          show=_is("operation", "add"), help="Shown next to their name, like a gamertag."),
]))
_add(ActionSpec("qa_control", "Q&A", "Chatbot features", "forum",
                "Show the next question, hide it, or add a question (Chatbot → Q&A)", [
    Field("operation", "Do", "select", default="next", rerender=True, width="half", clears=("question", "user"),
          options={"next": "Show the next question", "hide": "Hide the question", "approve_next": "Approve the next question",
                   "clear_queue": "Clear waiting questions", "ask": "Add a question"},
          help="Showing gives later actions {actionN.question} and {actionN.asker}."),
    Field("user", "Asked by", variables=True, default="{username}", width="half", show=_is("operation", "ask")),
    Field("question", "Question", "textarea", variables=True, preview=True, default="{message_after_conditions}",
          required=True, show=_is("operation", "ask")),
]))
_add(ActionSpec("minigame_control", "Mini-games", "Chatbot features", "sports_esports",
                "Start, skip ahead in, or stop a chat mini-game (Chatbot → Mini-games)", [
    Field("operation", "Do", "select", default="start", rerender=True, width="half",
          options={"start": "Start a game", "skip": "Skip to the next part", "stop": "Stop the game"}),
    Field("game", "Game", "select", default="trivia", width="half", show=_is("operation", "start"),
          options={"trivia": "Trivia", "marble_race": "Marble race", "bar_race": "Bits race", "plinko": "Plinko"}),
]))
_add(ActionSpec("bingo_control", "Stream bingo", "Chatbot features", "grid_on",
                "Start or end a bingo round, or tick a square", [
    Field("operation", "Do", "select", default="tick", rerender=True, width="half", clears=("square",),
          options={"tick": "Tick a square", "untick": "Untick a square", "start": "Start a round", "end": "End the round"}),
    Field("square", "Square", variables=True, required=True, width="half", placeholder="Dies to fall damage",
          show=_is("operation", "tick", "untick"),
          help="Its number or its exact text. Nothing happens when the round's board doesn't have it."),
]))
_add(ActionSpec("song_request_control", "Song requests", "Chatbot features", "queue_music",
                "Request a song, skip the playing one, or clear the queue (Spotify Premium)", [
    Field("operation", "Do", "select", default="add", rerender=True, width="half", clears=("song", "user"),
          options={"add": "Request a song", "skip": "Skip the playing song", "clear_queue": "Clear waiting songs"},
          help="Requesting gives later actions {actionN.title}, {actionN.artist} and {actionN.url}."),
    Field("user", "Requested by", variables=True, default="{username}", width="half", show=_is("operation", "add")),
    Field("song", "Song", variables=True, default="{message_after_conditions}", required=True,
          placeholder="artist - song, or a Spotify link", show=_is("operation", "add"),
          help="Your song request rules (length, explicit songs, blocklist, cooldown) still apply."),
]))

_add(ActionSpec("twitch_run_ad", "Run an ad", "Twitch", "smart_display", "Start an ad break now (you must be live)", [
    Field("length", "Length", "select", default="60", width="half",
          options={str(s): f"{s} seconds" if s < 60 or s % 60 else f"{s // 60} minute{'s' if s > 60 else ''}"
                   for s in (30, 60, 90, 120, 150, 180)},
          help="Later actions can use {actionN.length} and {actionN.retry_after} (seconds until the next ad can run)."),
]))
_add(ActionSpec("twitch_chat_mode", "Change chat mode", "Twitch", "tune",
                "Turn slow, followers-only, emote-only or sub-only mode on or off", [
    Field("mode", "Mode", "select", default="slow", rerender=True, width="third", clears=("value",), options={
        "slow": "Slow mode", "followers": "Followers-only", "emote": "Emote-only", "subscribers": "Sub-only",
        "unique": "Unique messages only"}),
    Field("state", "Turn it", "select", default="on", rerender=True, width="third", options={"on": "On", "off": "Off"}),
    Field("value", "Seconds between messages", variables=True, default="30", width="third",
          show=lambda c: c.get("mode", "slow") == "slow" and c.get("state", "on") == "on", help="3 to 120."),
    Field("value", "Followed for at least", variables=True, default="10", unit="min", width="third",
          show=lambda c: c.get("mode") == "followers" and c.get("state", "on") == "on",
          help="Minutes (0 lets any follower talk; up to 129600, 90 days)."),
]))
_add(ActionSpec("twitch_set_role", "Add or remove VIP / mod", "Twitch", "shield_person",
                "Make a viewer a VIP or moderator, or take it away", [
    Field("role", "Role", "select", default="vip", width="third", options={"vip": "VIP", "moderator": "Moderator"}),
    Field("change", "Change", "select", default="add", width="third", options={"add": "Give it", "remove": "Take it away"}),
    Field("user", "Viewer", variables=True, required=True, default="{username}", width="third",
          help="Their name, @name or user ID"),
], warning="Changing VIPs needs Twitch reconnected once after this update (Settings → Twitch)."))


# Keys stored in the editor config that are not action kwargs.
_BASE_ACTION_FIELDS = {"action_id", "action_type", "name", "description", "enabled", "delay_seconds", "parameters", "metadata"}
_JSON_FIELDS = {"websocket_emit": ("event_data",), "api_call": ("headers", "body")}
# Action settings the editor doesn't show but the action still uses; kept through a save.
_PASSTHROUGH_FIELDS = {"audio_control": ("device_name",), "wait_until": ("check_every_s",)}


def spec_for(action_type: Optional[str]) -> Optional[ActionSpec]:
    return ACTION_SPECS.get(action_type or "")


def visible_fields(spec: ActionSpec, cfg: dict) -> List[Field]:
    seen, out = set(), []
    for f in spec.fields:
        if f.visible(cfg) and f.key not in seen:
            seen.add(f.key)
            out.append(f)
    return out


def apply_defaults(spec: ActionSpec, cfg: dict) -> dict:
    """Write defaults for visible fields that have no value yet; drop keys of hidden schema fields.

    Repeats until stable because a default can reveal more fields (e.g. input type → mode).
    Select fields get their first option when the stored value is not one of the options.
    """
    if spec.custom and not spec.fields:
        return cfg
    for _ in range(5):
        before = dict(cfg)
        visible = visible_fields(spec, cfg)
        visible_keys = {f.key for f in visible}
        for f in spec.fields:
            if f.key not in visible_keys and f.key in cfg and not spec.custom:
                cfg.pop(f.key, None)
        for f in visible:
            if f.key not in cfg or cfg[f.key] is None:
                cfg[f.key] = list(f.default) if isinstance(f.default, list) else f.default
            if f.kind == "select":
                opts = f.option_map(cfg)
                current = cfg.get(f.key)
                if opts and str(current) not in opts and (f.strict or current in ("", None)):
                    cfg[f.key] = f.default if str(f.default) in opts else next(iter(opts))
        if cfg == before:
            break
    return cfg


def _coerce_number(f: Field, value: Any) -> Any:
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = float(f.default or 0)
    if f.min is not None:
        num = max(f.min, num)
    if f.max is not None:
        num = min(f.max, num)
    return int(round(num)) if f.integer else num


def json_error(text: Any, context: Optional[dict] = None) -> str:
    """'' when ``text`` is empty or valid JSON after substituting example values, else the parse error."""
    if not isinstance(text, str) or not text.strip():
        return ""
    candidate = text
    if context is not None:
        try:
            from ..connector_placeholders import substitute_json_placeholders

            # Same substitution as at runtime, so {"name": {username}} passes like it runs.
            candidate = substitute_json_placeholders(text, context)
        except Exception:
            candidate = text
    try:
        json.loads(candidate)
        return ""
    except json.JSONDecodeError as exc:
        return f"Not valid JSON ({exc.msg}, line {exc.lineno})."


_VARIABLE_NAME = re.compile(r"[A-Za-z0-9_]+")


def _bare_variable(typed: Any) -> str:
    """A global variable's name without "global." in front."""
    return re.sub(r"^global\.", "", str(typed or "").strip(), flags=re.IGNORECASE)


def _weights_problems(cfg: dict) -> List[str]:
    text = str(cfg.get("weights") or "").strip()
    if not text:
        return []
    parts = [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
    try:
        values = [float(p) for p in parts]
    except ValueError:
        return ["Chances must be numbers separated by commas, like 3, 1, 1."]
    if any(v < 0 for v in values) or not any(v > 0 for v in values):
        return ["Chances can't be negative, and at least one must be more than 0."]
    if len(values) != _count(cfg.get("count"), 2):
        return [f"Give one chance per action ({_count(cfg.get('count'), 2)}), or leave Chances empty."]
    return []


def config_problems(action_type: Optional[str], cfg: dict) -> List[str]:
    """Human-readable reasons this action can't be saved (empty list when fine)."""
    spec = spec_for(action_type)
    if spec is None:
        return ["Choose what this action does."]
    problems = []
    for f in visible_fields(spec, cfg):
        value = cfg.get(f.key)
        if f.required and (value is None or (isinstance(value, str) and not value.strip()) or value == []):
            problems.append(f"{f.label} is empty.")
    if action_type == "send_chat_message" and not cfg.get("reply_targets"):
        problems.append("Choose where to send it (Twitch, YouTube or Kick).")
    if action_type == "update_greeting" and not str(cfg.get("greeting_text") or "").strip() \
            and cfg.get("greeting_enabled") in ("", None):
        problems.append("Type a new greeting or choose to turn it on or off.")
    if action_type in ("set_variable", "change_counter", "delete_variable"):
        name = str(cfg.get("variable") or "").strip()
        if name and not _VARIABLE_NAME.fullmatch(_bare_variable(name)):
            problems.append("The variable name can only use letters, digits and _.")
    if action_type == "logic_random":
        problems.extend(_weights_problems(cfg))
    if action_type == "twitch_timeout_user":
        seconds = str(cfg.get("seconds") or "").strip()
        if seconds and "{" not in seconds:
            try:
                value = float(seconds)
            except ValueError:
                value = -1
            if not 1 <= value <= 1209600:
                problems.append("Seconds must be a number from 1 to 1209600 (14 days).")
    if action_type == "twitch_chat_mode" and cfg.get("state", "on") == "on" and cfg.get("mode") in ("slow", "followers"):
        value = str(cfg.get("value") or "").strip()
        low, high = (3, 120) if cfg.get("mode") == "slow" else (0, 129600)
        if value and "{" not in value:
            try:
                number = float(value)
            except ValueError:
                number = -1
            if not low <= number <= high:
                unit = "Seconds" if cfg.get("mode") == "slow" else "Minutes"
                problems.append(f"{unit} must be a number from {low} to {high}.")
    if action_type == "api_call":
        url = str(cfg.get("url") or "").strip()
        if url and not url.startswith("{") and not url.lower().startswith(("http://", "https://")):
            problems.append("The URL must start with http:// or https://.")
    if action_type in ("logic_if", "wait_until") and cfg.get("operator") == "regex_match":
        pattern = str(cfg.get("right") or "")
        if pattern and "{" not in pattern:
            try:
                re.compile(pattern)
            except re.error as exc:
                problems.append(f"The pattern isn't valid ({exc.msg}).")
    if action_type == "send_discord_message" and not cfg.get("channels"):
        problems.append("Add at least one Discord channel.")
    if action_type == "template_control" and not (cfg.get("template_name") and cfg.get("control_action")):
        problems.append("Choose an overlay and what it should do.")
    if action_type == "obs_control" and not cfg.get("operation"):
        problems.append("Choose an OBS action.")
    if action_type == "game_hook" and not cfg.get("operation"):
        problems.append("Choose a game hook operation.")
    if action_type == "key_press" and cfg.get("input_type") == "macro":
        try:
            steps = json.loads(cfg.get("macro_sequence") or "[]")
        except (TypeError, ValueError):
            steps = []
        if not any(s.get("type") != "delay" and str(s.get("target") or "").strip() for s in steps if isinstance(s, dict)):
            problems.append("Add at least one key or click step.")
    return problems


def config_to_kwargs(action_type: str, cfg: dict) -> Dict[str, Any]:
    """Editor config → keyword arguments for ``connector_actions.create_action``."""
    cfg = dict(cfg or {})
    spec = spec_for(action_type)
    if action_type == "template_control":
        template_name = cfg.pop("template_name", "") or ""
        control_action = cfg.pop("control_action", "") or ""
        return {"template_name": template_name, "control_action": control_action,
                "control_data": {k: v for k, v in cfg.items() if not k.startswith("_")}}
    if action_type == "game_hook":
        try:
            from ..game_hooks.ff7_hook import ff7_connector_config_to_hook_kwargs

            hook_args = ff7_connector_config_to_hook_kwargs(cfg)
        except Exception:
            hook_args = {k[4:]: v for k, v in cfg.items() if k.startswith("arg_")}
        return {"game_id": cfg.get("game_id", "ff7") or "ff7", "operation": str(cfg.get("operation") or ""),
                "hook_arguments": hook_args}
    if action_type == "obs_control":
        return {"operation": str(cfg.get("operation") or ""),
                "obs_arguments": {k[4:]: v for k, v in cfg.items() if k.startswith("arg_")}}
    if action_type == "send_discord_message":
        return {"message": cfg.get("message", "") or "", "channels": list(cfg.get("channels") or [])}
    if action_type == "trigger_alert":
        data = {k: str(cfg.get(k) or "") for k in ("amount", "username", "message") if str(cfg.get(k) or "").strip()}
        extra = {"point": ("reward_name", "reward_id"), "sub": ("tier",), "resub": ("tier",),
                 "donation": ("currency",)}.get(cfg.get("alert_type") or "", ())
        for key in extra:
            if str(cfg.get(key) or "").strip():
                data[key] = str(cfg[key])
        return {"alert_type": cfg.get("alert_type") or "bit", "alert_data": data}

    kwargs: Dict[str, Any] = {}
    fields_by_key = {f.key: f for f in visible_fields(spec, cfg)} if spec else {}
    for key, f in fields_by_key.items():
        value = cfg.get(key, f.default)
        if f.kind in ("number", "slider"):
            value = _coerce_number(f, value)
        elif f.kind == "toggle":
            value = bool(value)
        elif f.kind == "json":
            value = _parse_json_field(value)
        elif isinstance(value, str) and f.kind != "textarea":
            value = value.strip() if key not in ("message",) else value
        kwargs[key] = value
    if action_type == "update_greeting":
        choice = kwargs.pop("greeting_enabled", "")
        kwargs["greeting_enabled"] = {"on": True, "off": False}.get(choice)
    for key in _PASSTHROUGH_FIELDS.get(action_type, ()):
        if cfg.get(key) not in (None, ""):
            kwargs[key] = cfg[key]
    return kwargs


def _parse_json_field(value: Any) -> Any:
    """Dict when the text is a JSON object without variables; otherwise the raw text (substituted at runtime)."""
    if isinstance(value, (dict, list)):
        return value
    text = str(value or "").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _json_text(value: Any) -> str:
    if value is None or value == {}:
        return "{}" if value == {} else ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, indent=2, ensure_ascii=False)
    return str(value)


def action_to_config(action: Any) -> Dict[str, Any]:
    """Saved action → editor config (inverse of ``config_to_kwargs``)."""
    action_type = getattr(getattr(action, "action_type", None), "value", None) or ""
    raw: Dict[str, Any] = {}
    if dataclasses.is_dataclass(action):
        for f in dataclasses.fields(action):
            if f.name in _BASE_ACTION_FIELDS or f.name.startswith("_"):
                continue
            raw[f.name] = getattr(action, f.name, None)
    if action_type == "template_control":
        cfg = {"template_name": raw.get("template_name") or "", "control_action": raw.get("control_action") or ""}
        cfg.update({k: v for k, v in (raw.get("control_data") or {}).items() if k != "enabled"})
        return cfg
    if action_type in ("game_hook", "obs_control"):
        args = raw.get("hook_arguments") if action_type == "game_hook" else raw.get("obs_arguments")
        cfg = {"operation": raw.get("operation") or ""}
        if action_type == "game_hook":
            cfg["game_id"] = raw.get("game_id") or "ff7"
        for k, v in (args or {}).items():
            cfg[f"arg_{k}"] = v if isinstance(v, (bool, int, float)) else str(v)
        return cfg
    if action_type == "trigger_alert":
        data = dict(raw.get("alert_data") or {})
        try:
            from ..connector_actions import normalize_trigger_alert_type

            alert_type = normalize_trigger_alert_type(raw.get("alert_type")) or "bit"
        except Exception:
            alert_type = raw.get("alert_type") or "bit"
        cfg = {"alert_type": alert_type}
        for k in ("amount", "username", "message", "reward_name", "reward_id", "tier", "currency"):
            if k in data:
                cfg[k] = data[k]
        return cfg
    if action_type == "update_greeting":
        enabled = raw.pop("greeting_enabled", None)
        raw["greeting_enabled"] = "" if enabled is None else ("on" if enabled else "off")
    for key in _JSON_FIELDS.get(action_type, ()):
        raw[key] = _json_text(raw.get(key))
    if action_type == "execute_command" and "timeout" in raw and "timeout_seconds" not in raw:
        raw["timeout_seconds"] = raw.pop("timeout")
    return {k: v for k, v in raw.items() if v is not None}


# ---------------------------------------------------------------------------
#  Summaries for collapsed action cards
# ---------------------------------------------------------------------------


def _quote(text: str, limit: int = 70) -> str:
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return f"“{text}”" if text else ""


def summarize(action_type: Optional[str], cfg: dict, render: Callable[[str], str] = lambda s: s,
              labels: Optional[Dict[str, str]] = None) -> str:
    """One-line summary; ``render`` fills variables with example values."""
    spec = spec_for(action_type)
    if spec is None:
        return "Choose what this action does"
    c = cfg or {}
    labels = labels or {}
    if action_type == "send_chat_message":
        targets = [t.title() if t != "youtube" else "YouTube" for t in (c.get("reply_targets") or [])]
        return " · ".join(p for p in (" + ".join(targets), _quote(render(c.get("message", "")))) if p)
    if action_type in ("send_announcement", "display_banner", "add_greeting", "update_greeting"):
        text = c.get("message") if action_type in ("send_announcement", "display_banner") else c.get("greeting_text")
        extra = ""
        if action_type == "display_banner":
            extra = "until replaced" if c.get("permanent") else f"{c.get('duration', 10)} s"
        return " · ".join(p for p in (_quote(render(text or "")), extra) if p)
    if action_type == "send_discord_message":
        chans = [f"#{ch.get('channel_name') or ch.get('channel_id')}" for ch in (c.get("channels") or []) if isinstance(ch, dict)]
        return " · ".join(p for p in (", ".join(chans), _quote(render(c.get("message", "")))) if p)
    if action_type == "send_greeting":
        return f"Greeting for {render(c.get('username') or '{username}')}"
    if action_type == "trigger_alert":
        alert = labels.get(c.get("alert_type", ""), c.get("alert_type", ""))
        amount = render(str(c.get("amount") or ""))
        return f"{alert} alert" + (f" · amount {amount}" if amount else "")
    if action_type == "template_control":
        tpl, act = c.get("template_name") or "", c.get("control_action") or ""
        return f"{tpl.title()} → {labels.get(act, act).replace('_', ' ')}" if tpl and act else "Choose an overlay"
    if action_type == "websocket_emit":
        return c.get("event_name") or "Choose an event name"
    if action_type == "obs_control":
        op = labels.get(c.get("operation", ""), c.get("operation", ""))
        detail = next((str(v) for k, v in c.items() if k.startswith("arg_") and str(v).strip()), "")
        return " · ".join(p for p in (op, _quote(render(detail), 40)) if p) or "Choose an OBS action"
    if action_type == "scene_box":
        scene, box = str(c.get("scene") or ""), str(c.get("box") or "")
        if not scene or not box:
            return "Choose a scene and a box"
        verb = {"show": "Show", "hide": "Hide"}.get(str(c.get("operation")), "Show / hide")
        return f"{verb} {_scene_box_options(c).get(box, box)} in {_scene_options(c).get(scene, scene)}"
    if action_type == "game_hook":
        return labels.get(c.get("operation", ""), c.get("operation", "")) or "Choose an operation"
    if action_type == "game_lookup":
        game = render(c.get("game") or "")
        return f"Progress of {game}" if game else "Progress of the latest game"
    if action_type == "game_goal_update":
        op = c.get("operation") or "add"
        goal = render(c.get("goal") or "") or "next manual goal"
        game = render(c.get("game") or "") or "latest game"
        amount = render(str(c.get("amount") or "1"))
        verb = {"add": f"+{amount}", "subtract": f"−{amount}", "set": f"= {amount}", "complete": "done", "reset": "reset"}.get(op, op)
        return f"{goal} ({game}) {verb}"
    if action_type in ("logic_if", "wait_until"):
        sym = _LOGIC_SYMBOLS.get(c.get("operator", "equal"), "=")
        check = f"{render(str(c.get('left') or ''))} {sym} {render(str(c.get('right') or ''))}".strip()
        if action_type == "wait_until":
            return f"Until {check} · up to {c.get('timeout_seconds', 30)} s"
        then_n, else_n = c.get("then_count", 1), c.get("else_count", 0)
        tail = f" · otherwise next {else_n}" if else_n else ""
        return f"If {check} → next {then_n}{tail}"
    if action_type == "logic_random":
        n = c.get("count", 2)
        weights = str(c.get("weights") or "").strip()
        return f"One of the next {n}" + (f" · chances {weights}" if weights else "")
    if action_type == "set_variable":
        return f"global.{_bare_variable(c.get('variable')) or '?'} = {_quote(render(str(c.get('value') or '')), 40) or '“”'}"
    if action_type == "change_counter":
        op = c.get("operation") or "add"
        amount = render(str(c.get("amount") or "1"))
        verb = {"add": f"+{amount}", "subtract": f"−{amount}", "reset": "reset to 0"}.get(op, op)
        return f"global.{_bare_variable(c.get('variable')) or '?'} {verb}"
    if action_type in ("twitch_shoutout", "twitch_raid"):
        verb = "Shoutout to" if action_type == "twitch_shoutout" else "Raid"
        return f"{verb} {render(c.get('target') or '')}".strip()
    if action_type == "spotify_control":
        op = c.get("operation") or "toggle"
        label = _SPOTIFY_OPS.get(op, op)
        if op == "volume":
            return f"{label}: {render(str(c.get('value') or ''))}%"
        if op == "queue":
            return " · ".join(p for p in (label, _quote(render(str(c.get("value") or "")), 50)) if p)
        return label
    if action_type == "twitch_create_clip":
        return "Clip" + (" (with stream delay)" if c.get("has_delay") else "")
    if action_type in ("twitch_timeout_user", "twitch_ban_user", "twitch_unban_user"):
        verb = {"twitch_timeout_user": "Time out", "twitch_ban_user": "Ban", "twitch_unban_user": "Unban"}[action_type]
        who = render(c.get("user") or "") or "a viewer"
        if action_type == "twitch_timeout_user":
            return f"{verb} {who} for {render(str(c.get('seconds') or '600'))}s"
        return f"{verb} {who}"
    if action_type == "twitch_delete_message":
        return "Delete the chat message"
    if action_type == "twitch_update_reward":
        verb = _REWARD_CHANGES.get(c.get("change") or "pause", "Change")
        value = render(str(c.get("value") or "")) if c.get("change") in ("cost", "title", "prompt") else ""
        return " · ".join(p for p in (render(c.get("reward") or "") or "Choose a reward", verb, value) if p)
    if action_type == "twitch_stream_marker":
        return " · ".join(p for p in ("Marker", _quote(render(c.get("description") or ""))) if p)
    if action_type == "twitch_set_title":
        return _quote(render(c.get("title") or "")) or "Choose a title"
    if action_type == "twitch_set_game":
        return render(c.get("game") or "") or "Choose a category"
    if action_type == "play_sound":
        if c.get("operation") == "stop":
            return "Stop all sounds"
        return _sound_options({}).get(c.get("pad") or "", c.get("pad") or "") or "Choose a sound"
    if action_type == "set_lights":
        names = _light_options({})
        which = ", ".join(names.get(x, x) for x in c.get("lights") or []) or "All lights"
        what = {"flash": f"flash {render(str(c.get('color') or ''))}", "on": "on", "off": "off"}.get(
            c.get("operation") or "", render(str(c.get("color") or "")))
        return f"{which} · {what}"
    if action_type == "vtube_studio":
        op = c.get("operation") or "hotkey"
        if op == "throw":
            item = c.get("item") or "*"
            return f"Throw {render(str(c.get('count') or '1'))} × {'any item' if item == '*' else item}"
        value = str(c.get(op) or "")
        name = _vtube_options(op + "s")({}).get(value, value)
        return name if op == "hotkey" and name else f"{name} {c.get('mode') or 'on'}" if name else f"Choose {'a hotkey' if op == 'hotkey' else 'an expression'}"
    if action_type == "stream_profile":
        return _stream_profile_options({}).get(c.get("profile") or "", c.get("profile") or "") or "Choose a profile"
    if action_type == "twitch_stream_preset":
        return _stream_preset_options({}).get(c.get("preset") or "", c.get("preset") or "") or "Choose a preset"
    if action_type in ("twitch_start_poll", "twitch_end_poll", "twitch_start_prediction"):
        verb = {"twitch_start_poll": "Start poll", "twitch_end_poll": "End poll",
                "twitch_start_prediction": "Start prediction"}[action_type]
        return f"{verb} · {c.get('template')}" if c.get("template") else "Choose an overlay"
    if action_type == "twitch_resolve_prediction":
        return f"Winner: {render(str(c.get('outcome') or ''))}"
    if action_type == "key_press":
        if c.get("input_type") == "macro":
            try:
                n = len(json.loads(c.get("macro_sequence") or "[]"))
            except (TypeError, ValueError):
                n = 0
            return f"Macro · {n} step{'s' if n != 1 else ''}"
        what = _MOUSE_BUTTONS.get(c.get("key_sequence", ""), "") if c.get("input_type") == "mouse" else render(c.get("key_sequence") or "")
        mode = {"hold": "hold", "repeat": f"×{c.get('repeat_count', 3)}"}.get(c.get("action_mode", ""), "")
        return " ".join(p for p in (what or "No keys yet", mode) if p)
    if action_type == "audio_control":
        target = (c.get("target_application") if c.get("control_type") == "application" else c.get("target_device")) or "Default device"
        mode = c.get("action_mode", "set")
        verb = {"set": f"set to {c.get('volume_level', 50)}%", "set_random": "random volume", "increase": f"up {c.get('volume_step', 10)}%",
                "decrease": f"down {c.get('volume_step', 10)}%", "mute": "mute", "unmute": "unmute", "toggle_mute": "toggle mute"}.get(mode, mode)
        return f"{target} · {verb}"
    if action_type == "api_call":
        return f"{c.get('method', 'POST')} {render(c.get('url') or '')}".strip()
    if action_type == "write_file":
        return f"{'Append to' if c.get('append') else 'Write'} {render(c.get('file_path') or '')}".strip()
    if action_type == "execute_command":
        return _quote(render(c.get("command") or ""), 60)
    return spec.label


def _count(value: Any, default: int) -> int:
    try:
        return max(0, min(50, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return default


def logic_marks(actions: Sequence[dict]) -> List[Tuple[int, str]]:
    """(nesting depth, branch) per action: how If / Pick at random blocks cover the actions after them.

    branch is "then" / "else" (If) or "pick" (Pick at random) for the innermost block, "" when outside all."""
    marks: List[Tuple[int, str]] = [(0, "")] * len(actions)
    for i, action in enumerate(actions):
        if not isinstance(action, dict) or action.get("enabled", True) is False:
            continue
        cfg = action.get("config") or {}
        kind = action.get("type")
        if kind == "logic_if":
            ranges = [("then", _count(cfg.get("then_count"), 1)), ("else", _count(cfg.get("else_count"), 0))]
        elif kind == "logic_random":
            ranges = [("pick", _count(cfg.get("count"), 2))]
        else:
            continue
        start = i + 1
        for branch, n in ranges:
            for j in range(start, min(len(actions), start + n)):
                marks[j] = (marks[j][0] + 1, branch)
            start += n
    return marks


def action_type_options() -> Dict[str, str]:
    return {k: s.label for k, s in ACTION_SPECS.items()}


def grouped_specs() -> List[Tuple[str, str, List[ActionSpec]]]:
    out = []
    for group, icon in ACTION_GROUPS:
        specs = [s for s in ACTION_SPECS.values() if s.group == group]
        if specs:
            out.append((group, icon, specs))
    return out


def variable_fields(action_type: Optional[str]) -> Sequence[str]:
    spec = spec_for(action_type)
    return [f.key for f in spec.fields if f.variables] if spec else []
