# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/spore_studio/editor_view.py (NiceGUI iframe host)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402

from modules import notification_engine  # noqa: E402
from modules.uiwindows.spore_studio import editor_view as ev  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class FakeEl:
    def __init__(self):
        self.prop_calls = []
        self.style_calls = []

    def props(self, value):
        self.prop_calls.append(value)
        return self

    def style(self, value):
        self.style_calls.append(value)
        return self


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(ev, "_live_state", {"current": None})
    monkeypatch.setattr(ev, "_INJECTED_CSS", {"injected": False})
    monkeypatch.setattr(ev, "web_engine_module", SimpleNamespace(web_engine_instance=None))
    notes = []
    monkeypatch.setattr(notification_engine, "notify", lambda *a, **k: notes.append((a, k)))
    # Load watchdogs (_watch_load) are recorded, never run, unless a test drives them.
    monkeypatch.setattr(ev, "layout_schedule", lambda *a, **k: None)
    return notes


def _server(monkeypatch, running=True, port=5123):
    inst = SimpleNamespace(is_running=running, port=port)
    monkeypatch.setattr(ev, "web_engine_module", SimpleNamespace(web_engine_instance=inst))
    return inst


# ---------------------------------------------------------------- _editor_url

def test_editor_url_no_instance():
    assert ev._editor_url() == ""


def test_editor_url_not_running(monkeypatch):
    _server(monkeypatch, running=False)
    assert ev._editor_url() == ""


def test_editor_url_running_with_port(monkeypatch):
    _server(monkeypatch, port=6001)
    assert ev._editor_url() == "http://127.0.0.1:6001/_spore_studio_editor"


def test_editor_url_port_fallback(monkeypatch):
    _server(monkeypatch, port=0)
    assert ev._editor_url() == "http://127.0.0.1:5000/_spore_studio_editor"


def test_state_shape():
    assert ev._state() == {"iframe": None, "placeholder": None, "container": None,
                           "pending_template": ""}


# ---------------------------------------------------------------- _refresh_iframe

def test_refresh_without_elements_is_noop():
    ev._refresh_iframe({"iframe": None, "placeholder": FakeEl()})
    ev._refresh_iframe({"iframe": FakeEl(), "placeholder": None})


def test_refresh_server_down_shows_placeholder():
    iframe, ph = FakeEl(), FakeEl()
    ev._refresh_iframe({"iframe": iframe, "placeholder": ph, "pending_template": "keep"})
    assert iframe.prop_calls == ["src="]
    assert iframe.style_calls == ["display:none"]
    assert ph.style_calls == ["display:flex"]


def test_refresh_server_up_sets_cache_busted_src(monkeypatch):
    _server(monkeypatch, port=7000)
    monkeypatch.setattr(ev.time, "time", lambda: 12.345)
    iframe, ph = FakeEl(), FakeEl()
    state = {"iframe": iframe, "placeholder": ph, "pending_template": " my tpl/1 "}
    ev._refresh_iframe(state)
    assert iframe.style_calls == ["display:block"]
    assert iframe.prop_calls == [
        'src="http://127.0.0.1:7000/_spore_studio_editor?_cb=12345&template=my%20tpl/1"'
    ]
    assert ph.style_calls == ["display:none"]
    assert "pending_template" not in state
    ev._refresh_iframe(state)
    assert iframe.prop_calls[-1].endswith('?_cb=12345"')
    # the open scene rides along too
    state["pending_scene"] = "main scene"
    ev._refresh_iframe(state)
    assert iframe.prop_calls[-1].endswith('?_cb=12345&scene=main%20scene"')
    assert "pending_scene" not in state


class FakeLabel:
    def __init__(self, text=""):
        self.text = text
        self.name = ""


def test_editor_that_never_reports_ready_shows_didnt_load(monkeypatch):
    _server(monkeypatch, port=7000)
    scheduled = []
    monkeypatch.setattr(ev, "layout_schedule",
                        lambda interval, cb, once=False: scheduled.append((interval, cb, once)))
    iframe, ph = FakeEl(), FakeEl()
    title, body, icon = FakeLabel(), FakeLabel(), FakeLabel()
    state = {"iframe": iframe, "placeholder": ph, "placeholder_title": title,
             "placeholder_body": body, "placeholder_icon": icon}
    ev._live_state["current"] = state
    ev._refresh_iframe(state)
    (interval, check, once), = scheduled
    assert interval == ev.LOAD_TIMEOUT_S and once is True
    check()  # nothing came back
    assert ph.style_calls[-1] == "display:flex"
    assert title.text == "Spore Studio didn't load" and icon.name == "error_outline"
    # a late "ready" hides it again
    ev.on_editor_host(SimpleNamespace(args={"action": "ready"}))
    assert ph.style_calls[-1] == "display:none" and state["placeholder_mode"] == ""
    # a load that reports ready in time never shows it
    ev._refresh_iframe(state)
    ev.on_editor_host(SimpleNamespace(args={"action": "ready"}))
    n = len(ph.style_calls)
    scheduled[-1][1]()
    assert len(ph.style_calls) == n
    # an older load's watchdog is ignored once a newer load started
    ev._refresh_iframe(state)
    stale = scheduled[-2][1]
    ev._refresh_iframe(state)
    stale()
    assert ph.style_calls[-1] == "display:none"


def test_editor_host_reload_and_open_external(monkeypatch, isolate):
    _server(monkeypatch, port=5002)
    monkeypatch.setattr(ev.time, "time", lambda: 1.0)
    opened = []
    monkeypatch.setattr(ev.webbrowser, "open", lambda url, new=0: opened.append(url))
    iframe, ph = FakeEl(), FakeEl()
    state = {"iframe": iframe, "placeholder": ph}
    ev._live_state.update({"current": state, "dirty": True})
    # Reload: the editor already asked about unsaved edits, so no second question here
    ev.on_editor_host(SimpleNamespace(args={"action": "reload", "template": "my alert", "scene": "s1"}))
    assert iframe.prop_calls[-1] == 'src="http://127.0.0.1:5002/_spore_studio_editor?_cb=1000&template=my%20alert&scene=s1"'
    assert ev.spore_studio_has_unsaved_changes() is False
    ev.on_editor_host(SimpleNamespace(args={"action": "open-external", "template": "a&b", "scene": "x y"}))
    assert opened == ["http://127.0.0.1:5002/_spore_studio_editor?external=1&template=a%26b&scene=x%20y"]
    ev.on_editor_host(SimpleNamespace(args={"action": "open-external", "template": ""}))
    assert opened[-1].endswith("?external=1"), "no template open: none added"
    # unknown actions and malformed events do nothing
    n = len(iframe.prop_calls)
    ev.on_editor_host(SimpleNamespace(args={"action": "explode"}))
    ev.on_editor_host(SimpleNamespace(args=None))
    assert len(iframe.prop_calls) == n and len(opened) == 2
    ev._live_state["current"] = None
    ev.on_editor_host(SimpleNamespace(args={"action": "reload"}))
    ev.on_editor_host(SimpleNamespace(args={"action": "ready"}))


def test_editor_host_import_opens_the_file_question(monkeypatch):
    from modules.uiwindows import packs_ui

    asked = []
    monkeypatch.setattr(packs_ui, "import_pack", lambda *a: asked.append(a))
    ev.on_editor_host(SimpleNamespace(args={"action": "import"}))
    assert asked == [()]


def test_editor_host_export_to_asks_for_a_folder(monkeypatch):
    from modules.uiwindows import template_bundle_ui

    asked = []
    monkeypatch.setattr(template_bundle_ui, "export_template_to", lambda name, source: asked.append((name, source)))
    ev.on_editor_host(SimpleNamespace(args={"action": "export-to", "template": " neon "}))
    ev.on_editor_host(SimpleNamespace(args={"action": "export-to", "template": ""}))
    assert asked == [("neon", "spore_studio")]


# ---------------------------------------------------------------- open_template

def test_open_template_blank_ignored():
    ev.open_template("  ")
    ev.open_template(None)
    assert ev._live_state == {"current": None}


def test_open_template_before_tab_exists_is_queued():
    ev.open_template("  alerts ")
    assert ev._live_state["pending_template"] == "alerts"


def test_open_template_with_live_state_refreshes(monkeypatch):
    calls = []
    monkeypatch.setattr(ev, "_refresh_iframe", lambda s: calls.append(dict(s)))
    state = {"iframe": None}
    ev._live_state["current"] = state
    ev.open_template("a")
    assert state["pending_template"] == "a" and calls == []
    state["iframe"] = object()
    ev.open_template("b")
    assert calls and calls[0]["pending_template"] == "b"


# ---------------------------------------------------------------- _open_externally

def test_open_externally_server_down_warns(monkeypatch, isolate):
    opened = []
    monkeypatch.setattr(ev.webbrowser, "open", lambda *a, **k: opened.append(a))
    ev._open_externally()
    assert opened == []
    (args, kwargs), = isolate
    assert kwargs["type"] == "warning" and kwargs["source"] == "overlay_server"


def test_open_externally_opens_browser(monkeypatch, isolate):
    _server(monkeypatch, port=5555)
    opened = []
    monkeypatch.setattr(ev.webbrowser, "open", lambda url, new=0: opened.append((url, new)))
    ev._open_externally()
    assert opened == [("http://127.0.0.1:5555/_spore_studio_editor?external=1", 2)]
    assert isolate == []


def test_open_externally_reopens_the_template_open_in_the_app(monkeypatch, isolate):
    from types import SimpleNamespace as NS

    _server(monkeypatch, port=5555)
    opened = []
    monkeypatch.setattr(ev.webbrowser, "open", lambda url, new=0: opened.append(url))
    ev.on_editor_dirty(NS(args={"dirty": False, "template": "my alerts&co"}))
    ev._open_externally()
    assert opened == ["http://127.0.0.1:5555/_spore_studio_editor?external=1&template=my%20alerts%26co"]
    ev.on_editor_dirty(NS(args={"dirty": False, "template": ""}))  # no template open
    ev._open_externally()
    assert opened[-1].endswith("?external=1")
    ev.on_editor_dirty(NS(args={"dirty": True}))  # an older editor without the name: keep the last one
    assert ev._live_state["template"] == ""


def test_open_externally_browser_error_notifies(monkeypatch, isolate):
    _server(monkeypatch, port=5555)

    def boom(*_a, **_k):
        raise RuntimeError("no browser")

    monkeypatch.setattr(ev.webbrowser, "open", boom)
    ev._open_externally()
    (args, kwargs), = isolate
    assert kwargs["type"] == "error"
    assert kwargs["actions"][0]["text"].endswith("?external=1")
    assert "RuntimeError: no browser" in kwargs["details"]


# ---------------------------------------------------------------- full tab build

def _capture_schedule(monkeypatch):
    scheduled = []
    monkeypatch.setattr(ev, "layout_schedule",
                        lambda interval, cb, once=False: scheduled.append((interval, cb, once)))
    return scheduled


def test_tab_builds_placeholder_and_polls(monkeypatch):
    scheduled = _capture_schedule(monkeypatch)
    head = []
    monkeypatch.setattr(ev.ui, "add_head_html", lambda html, shared=False: head.append(html))

    async def check(user):
        # Reload and Open in browser live in the editor's own top bar now.
        await user.should_not_see("Reload editor")
        await user.should_not_see("Open externally")
        state = ev._live_state["current"]
        assert state["iframe"] is not None and state["body"] is not None
        # first poll (0.5s), server down -> placeholder visible, reschedule
        assert scheduled[0][0] == 0.5 and scheduled[0][2] is True
        scheduled[0][1]()
        assert state["placeholder"]._style.get("display") == "flex"
        await user.should_see("Waiting for the overlay server to start…")
        assert scheduled[1][0] == 1.5
        # Retry with the server up loads the iframe
        _server(monkeypatch, port=5999)
        user.find("Retry").click()
        assert "127.0.0.1:5999" in state["iframe"]._props["src"]
        assert state["placeholder"]._style.get("display") == "none"
        # next poll finds the URL and stops rescheduling (only the load watchdog is added)
        n = len(scheduled)
        scheduled[1][1]()
        assert len(scheduled) == n + 1 and scheduled[-1][0] == ev.LOAD_TIMEOUT_S

    run_ui(ev.create_spore_studio_tab, check)
    assert ev._INJECTED_CSS["injected"] is True
    assert any("spore-studio-tab-css" in h for h in head)


def test_poll_gives_up_after_budget(monkeypatch):
    scheduled = _capture_schedule(monkeypatch)
    monkeypatch.setattr(ev.ui, "add_head_html", lambda *a, **k: None)
    refreshes = []
    monkeypatch.setattr(ev, "_refresh_iframe", lambda state: refreshes.append(state))

    async def check(user):
        scheduled[0][1]()
        # drive the re-polls until the budget (40) runs out
        for _ in range(60):
            if len(scheduled) == 1:
                break
            interval, cb, _once = scheduled.pop()
            cb()
        assert len(scheduled) == 1
        assert len(refreshes) == 41  # first poll + 40 retries

    run_ui(ev.create_spore_studio_tab, check)


def test_tab_picks_up_pending_template_and_buttons(monkeypatch):
    _capture_schedule(monkeypatch)
    monkeypatch.setattr(ev.ui, "add_head_html", lambda *a, **k: None)
    ev.open_template("queued")
    opened = []
    monkeypatch.setattr(ev.webbrowser, "open", lambda url, new=0: opened.append(url))

    async def check(user):
        state = ev._live_state["current"]
        assert state["pending_template"] == "queued"
        assert "pending_template" not in ev._live_state
        _server(monkeypatch, port=5001)
        user.find("Retry").click()
        assert state["iframe"]._props["src"].endswith("&template=queued")
        ev.on_editor_host(SimpleNamespace(args={"action": "open-external"}))
        assert opened == ["http://127.0.0.1:5001/_spore_studio_editor?external=1"]
        # open_template now goes straight to the live iframe
        ev.open_template("next one")
        assert state["iframe"]._props["src"].endswith("&template=next%20one")

    run_ui(ev.create_spore_studio_tab, check)


def test_inject_css_only_once(monkeypatch):
    _capture_schedule(monkeypatch)
    head, js = [], []
    monkeypatch.setattr(ev.ui, "add_head_html", lambda html, shared=False: head.append(html))
    monkeypatch.setattr(ev.ui, "run_javascript", lambda code: js.append(code))

    def build():
        ev.create_spore_studio_tab()
        ev.create_spore_studio_tab()

    run_ui(build)
    assert len(head) == 1 and len(js) == 1
    assert "spore-nudge" in js[0]
    # Forwarding is gated on a click in the editor (behaviour: tests/js/spore_host_nudge.test.mjs).
    assert "spore-pointer" in js[0]


def test_dirty_reports_and_guarded_reload(monkeypatch):
    from types import SimpleNamespace as NS

    from modules import ui_dialog_layout

    ev.on_editor_dirty(NS(args={"dirty": True}))
    assert ev.spore_studio_has_unsaved_changes() is True
    reloads, asked = [], []
    monkeypatch.setattr(ev, "_refresh_iframe", lambda state: reloads.append(dict(state)))
    monkeypatch.setattr(ui_dialog_layout, "confirm_dialog", lambda *a, **kw: asked.append(kw))
    state = {"iframe": object(), "pending_template": "x"}
    ev._reload_guarded(state, "msg")
    assert reloads == [] and len(asked) == 1
    asked[0]["on_cancel"]()  # keep editing: the pending template is dropped
    assert "pending_template" not in state
    asked[0]["on_confirm"]()
    assert len(reloads) == 1 and ev.spore_studio_has_unsaved_changes() is False
    ev._reload_guarded(state, "msg")  # clean: reloads straight away
    assert len(reloads) == 2 and len(asked) == 1
    ev.on_editor_dirty(NS(args=None))  # malformed: ignored
    assert ev.spore_studio_has_unsaved_changes() is False


# ---------------------------------------------------------------- open_guide

def test_open_guide_waits_for_the_editor(monkeypatch):
    _server(monkeypatch, port=6001)
    ev.open_guide("no_such_guide")
    assert "pending_guide" not in ev._live_state
    ev.open_guide("sub_goal")
    assert ev._live_state["pending_guide"] == "sub_goal"
    iframe = FakeEl()
    state = {"iframe": iframe, "placeholder": FakeEl(), "pending_guide": ev._live_state.pop("pending_guide")}
    ev._refresh_iframe(state)
    assert "&guide=sub_goal" in iframe.prop_calls[-1] and "pending_guide" not in state


def test_open_guide_in_a_loaded_editor_keeps_unsaved_edits(monkeypatch):
    scripts, reloads = [], []
    monkeypatch.setattr(ev, "ui", SimpleNamespace(run_javascript=scripts.append))
    monkeypatch.setattr(ev, "_refresh_iframe", lambda s: reloads.append(s.get("pending_guide")))
    state = {"iframe": FakeEl(), "ready": True}
    ev._live_state["current"] = state
    ev.open_guide("subathon")
    assert reloads == [] and "guide: 'subathon'" in scripts[0] and "spore-guide" in scripts[0]
    state["ready"] = False  # still loading: the guide goes with the next load
    ev.open_guide("subathon")
    assert reloads == ["subathon"] and len(scripts) == 1


# ---------------------------------------------------------------- news for an open editor

def test_an_open_editor_hears_about_renamed_and_deleted_templates():
    ev.tell_template_renamed("a", "b")  # no editor open: nothing to tell
    sent = []
    frame = SimpleNamespace(client=SimpleNamespace(run_javascript=sent.append))
    ev._live_state["current"] = {"iframe": frame, "ready": True}
    ev.tell_template_renamed('a"b', "c")
    ev.tell_template_deleted("d")
    assert '{"source": "mycelian-host", "type": "spore_template_renamed", "old": "a\\"b", "new": "c"}' in sent[0]
    assert '{"source": "mycelian-host", "type": "spore_template_deleted", "name": "d"}' in sent[1]

    def closed(_code):
        raise RuntimeError("the window is gone")

    ev._live_state["current"] = {"iframe": SimpleNamespace(client=SimpleNamespace(run_javascript=closed)), "ready": True}
    ev.tell_template_deleted("d")
