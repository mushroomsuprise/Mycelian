# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""How the user arranged the cards on the Statistics page.

One list of :class:`~.statistics_card_types.Item` per section, saved in the app settings as
``statistics_layout``. Cards it doesn't mention (from a newer version) are added at the end, and
names it doesn't know (from a newer version, after going back) are kept but not shown.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from .statistics_card_types import RANGES, ROWS, WIDTHS, CardSpec, Item
from .statistics_cards import CARDS, by_key, usable


def default_item(spec: CardSpec) -> Item:
    return Item(spec.key, width=spec.width, view=spec.views[0] if spec.views else "", rows=spec.rows, off=spec.optional)


def _read_item(raw: Any, specs: Dict[str, CardSpec]) -> Optional[Item]:
    if not isinstance(raw, dict) or not isinstance(raw.get("card"), str):
        return None
    spec = specs.get(raw["card"])
    if spec is None:
        return None
    item = default_item(spec)
    options = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    platforms = raw.get("platforms") if isinstance(raw.get("platforms"), list) else []
    return replace(
        item,
        width=raw["width"] if raw.get("width") in WIDTHS else item.width,
        view=raw["view"] if raw.get("view") in spec.views else item.view,
        rows=raw["rows"] if spec.rows and raw.get("rows") in ROWS else item.rows,
        range=raw["range"] if spec.ranged and raw.get("range") in RANGES else "",
        platforms=tuple(p for p in platforms if p in spec.platforms),
        options=tuple((c.key, options[c.key]) for c in spec.choices if options.get(c.key) in dict(c.options)),
        off=bool(raw.get("off")),
    )


def _write_item(item: Item) -> Dict[str, Any]:
    out: Dict[str, Any] = {"card": item.card, "width": item.width}
    for key, value in (("view", item.view), ("rows", item.rows), ("range", item.range),
                       ("platforms", list(item.platforms)), ("options", dict(item.options)), ("off", item.off)):
        if value:
            out[key] = value
    return out


class Layout:
    """The user's arrangement of every section."""

    def __init__(self, raw: Any = None, save: Optional[Callable[[Dict[str, Any]], Any]] = None) -> None:
        self._raw: Dict[str, List[Any]] = {
            str(k): list(v) for k, v in (raw if isinstance(raw, dict) else {}).items() if isinstance(v, list)}
        self._save = save

    def items(self, section: str) -> List[Item]:
        """Every card of a section in order, including the ones that are switched off."""
        specs = by_key()
        found: Dict[str, Item] = {}
        for raw in self._raw.get(section) or []:
            item = _read_item(raw, specs)
            if item is not None:
                found.setdefault(item.card, item)
        for spec in CARDS:
            if spec.section == section and spec.key not in found:
                found[spec.key] = default_item(spec)
        return list(found.values())

    def shown(self, section: str, have: Iterable[str]) -> List[Item]:
        specs, have = by_key(), set(have)
        return [i for i in self.items(section) if not i.off and usable(specs[i.card], have)]

    def addable(self, section: str, have: Iterable[str]) -> List[CardSpec]:
        """Cards that aren't in this section now, its own first."""
        have = set(have)
        there = {i.card for i in self.items(section) if not i.off}
        found = [s for s in CARDS if s.key not in there and usable(s, have)]
        return sorted(found, key=lambda s: s.section != section)

    def is_changed(self, section: str) -> bool:
        return bool(self._raw.get(section))

    def _store(self, section: str, items: Sequence[Item]) -> None:
        # Entries this version doesn't know stay where they can be found again.
        known = by_key()
        unknown = [r for r in self._raw.get(section) or [] if not (isinstance(r, dict) and r.get("card") in known)]
        self._raw[section] = [_write_item(i) for i in items] + unknown
        self._saved()

    def _saved(self) -> None:
        if self._save is not None:
            self._save({k: list(v) for k, v in self._raw.items() if v})

    def change(self, section: str, card: str, **changes: Any) -> Optional[Item]:
        items = self.items(section)
        for i, item in enumerate(items):
            if item.card == card:
                items[i] = replace(item, **changes)
                self._store(section, items)
                return items[i]
        return None

    def set_option(self, section: str, card: str, key: str, value: str) -> Optional[Item]:
        item = next((i for i in self.items(section) if i.card == card), None)
        return self.change(section, card, options=tuple({**dict(item.options), key: value}.items())) if item else None

    def hide(self, section: str, card: str) -> None:
        self.change(section, card, off=True)

    def add(self, section: str, card: str) -> None:
        """Show a card at the end of a section, also one that belongs to another section."""
        spec = by_key().get(card)
        if spec is None:
            return
        items = self.items(section)
        old = next((i for i in items if i.card == card), None)
        self._store(section, [i for i in items if i.card != card] + [replace(old or default_item(spec), off=False)])

    def move(self, section: str, card: str, target: str, after: bool) -> bool:
        """Put a card right before or after another one."""
        items = self.items(section)
        moved = next((i for i in items if i.card == card), None)
        if moved is None or card == target or not any(i.card == target for i in items):
            return False
        items.remove(moved)
        at = next(n for n, i in enumerate(items) if i.card == target)
        items.insert(at + after, moved)
        self._store(section, items)
        return True

    def step(self, section: str, card: str, by: int, have: Iterable[str]) -> bool:
        """Move a card one place among the ones that are shown (-1 or 1)."""
        shown = [i.card for i in self.shown(section, have)]
        if card not in shown:
            return False
        at = shown.index(card) + by
        return 0 <= at < len(shown) and self.move(section, card, shown[at], by > 0)

    def reset(self, section: str) -> None:
        self._raw.pop(section, None)
        self._saved()
