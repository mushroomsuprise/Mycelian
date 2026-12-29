# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Registry of available game hooks."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple, Type

from ..hub_safe_lock import HubSafeRLock
from ..stored_state import StoredState
from .base import GameHook, HookUiMetadata

logger = logging.getLogger(__name__)

_GAME_HOOKS_ROOT = "GameHooks"
_HOOK_TYPES: Dict[str, Type[Any]] = {}


def _register_hook(cls: Type[Any]) -> Type[Any]:
    _HOOK_TYPES[cls.hook_id] = cls
    return cls


def enabled_db_path(hook_id: str) -> str:
    return f"{_GAME_HOOKS_ROOT}/{hook_id}_enabled"


def _parse_enabled_value(raw: Any) -> bool:
    if isinstance(raw, dict) and "enabled" in raw:
        return bool(raw["enabled"])
    if isinstance(raw, bool):
        return raw
    return False


class _StoredSwitches(StoredState):
    """Which hooks are on. After a failed read they stay as they were, and turn on when it works after all."""

    stored_name = "Game Hooks"

    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self.enabled: Dict[str, bool] = {}

    @property
    def stored_paths(self) -> Tuple[str, ...]:  # type: ignore[override]
        return tuple(enabled_db_path(hook_id) for hook_id in _HOOK_TYPES)

    def _apply_stored(self, *documents: Any) -> None:
        self.enabled = {hook_id: _parse_enabled_value(raw) for hook_id, raw in zip(_HOOK_TYPES, documents)}

    def is_enabled(self, hook_id: str) -> bool:
        self._read_stored()
        return bool(self.enabled.get(hook_id, False))

    def set_enabled(self, hook_id: str, enabled: bool) -> None:
        with self._lock:
            self.enabled[hook_id] = bool(enabled)
            self._loaded = True

    def read_again(self) -> None:
        with self._lock:
            self._loaded = False
        self._read_stored()


_switches = _StoredSwitches()


def refresh_hook_enabled_cache() -> None:
    """Load all hook enabled flags from the database (once per refresh)."""
    _ensure_registered()
    _switches.read_again()


def set_hook_enabled_cached(hook_id: str, enabled: bool) -> None:
    """Update in-memory enabled flag after a settings save (no RTDB read)."""
    _switches.set_enabled(hook_id, enabled)


def is_hook_enabled(hook_id: str) -> bool:
    _ensure_registered()
    return _switches.is_enabled(hook_id)


def list_hooks_for_ui() -> List[HookUiMetadata]:
    _ensure_registered()
    return [cls.ui for cls in _HOOK_TYPES.values()]


def registered_hook_ids() -> List[str]:
    _ensure_registered()
    return list(_HOOK_TYPES.keys())


def create_hook(hook_id: str) -> Optional[GameHook]:
    _ensure_registered()
    cls = _HOOK_TYPES.get(str(hook_id or "").strip().lower())
    if cls is None:
        return None
    return cls()


def get_hook_class(hook_id: str) -> Optional[Type[Any]]:
    _ensure_registered()
    return _HOOK_TYPES.get(str(hook_id or "").strip().lower())


def _ensure_registered() -> None:
    if _HOOK_TYPES:
        return
    from .factorio_hook import FactorioGameHook
    from .ff7_hook import Ff7GameHook

    _register_hook(Ff7GameHook)
    _register_hook(FactorioGameHook)
