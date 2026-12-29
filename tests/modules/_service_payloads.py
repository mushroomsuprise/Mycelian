# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Messages the services really send, for tests that feed them in at the wire.

``tests/fixtures/service_payloads/<service>.json`` holds them; each file says where they come from.
Give them to the library the app uses (or to the app's own socket callback), never to a handler
as a hand-made object: the libraries rename, convert and drop fields.
"""

from __future__ import annotations

import copy
import functools
import json
from pathlib import Path
from typing import Any, Dict

FOLDER = Path(__file__).resolve().parent.parent / "fixtures" / "service_payloads"


@functools.lru_cache(maxsize=None)
def _read(service: str) -> Dict[str, Any]:
    return json.loads((FOLDER / f"{service}.json").read_text(encoding="utf-8"))


def payloads(service: str) -> Dict[str, Any]:
    """Everything in the service's file (a copy, so a test may change it)."""
    return copy.deepcopy(_read(service))
