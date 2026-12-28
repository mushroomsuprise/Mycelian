# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared checks for the stylesheet modules (``*_styles.py``). Not a test file itself."""

from __future__ import annotations

import re
from typing import List


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def assert_well_formed_css(css: str) -> None:
    """A typo in a stylesheet string silently drops rules in the browser; this finds it."""
    assert isinstance(css, str) and css.strip(), "empty stylesheet"
    body = strip_comments(css)
    assert "/*" not in body and "*/" not in body, "unclosed comment"
    assert "<style" not in css.lower() and "<script" not in css.lower() and "</" not in body, "HTML in a stylesheet"
    depth = 0
    for ch in body:
        depth += {"{": 1, "}": -1}.get(ch, 0)
        assert depth >= 0, "closing brace without an opening one"
    assert depth == 0, "unbalanced braces"
    assert body.count("(") == body.count(")"), "unbalanced parentheses"
    assert body.count('"') % 2 == 0 and body.count("'") % 2 == 0, "unclosed quote"
    for selector, block in re.findall(r"([^{}]*)\{([^{}]*)\}", body):
        assert selector.strip(), "rule without a selector"
        for decl in filter(None, (d.strip() for d in block.split(";"))):
            assert re.match(r"-{0,2}[a-zA-Z][\w-]*\s*:", decl), f"malformed declaration {decl!r}"


def css_selectors(css: str) -> List[str]:
    out: List[str] = []
    for head in re.findall(r"([^{}]+)\{", strip_comments(css)):
        head = head.strip()
        if head and not head.startswith("@"):
            out.extend(s.strip() for s in head.split(","))
    return out


def assert_colors_follow_the_theme(css: str, prefix: str) -> None:
    """Colors come from theme variables or the sheet's own ``--<prefix>`` ones; only black and white are fixed."""
    body = strip_comments(css)
    used = set(re.findall(r"var\((--[\w-]+)", body))
    assert used, "expected theme variables"
    local = set(re.findall(r"(--[\w-]+)\s*:", body))  # custom properties defined in this sheet
    for var in used - local:
        assert var.startswith(("--color-", "--q-", f"--{prefix}", "--font")), var
    hexes = {h.lower() for h in re.findall(r"#[0-9a-fA-F]{3,8}\b", body)}
    assert hexes <= {"#fff", "#ffffff", "#000", "#000000"}, hexes
