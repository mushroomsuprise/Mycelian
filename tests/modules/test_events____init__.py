# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""``modules.events`` exports the bus, context and model names the platform services import."""

from __future__ import annotations

from modules import events
from modules.events import bus, context, model


def test_every_exported_name_exists_once():
    assert len(events.__all__) == len(set(events.__all__))
    assert [name for name in events.__all__ if not hasattr(events, name)] == []


def test_exports_are_the_submodules_own_objects():
    homes = {
        bus: ("DispatchReport", "EventBus", "get_bus", "publish", "publish_async"),
        context: ("current_event", "event_scope", "stamp_current"),
        model: ("Event", "new_event_id"),
    }
    assert {name for names in homes.values() for name in names} == set(events.__all__)
    for module, names in homes.items():
        for name in names:
            assert getattr(events, name) is getattr(module, name), name
