# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Alerts tab dialogs for :mod:`modules.alert_rules`.

* "Rules for <type>" (from each alert type's list): priority, interrupt, minimum
  amount / months, skip anonymous, ignored users.
* "Voice settings" (from the Text-to-speech section): engine (browser or Microsoft
  Edge neural), voice, minimum amount, length cap, blocked words, and a preview.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Callable, List

from nicegui import background_tasks, run, ui

from .. import alert_rules
from ..notification_engine import notify
from ..ui_buttons import outline_button, primary_button
from ..ui_dialog_layout import dialog_width
from .unread_guard import UnreadGuard

logger = logging.getLogger(__name__)

_AMOUNT_LABELS = {
    "bits": "Minimum bits", "donations": "Minimum donation", "raids": "Minimum raiders",
    "giftsubs": "Minimum gifted subs", "streaks": "Minimum streak", "hypetrain": "Minimum level",
    "points": "Minimum reward cost",
}
_ANONYMOUS_TABS = {"bits", "giftsubs", "donations"}


def _overlay_url(path: str) -> str:
    """Full overlay-server URL for an ``assets/...`` path (the app window doesn't serve assets)."""
    from .. import web_engine

    engine = getattr(web_engine, "web_engine_instance", None)
    port = int(getattr(engine, "port", 0) or 5000)
    return f"http://127.0.0.1:{port}/{path.lstrip('/')}"


def _split(text: Any) -> List[str]:
    return [w.strip() for w in str(text or "").replace("\n", ",").split(",") if w.strip()]


def _guard(dialog: Any, reopen: Callable[[], None]) -> Callable[[], bool]:
    """Whether saving must wait because the saved rules couldn't be read. Call while filling the dialog."""
    guard = UnreadGuard()
    guard._note_shown(alert_rules.rules_unread())

    def again() -> None:
        dialog.close()
        reopen()

    return lambda: guard._save_blocked(alert_rules.rules_unread(), again)


def open_type_rules_dialog(tab_type: str, tab_label: str) -> None:
    """Rules for one alert type (applied to every alert of that type)."""
    runtime_types = alert_rules.TAB_RUNTIME_TYPES.get(tab_type, [tab_type])
    rules = alert_rules.get_rules()
    current = rules.for_type(runtime_types[0])
    if tab_type == "subs":
        current = replace(current, min_months=rules.for_type("resub").min_months)

    with ui.dialog().props("persistent") as dialog, ui.card().classes(f"{dialog_width('md')} p-4 gap-3"):
        blocked_now = _guard(dialog, lambda: open_type_rules_dialog(tab_type, tab_label))
        ui.label(f"Rules for {tab_label}").classes("text-lg font-semibold")
        ui.label("These apply to every alert of this type. Test alerts and replays always play.").classes(
            "secondary-text text-sm")
        enabled = ui.switch(f"Play {tab_label} alerts", value=current.enabled).props("dense").tooltip(
            "When off, these events only show in the activity feed. A stream profile can switch this too.")
        with ui.row().classes("w-full items-center no-wrap gap-3"):
            priority = ui.number("Priority", value=current.priority, min=-10, max=10, step=1, format="%d").props(
                "outlined dense").classes("w-32")
            ui.label("Higher plays first when alerts are waiting. Same priority keeps arrival order.").classes(
                "secondary-text text-xs grow")
        interrupt = ui.switch("Interrupt a lower-priority alert that is playing", value=current.interrupt).props("dense")
        ui.separator()
        ui.label("Skip these events").classes("font-semibold")
        amount = None
        if tab_type in _AMOUNT_LABELS:
            amount = ui.number(_AMOUNT_LABELS[tab_type], value=current.min_amount or None, min=0,
                               placeholder="No minimum").props("outlined dense clearable").classes("w-full")
        months = None
        if tab_type == "subs":
            months = ui.number("Minimum resub months", value=current.min_months or None, min=0, step=1,
                               placeholder="No minimum").props("outlined dense clearable").classes("w-full")
        anonymous = None
        if tab_type in _ANONYMOUS_TABS:
            anonymous = ui.switch("Skip anonymous", value=current.skip_anonymous).props("dense")
        ignore = ui.textarea("Ignore these users", value=", ".join(current.ignore_users),
                             placeholder="Bots or alt accounts, separated by commas").props(
            "outlined dense autogrow").classes("w-full")

        def save() -> None:
            if blocked_now():
                return
            updated = alert_rules.get_rules()
            for runtime in runtime_types:
                base = updated.for_type(runtime)
                updated.types[runtime] = replace(
                    base,
                    enabled=bool(enabled.value),
                    priority=int(priority.value or 0),
                    interrupt=bool(interrupt.value),
                    min_amount=float(amount.value or 0) if amount is not None else base.min_amount,
                    min_months=int(months.value or 0) if (months is not None and runtime == "resub") else base.min_months,
                    skip_anonymous=bool(anonymous.value) if anonymous is not None else base.skip_anonymous,
                    ignore_users=_split(ignore.value),
                )
            if alert_rules.save_rules(updated):
                dialog.close()
                notify(f"{tab_label} rules saved", type="success", source="alerts")
            else:
                notify("", type="error", source="alerts", title=f"Couldn't save the {tab_label} rules",
                       hint="Try again.")

        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            primary_button("Save", save, icon="check")
    dialog.open()


def open_tts_dialog() -> None:
    """Voice settings for every spoken alert."""
    t = alert_rules.get_rules().tts

    with ui.dialog().props("persistent") as dialog, ui.card().classes(f"{dialog_width('lg')} p-4 gap-3"):
        blocked_now = _guard(dialog, open_tts_dialog)
        ui.label("Voice settings").classes("text-lg font-semibold")
        ui.label("For every alert that has “Speak this alert” on.").classes("secondary-text text-sm")
        engine = ui.toggle({"browser": "Browser voice", "edge": "Microsoft neural voice"}, value=t.engine).props(
            "no-caps dense")
        edge_note = ui.label(
            "Natural-sounding voices from Microsoft's online speech service. Needs an internet connection; "
            "if it can't be reached, the browser voice speaks instead."
        ).classes("secondary-text text-xs")
        browser_note = ui.label(
            "Uses a voice installed where OBS runs. Type part of its name (e.g. “Zira”, “Samantha”); "
            "the list below shows the voices on this computer."
        ).classes("secondary-text text-xs")
        # The saved voice has to be an option from the start; the full list comes a moment later.
        voice = ui.select(options=[t.voice] if t.voice else [], value=t.voice or None, label="Voice", with_input=True,
                          new_value_mode="add-unique").props("outlined dense clearable").classes("w-full")

        def refresh_voice_options() -> None:
            is_edge = engine.value == "edge"
            edge_note.set_visibility(is_edge)
            browser_note.set_visibility(not is_edge)
            if is_edge:
                voice.set_options(list(alert_rules.EDGE_VOICES) + ([t.voice] if t.voice and t.voice not in alert_rules.EDGE_VOICES else []),
                                  value=voice.value if voice.value in alert_rules.EDGE_VOICES or voice.value == t.voice else alert_rules.EDGE_VOICES[0])
                background_tasks.create(_load_all_edge_voices(voice), name="tts-edge-voices")
            else:
                background_tasks.create(_load_browser_voices(voice), name="tts-browser-voices")

        engine.on_value_change(lambda _e: refresh_voice_options())
        with ui.row().classes("w-full no-wrap gap-3"):
            min_amount = ui.number("Only speak from this amount", value=t.min_amount or None, min=0,
                                   placeholder="Always").props("outlined dense clearable").classes("grow")
            max_chars = ui.number("Longest message (characters)", value=t.max_chars or None, min=0, step=10,
                                  placeholder="No limit").props("outlined dense clearable").classes("grow")
        blocked = ui.textarea("Words not to say", value=", ".join(t.blocked_words),
                              placeholder="Separated by commas; each is spoken as “beep”").props(
            "outlined dense autogrow").classes("w-full")

        def current() -> alert_rules.TtsRules:
            return alert_rules.TtsRules(
                engine=str(engine.value or "browser"),
                voice=str(voice.value or ""),
                min_amount=float(min_amount.value or 0),
                max_chars=int(max_chars.value or 0),
                blocked_words=_split(blocked.value),
            )

        async def preview() -> None:
            sample = "Thanks for the follow, Mycelian test!"
            settings = current()
            if settings.engine == "edge":
                try:
                    from .. import tts_edge

                    path = await run.io_bound(tts_edge.synthesize, sample, settings.voice or alert_rules.EDGE_VOICES[0])
                except Exception as exc:
                    notify("", type="warning", source="alerts", title="Couldn't reach the neural voice service",
                           hint="Check the internet connection. Alerts fall back to the browser voice.",
                           details=f"{type(exc).__name__}: {exc}")
                    return
                ui.run_javascript(f"new Audio({_overlay_url(path)!r}).play()")
            else:
                ui.run_javascript(
                    "(function(){var u=new SpeechSynthesisUtterance(" + repr(sample) + ");"
                    "var want=" + repr(settings.voice.lower()) + ";if(want){var v=speechSynthesis.getVoices();"
                    "var m=v.find(function(x){return x.name.toLowerCase()===want})||"
                    "v.find(function(x){return x.name.toLowerCase().indexOf(want)>=0});if(m)u.voice=m;}"
                    "speechSynthesis.cancel();speechSynthesis.speak(u);})()")

        def save() -> None:
            if blocked_now():
                return
            updated = alert_rules.get_rules()
            updated.tts = current()
            if alert_rules.save_rules(updated):
                dialog.close()
                notify("Voice settings saved", type="success", source="alerts")
            else:
                notify("", type="error", source="alerts", title="Couldn't save the voice settings", hint="Try again.")

        with ui.row().classes("w-full items-center gap-2 mt-2"):
            outline_button("Preview", preview, icon="play_arrow")
            ui.element("div").classes("grow")
            ui.button("Cancel", on_click=dialog.close).props("flat")
            primary_button("Save", save, icon="check")
    refresh_voice_options()
    dialog.open()


async def _load_browser_voices(select: Any) -> None:
    try:
        names = await ui.run_javascript(
            "new Promise(function(r){var v=speechSynthesis.getVoices();if(v.length){r(v.map(function(x){return x.name}));return;}"
            "speechSynthesis.onvoiceschanged=function(){r(speechSynthesis.getVoices().map(function(x){return x.name}))};"
            "setTimeout(function(){r(speechSynthesis.getVoices().map(function(x){return x.name}))},1500);})",
            timeout=3.0,
        )
    except Exception:
        names = []
    options = sorted({str(n) for n in (names or []) if n})
    if select.value and select.value not in options:
        options.insert(0, select.value)
    if not getattr(select, "is_deleted", False):
        select.set_options(options, value=select.value)


async def _load_all_edge_voices(select: Any) -> None:
    try:
        from .. import tts_edge

        names = await tts_edge.list_voices()
    except Exception:
        return  # offline: the short built-in list stays
    if getattr(select, "is_deleted", False):
        return
    options = list(dict.fromkeys(list(alert_rules.EDGE_VOICES) + names))
    if select.value and select.value not in options:
        options.insert(0, select.value)
    select.set_options(options, value=select.value)
