# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Keeps a settings page from saving the defaults it showed because the real settings couldn't be read.

For pages of a feature built on ``modules.stored_state.StoredState``.
"""

from __future__ import annotations

from typing import Callable

from ..notification_engine import notify


def tell_not_saved() -> None:
    notify("Your saved settings couldn't be read, so nothing was changed. Mycelian keeps trying.", type="error",
           source="database", title="Settings not saved", hint="Try again in a minute.",
           dedupe_key="stored_state:unread")


class UnreadGuard:
    _shown_unread = False

    def _note_shown(self, unread: bool) -> None:
        """Call whenever the fields are filled; *unread*: with defaults, because the read failed."""
        self._shown_unread = bool(unread)

    def _save_blocked(self, unread: bool, reload: Callable[[], None]) -> bool:
        """Call before saving. True when nothing may be saved; the user has been told why.

        *reload* fills the page again, for when the real settings arrived since it was shown.
        """
        if unread:
            tell_not_saved()
            return True
        if self._shown_unread:
            reload()
            notify("They couldn't be read before. Check them and make your change again.", type="warning",
                   source="database", title="Your saved settings are back", dedupe_key="stored_state:back")
            return True
        return False
