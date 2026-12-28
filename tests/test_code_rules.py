# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Mistakes that once caused real trouble can't come back unnoticed.

``KNOWN_PLAIN_LOCKS`` holds the exceptions, each with its reason.
"""

from __future__ import annotations

import ast
import collections
import functools
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULES = ROOT / "modules"

# A plain lock can freeze the overlay server (see modules/hub_safe_lock.py).
# web_engine.py: the queue of waiting overlay messages needs one; the comment there says why.
KNOWN_PLAIN_LOCKS = {"hub_safe_lock.py": 2, "web_engine.py": 1}


@functools.lru_cache(maxsize=1)
def _trees():
    return {path.relative_to(MODULES).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
            for path in sorted(MODULES.rglob("*.py")) if " " not in path.name}  # "name 2.py" is a file-sync copy


def _count(matches) -> dict:
    found = {name: sum(1 for node in ast.walk(tree) if matches(node)) for name, tree in _trees().items()}
    return {name: number for name, number in found.items() if number}


def _is_plain_lock(node) -> bool:
    return isinstance(node, ast.Call) and ast.unparse(node.func) in ("threading.Lock", "threading.RLock")


def _is_text_open_without_encoding(node) -> bool:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open"):
        return False
    options = {k.arg: k.value for k in node.keywords}
    mode = options.get("mode", node.args[1] if len(node.args) > 1 else None)
    binary = isinstance(mode, ast.Constant) and "b" in str(mode.value)
    return not binary and "encoding" not in options


def test_app_code_uses_hub_safe_locks():
    assert _count(_is_plain_lock) == KNOWN_PLAIN_LOCKS


def test_no_bare_excepts():
    """``except:`` also catches the signals that stop the app."""
    assert _count(lambda n: isinstance(n, ast.ExceptHandler) and n.type is None) == {}


def test_text_files_are_opened_with_an_encoding():
    """Without one, Windows reads and writes text in its own code page."""
    assert _count(_is_text_open_without_encoding) == {}


def _forgets_infinity(node) -> bool:
    """``int(float(x))`` in a ``try`` that handles "not a number" but not infinity."""
    if not isinstance(node, ast.Try) or not node.handlers:
        return False
    if not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "int" and "float(" in ast.unparse(n)
               for part in node.body for n in ast.walk(part)):
        return False
    caught = {name for h in node.handlers
              for name in (["*"] if h.type is None else [ast.unparse(e) for e in getattr(h.type, "elts", [h.type])])}
    return "ValueError" in caught and not caught & {"*", "Exception", "BaseException", "ArithmeticError", "OverflowError"}


def test_infinity_is_handled_like_any_other_wrong_number():
    """``float("inf")`` works, but ``int()`` of it raises OverflowError: "!volume inf" must not crash."""
    assert _count(_forgets_infinity) == {}


def test_overlay_server_registers_every_group_of_routes_and_events_once():
    """A ``_register_..._routes`` or ``_events`` method nobody calls would silently drop its pages and messages."""
    tree = _trees()["web_engine.py"]
    engine = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "WebEngine")
    groups = {n.name for n in engine.body if isinstance(n, ast.FunctionDef)
              and n.name.startswith("_register_") and n.name.endswith(("_routes", "_events", "_hooks"))}
    calls = collections.Counter(n.func.attr for n in ast.walk(engine)
                                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in groups)
    assert len(groups) >= 20
    assert calls == {name: 1 for name in groups}


def test_each_overlay_message_has_one_handler():
    """A second handler for the same message replaces the first without an error."""
    events = collections.Counter(
        d.args[0].value for n in ast.walk(_trees()["web_engine.py"]) if isinstance(n, ast.FunctionDef)
        for d in n.decorator_list
        if isinstance(d, ast.Call) and ast.unparse(d.func).endswith("socketio.on") and isinstance(d.args[0], ast.Constant))
    assert len(events) >= 90
    assert [name for name, number in events.items() if number > 1] == []
