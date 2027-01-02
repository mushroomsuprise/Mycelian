"""Formatting tags in Spore Studio text blocks.

A text may hold a few simple tags (``<b>``, ``<br>``, ``<span style="color: red">``...). Everything
else in it shows as typed, so a stray ``<`` can't break the page and a shared overlay can't bring
its own HTML or scripts in through a text.

Overlay pages use :func:`format_text` as the Jinja filter ``spore_text``. The editor's canvas and
text set by a rule use the same function in ``spore_feed_core.js`` (``formatText``): keep the two
alike.
"""

from __future__ import annotations

import re
from typing import Any, List, Optional

from markupsafe import Markup

TEXT_TAGS = frozenset({"b", "i", "u", "s", "strong", "em", "small", "big", "sub", "sup", "span"})
TEXT_STYLES = frozenset({
    "color", "background-color", "background", "opacity", "font-size", "font-weight", "font-style",
    "font-family", "font-variant", "letter-spacing", "word-spacing", "line-height", "text-decoration",
    "text-transform", "text-shadow", "vertical-align", "white-space", "padding", "border-radius",
})

_TAG_RE = re.compile(
    r"""<(/?)([a-z]+)((?:\s+style\s*=\s*(?:"[^"<>]*"|'[^'<>]*'))?)\s*(/?)>""", re.IGNORECASE | re.ASCII)
_STYLE_START_RE = re.compile(r"^\s+style\s*=\s*", re.IGNORECASE | re.ASCII)
_STYLE_VALUE_RE = re.compile(r"""[\w\s#%.,()+\-'"!]+""", re.ASCII)
_STYLE_FETCH_RE = re.compile(r"(?:url|image|image-set|expression|element|attr)\s*\(", re.IGNORECASE | re.ASCII)


def _escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _text_style(attribute: str) -> Optional[str]:
    """A span's style when it only sets how text looks, "" without one, None when it may not be used."""
    if not attribute:
        return ""
    out: List[str] = []
    for part in _STYLE_START_RE.sub("", attribute)[1:-1].split(";"):
        if not part.strip():
            continue
        name, _, value = part.partition(":")
        name, value = name.strip().lower(), value.strip()
        if name not in TEXT_STYLES or not _STYLE_VALUE_RE.fullmatch(value) or _STYLE_FETCH_RE.search(value):
            return None
        out.append(f"{name}: {value}")
    return "; ".join(out)


def format_text(value: Any) -> Markup:
    """``value`` as HTML: the allowed tags work, everything else shows as typed."""
    src = "" if value is None else str(value)
    out: List[str] = []
    open_tags: List[str] = []
    last = 0
    for match in _TAG_RE.finditer(src):
        slash, name, attribute, self_closed = match.groups()
        tag = name.lower()
        out.append(_escape(src[last:match.start()]))
        last = match.end()
        typed = _escape(match.group(0))
        if tag == "br" and not slash and not attribute:
            out.append("<br>")
        elif tag not in TEXT_TAGS or self_closed or (attribute and (slash or tag != "span")):
            out.append(typed)
        elif not slash:
            style = _text_style(attribute)
            if style is None:
                out.append(typed)
                continue
            open_tags.append(tag)
            out.append(f'<{tag} style="{_escape(style)}">' if style else f"<{tag}>")
        elif tag not in open_tags:
            out.append(typed)
        else:
            while True:  # tags opened inside this one end with it
                inner = open_tags.pop()
                out.append(f"</{inner}>")
                if inner == tag:
                    break
    out.append(_escape(src[last:]))
    out.extend(f"</{tag}>" for tag in reversed(open_tags))
    return Markup("".join(out))
