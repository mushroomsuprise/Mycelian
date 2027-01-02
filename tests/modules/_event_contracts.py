# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Capture what a platform sends to every destination, for golden contract tests.

The event-bus migration must not change any payload an overlay, alert, connector, chatbot or
statistics consumer sees, except for the additive keys in :data:`ADDITIVE_KEYS`. A contract
test drives a platform's handler with every destination faked at its lowest level, records
what each one got (normalized: values that change every run become ``"<v>"``), and compares
that with a JSON file captured from the code before the migration.

Regenerate a golden file only on purpose:
``MYCELIAN_WRITE_CONTRACTS=1 python -m pytest tests/modules/test_events__contracts.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

CONTRACT_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "event_contracts"
VOLATILE_KEYS = frozenset({"timestamp", "alert_id", "event_id", "now"})
# is_prime and total: names the overlay rules offer, added to the payloads that missed them.
ADDITIVE_KEYS = frozenset({"event_id", "platform", "blocked", "is_simulation", "is_prime", "total"})


def _normalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): ("<v>" if k in VOLATILE_KEYS and v not in (None, "") else _normalize(v))
                for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(type(value).__name__)


class Capture:
    """Fakes every destination and records what it receives, per destination."""

    def __init__(self) -> None:
        self.calls: Dict[str, List[Any]] = {}
        self.raw: Dict[str, List[Any]] = {}

    def add(self, sink: str, payload: Any) -> None:
        self.calls.setdefault(sink, []).append(_normalize(payload))
        self.raw.setdefault(sink, []).append(payload)

    def install(self, monkeypatch) -> "Capture":
        from modules import (alert_processor, alertutils, chat_moderation, chat_pulse, chatbot, chatbot_manager,
                             connector_integration, connector_manager, live_platforms, notification_engine,
                             statistics_manager, web_engine)
        from modules.uiwindows import activity_feed

        cap = self
        # No chat combo from an earlier test: viewers sending the same text would add one here.
        monkeypatch.setattr(chat_pulse, "_pulse", None)

        class Engine:
            def new_message(self, m):
                cap.add("new-message", m)

            def instant_alert(self, a):
                cap.add("instant_alert", a)

            def safe_emit(self, name, data=None):
                cap.add(f"socket:{name}", data)
                return True

            def __getattr__(self, name):
                if name.startswith("_"):
                    raise AttributeError(name)
                return lambda *a, **k: cap.add(f"engine:{name}", list(a))

        monkeypatch.setattr(web_engine, "web_engine_instance", Engine())
        monkeypatch.setattr(live_platforms, "chat_overlay_enabled", lambda flag: True)
        monkeypatch.setattr(alertutils.alert_state_manager, "store_completed_alert",
                            lambda aid, d: cap.add("stored_alert", d))
        monkeypatch.setattr(alert_processor, "enqueue_alert", lambda a: cap.add("next_alert", dict(vars(a))))
        for name in ("fetch_follow_alert", "fetch_sub_alert", "fetch_resub_alert", "fetch_giftsub_alert",
                     "fetch_bits_alert", "fetch_raid_alert", "fetch_donation_alert"):
            monkeypatch.setattr(alertutils, name, lambda *a: alertutils.AlertObj())
        monkeypatch.setattr(activity_feed, "add_alert_to_feed", lambda **kw: cap.add("feed", kw))
        async def add_event(d):
            cap.add("connector", d)

        fake_connectors = SimpleNamespace(
            is_running=True,
            _schedule_event_on_connector_loop=lambda d: cap.add("connector", d) or True,
            add_event=add_event,
        )
        monkeypatch.setattr(connector_integration, "get_manager", lambda: fake_connectors)
        monkeypatch.setattr(connector_manager, "get_manager", lambda: fake_connectors)
        monkeypatch.setattr(notification_engine, "notify", lambda *a, **k: cap.add("notify", k.get("title", "")))

        class Chatbot:
            def process_greeting(self, user_id, username):
                return None

            def message_may_call_api(self, msg):
                return False

            def process_chat_message(self, msg):
                cap.add("chat_command", msg)
                return None

            def process_event(self, etype, data):
                cap.add("chatbot_event", {"type": getattr(etype, "value", etype), "data": data})
                return None

        monkeypatch.setattr(chatbot_manager, "get_manager", lambda: Chatbot())
        monkeypatch.setattr(chatbot, "deliver_chatbot_output", lambda *a, **k: cap.add("chatbot_reply", [a, k]))

        class Stats:
            def __getattr__(self, name):
                return lambda *a, **k: cap.add("stats", {"call": name, "args": list(a), "kwargs": k})

        monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: Stats())
        monkeypatch.setattr(chat_moderation, "get_moderation",
                            lambda: SimpleNamespace(check=lambda m: None, handle=lambda m: None))
        return self


def strip_additive(actual: Any, golden: Any, additive: Any = ADDITIVE_KEYS) -> Any:
    """*actual* without additive keys the golden payload didn't have."""
    if isinstance(actual, dict) and isinstance(golden, dict):
        return {k: strip_additive(v, golden.get(k), additive) for k, v in actual.items()
                if k in golden or k not in additive}
    if isinstance(actual, list) and isinstance(golden, list) and len(actual) == len(golden):
        return [strip_additive(a, g, additive) for a, g in zip(actual, golden)]
    return actual


def check_contract(name: str, scenario: str, calls: Dict[str, List[Any]], new_sinks: Any = (),
                   extra_keys: Any = None) -> None:
    """Compare with the golden file. *new_sinks* are destinations the migration adds on purpose;
    *extra_keys* maps a destination to keys it may gain on purpose (besides ADDITIVE_KEYS)."""
    path = CONTRACT_DIR / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if os.environ.get("MYCELIAN_WRITE_CONTRACTS"):
        data[scenario] = calls
        CONTRACT_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return
    assert scenario in data, f"no golden contract {name}:{scenario}"
    golden = data[scenario]
    added = set(calls) - set(golden)
    assert added <= set(new_sinks) and set(golden) <= set(calls), f"{scenario}: destinations differ"
    for sink, payloads in golden.items():
        additive = ADDITIVE_KEYS | frozenset((extra_keys or {}).get(sink, ()))
        assert strip_additive(calls[sink], payloads, additive) == payloads, f"{scenario}: {sink} payload changed"
