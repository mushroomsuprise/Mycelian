# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Turn stored or received values into the type a feature needs, with a fallback.

Database documents, overlay messages and settings files can hold text, None or an old type
where a number is expected. Each helper names its exact rule, because the differences matter:
``int_or("3.9", 0)`` is 0 (not a whole number), ``truncated_int_or("3.9", 0)`` is 3.

Infinity counts as "not a number" where a whole number is wanted.
"""

from __future__ import annotations

import re
from dataclasses import fields
from typing import Any, Mapping, Type, TypeVar

T = TypeVar("T")

_TRUE_WORDS = frozenset({"1", "true", "yes", "on"})
_FALSE_WORDS = frozenset({"0", "false", "no", "off", ""})


def int_or(value: Any, default: int = 0) -> int:
    """``int(value)``; text with a decimal point gives the default."""
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def truncated_int_or(value: Any, default: int = 0) -> int:
    """A whole number, cutting off decimals ("3.9" is 3)."""
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def float_or(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return default


def count_or_zero(value: Any) -> int:
    """A count: never below 0, and 0 when it isn't a whole number."""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def bool_or(value: Any, default: bool) -> bool:
    """A stored switch, without treating the text "false" as on."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _TRUE_WORDS:
            return True
        if lowered in _FALSE_WORDS:
            return False
    return default


def dataclass_from(cls: Type[T], raw: Any) -> T:
    """*cls* filled from a stored dict: unknown keys are ignored, missing ones keep their default."""
    if not isinstance(raw, dict):
        return cls()
    known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    try:
        return cls(**{k: v for k, v in raw.items() if k in known})
    except TypeError:
        return cls()


def fill_placeholders(template: Any, values: Mapping[str, Any]) -> str:
    """*template* with each ``{key}`` replaced by its value. Unknown placeholders stay as they are."""
    out = str(template or "")
    if not values:
        return out
    # One pass, so a viewer's text that happens to hold a placeholder isn't filled in again.
    pattern = "|".join(re.escape("{" + key + "}") for key in values)
    return re.sub(pattern, lambda m: str(values[m.group(0)[1:-1]]), out)
