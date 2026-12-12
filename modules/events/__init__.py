# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Unified inbound events: every platform event becomes one :class:`Event` on one bus.

See :mod:`modules.events.bus` for dispatch and :mod:`modules.events.sinks` for the
payloads each destination takes.
"""

from .bus import DispatchReport, EventBus, get_bus, publish, publish_async
from .context import current_event, event_scope, stamp_current
from .model import Event, new_event_id

__all__ = ["DispatchReport", "Event", "EventBus", "current_event", "event_scope", "get_bus", "new_event_id",
           "publish", "publish_async", "stamp_current"]
