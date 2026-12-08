# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Help page loading and rendering helpers.

Each help topic's body lives in ``content/<topic_id>.html`` as an HTML fragment.
Fragments may use these tokens, expanded at render time:

* ``{{icon:name}}``  - a Material icon, e.g. ``{{icon:settings}}``
* ``{{brand:key}}``  - a service brand mark from ``service_brand_icons``
  (twitch, youtube, spotify, psn, obs, discord, streamlabs, streamelements)
* ``{{shot:name}}`` or ``{{shot:name|Caption}}`` - a screenshot from
  ``assets/shots/<name>.dark.webp|png`` and ``<name>.light.webp|png``; only the
  variant matching the help theme shows (see ``expand_shot``)

Styling lives in ``assets/css/*.css`` (concatenated in filename order) and
interactive behaviour in ``assets/help.js``. Both use only the theme manager's
``--color-*`` variables so pages follow the active theme.
"""

from __future__ import annotations

import html as html_lib
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

_PACKAGE_DIR = Path(__file__).resolve().parent

TOKEN_RE = re.compile(r"\{\{\s*(icon|brand):([a-z0-9_]+)\s*\}\}")
# {{shot:name}} / {{shot:name|Caption text}}. Captions are plain text (entities are
# fine, braces and other tokens are not).
SHOT_RE = re.compile(r"\{\{\s*shot:([a-z0-9][a-z0-9_-]*)\s*(?:\|([^{}]*))?\}\}")
SHOT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# Files in assets/shots: <name>.<theme>.<ext>
SHOT_FILE_RE = re.compile(r"^([a-z0-9][a-z0-9_-]*)\.(dark|light)\.(webp|png)$")
SHOT_THEMES = ("dark", "light")
SHOT_EXTS = ("webp", "png")  # preferred first
# URL the app serves assets/shots under (help_window.register_help_page adds the route).
SHOTS_URL = "/_mycelian_help/shots"
HEADING_RE = re.compile(r"<h([23])(\s[^>]*)?>(.*?)</h\1>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")


def _package_path(*parts: str) -> Path:
    """Resolve a path inside this package, falling back to the PyInstaller bundle root."""
    path = _PACKAGE_DIR.joinpath(*parts)
    if path.exists():
        return path
    from ..path_utils import get_resource_path

    return Path(get_resource_path(str(Path("modules", "help_system", *parts))))


def content_dir() -> Path:
    return _package_path("content")


def shots_dir() -> Path:
    return _package_path("assets", "shots")


_shots_base_url = SHOTS_URL


def set_shots_base_url(url: str) -> None:
    """Change where ``{{shot:}}`` images are loaded from (the preview uses a file:// URL)."""
    global _shots_base_url
    url = (url or SHOTS_URL).rstrip("/")
    if url != _shots_base_url:
        _shots_base_url = url
        render_topic_html.cache_clear()


@lru_cache(maxsize=None)
def load_raw_html(topic_id: str) -> str:
    """Return the unexpanded HTML fragment for a topic ('' if missing)."""
    path = content_dir() / f"{topic_id}.html"
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        logger.warning("Help content file missing: %s", path)
        return ""
    except Exception as e:
        logger.error("Error reading help content %s: %s", path, e)
        return ""


def _brand_svg(key: str) -> str:
    from ..uiwindows.service_brand_icons import SERVICE_BRAND_SVG

    svg = SERVICE_BRAND_SVG.get(key)
    if not svg:
        return ""
    return f'<span class="hx-brand">{svg}</span>'


def image_size(path: Path) -> Optional[Tuple[int, int]]:
    """(width, height) of a PNG or WebP file from its header, or None if unreadable."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(32)
    except OSError:
        return None
    if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP" and len(head) >= 30:
        chunk = head[12:16]
        if chunk == b"VP8X":
            return int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
        if chunk == b"VP8 " and head[23:26] == b"\x9d\x01\x2a":
            return (int.from_bytes(head[26:28], "little") & 0x3FFF,
                    int.from_bytes(head[28:30], "little") & 0x3FFF)
        if chunk == b"VP8L" and head[20] == 0x2F:
            bits = int.from_bytes(head[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return None


@lru_cache(maxsize=None)
def shot_variants(name: str) -> Tuple[Tuple[str, str, Optional[Tuple[int, int]]], ...]:
    """``(theme, filename, size)`` for each theme that has an image (webp preferred over png)."""
    folder = shots_dir()
    found = []
    for theme in SHOT_THEMES:
        for ext in SHOT_EXTS:
            path = folder / f"{name}.{theme}.{ext}"
            if path.is_file():
                found.append((theme, path.name, image_size(path)))
                break
    return tuple(found)


def humanize_shot_name(name: str) -> str:
    text = re.sub(r"[_-]+", " ", name).strip()
    return text[:1].upper() + text[1:] if text else "Screenshot"


def expand_shot(name: str, caption: str = "") -> str:
    """Markup for ``{{shot:name|caption}}``.

    Both theme variants are emitted; CSS (``assets/css/30_shots.css``) shows the one
    that matches ``body--dark`` / ``body--light`` (dark when neither is set). With one
    variant it shows for both themes. Missing images render a visible placeholder.
    """
    caption = (caption or "").strip()
    alt_text = html_lib.unescape(TAG_RE.sub("", caption)) or humanize_shot_name(name)
    alt = html_lib.escape(re.sub(r"\s+", " ", alt_text).strip(), quote=True)
    figcaption = f"<figcaption>{caption}</figcaption>" if caption else ""
    variants = shot_variants(name) if SHOT_NAME_RE.match(name) else ()
    if not variants:
        logger.warning("Help screenshot missing: %s (expected in %s)", name, shots_dir())
        return (
            f'<figure class="hx-shot hx-shot-missing" data-shot="{html_lib.escape(name)}">'
            f'<div class="hx-shot-placeholder"><span class="hx-mi" aria-hidden="true">image_not_supported</span>'
            f"Screenshot missing: {html_lib.escape(name)}</div>{figcaption}</figure>"
        )
    single = len(variants) == 1
    imgs = []
    for theme, filename, size in variants:
        cls = "hx-shot-img" if single else f"hx-shot-img hx-shot-{theme}"
        dims = f' width="{size[0]}" height="{size[1]}"' if size else ""
        src = html_lib.escape(f"{_shots_base_url}/{filename}", quote=True)
        imgs.append(f'<img class="{cls}" src="{src}" alt="{alt}"{dims} loading="lazy" decoding="async">')
    return (
        f'<figure class="hx-shot" data-shot="{html_lib.escape(name)}">'
        f'<button type="button" class="hx-shot-zoom" title="Click to enlarge">{"".join(imgs)}</button>'
        f"{figcaption}</figure>"
    )


def expand_tokens(fragment: str) -> str:
    fragment = SHOT_RE.sub(lambda m: expand_shot(m.group(1), m.group(2) or ""), fragment)

    def repl(m: re.Match) -> str:
        kind, name = m.group(1), m.group(2)
        if kind == "icon":
            return f'<span class="hx-mi" aria-hidden="true">{name}</span>'
        return _brand_svg(name)

    return TOKEN_RE.sub(repl, fragment)


def slugify(text: str) -> str:
    text = html_lib.unescape(TAG_RE.sub("", text)).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "section"


def html_to_text(fragment: str) -> str:
    """Plain text for search indexing and reading-time estimates."""
    fragment = SHOT_RE.sub(lambda m: f" {m.group(2) or ''} ", fragment)
    fragment = TOKEN_RE.sub(" ", fragment)
    fragment = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.S | re.I)
    text = html_lib.unescape(TAG_RE.sub(" ", fragment))
    return re.sub(r"\s+", " ", text).strip()


def _heading_text(inner: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(TAG_RE.sub("", TOKEN_RE.sub("", inner)))).strip()


@lru_cache(maxsize=None)
def render_topic_html(topic_id: str) -> Tuple[str, Tuple[Tuple[str, str, str], ...]]:
    """Return (expanded HTML, TOC) for a topic.

    TOC entries are ``(level, text, anchor_id)`` for every h2/h3. Headings get a
    stable ``id`` (prefixed ``hx-``) unless the author already set one.
    """
    raw = load_raw_html(topic_id)
    toc: List[Tuple[str, str, str]] = []
    seen: dict = {}

    def add_id(m: re.Match) -> str:
        level, attrs, inner = m.group(1), m.group(2) or "", m.group(3)
        text = _heading_text(inner)
        existing = re.search(r'\bid="([^"]+)"', attrs)
        if existing:
            anchor = existing.group(1)
        else:
            base = "hx-" + slugify(text)
            count = seen.get(base, 0)
            seen[base] = count + 1
            anchor = base if count == 0 else f"{base}-{count + 1}"
            attrs = f'{attrs} id="{anchor}"'
        # Headings inside guide steps or tab panels are still listed so readers can jump to them.
        toc.append((f"h{level}", text, anchor))
        return f"<h{level}{attrs}>{inner}</h{level}>"

    html = HEADING_RE.sub(add_id, raw)
    return expand_tokens(html), tuple(toc)


@lru_cache(maxsize=None)
def topic_plain_text(topic_id: str) -> str:
    return html_to_text(load_raw_html(topic_id))


def _read_asset(*parts: str) -> str:
    try:
        return _package_path("assets", *parts).read_text(encoding="utf-8")
    except Exception as e:
        logger.error("Error reading help asset %s: %s", "/".join(parts), e)
        return ""


# The app's light-mode stylesheet forces ``color: var(--color-text-primary) !important``
# on every p/span/div/label (ui_styles.BASE_CSS). Help selectors (``.help-doc .x``) are
# more specific, so promoting their color declarations to !important lets them win;
# unclassed children then inherit from their styled parent instead of the blanket rule.
_COLOR_DECL_RE = re.compile(r"(?<![-\w])(color\s*:\s*)([^;{}!]+?)(\s*)(?=[;}])")
_LIGHT_MODE_INHERIT = """
body:not(.body--dark) .help-doc :is(p, span, div, label):not([class]) { color: inherit !important; }
"""


def promote_color_importance(css: str) -> str:
    """Mark every ``color:`` declaration ``!important`` (see the note above)."""
    return _COLOR_DECL_RE.sub(lambda m: f"{m.group(1)}{m.group(2)} !important{m.group(3)}", css)


_promote_colors = promote_color_importance


_shared_stylesheets: set = set()
# Stylesheets already sent to each open page (client id -> style ids). Tab builds call
# inject_page_stylesheet every time; resending tens of KB of CSS each time was waste.
_client_stylesheets: dict = {}


def inject_page_stylesheet(style_id: str, css: str) -> None:
    """Make ``<style id=style_id>`` present on every page, including the one already open.

    ``ui.add_head_html(shared=True)`` only reaches pages loaded after the call, so a
    tab built inside an open window (the Settings subtabs are) would render unstyled
    until a reload. Call this from the tab's build; it is cheap to repeat.
    """
    import json

    from nicegui import context, ui

    if style_id not in _shared_stylesheets:
        ui.add_head_html(f"<style id='{style_id}'>{css}</style>", shared=True)
        _shared_stylesheets.add(style_id)
    try:
        client = context.client
    except Exception:
        return
    if client.has_socket_connection:
        sent = _client_stylesheets.get(client.id)
        if sent is None:
            sent = _client_stylesheets[client.id] = set()
            client.on_delete(lambda cid=client.id: _client_stylesheets.pop(cid, None))
        if style_id in sent:
            return
        sent.add(style_id)
        client.run_javascript(
            f"if (!document.getElementById({json.dumps(style_id)})) {{"
            "const s = document.createElement('style');"
            f"s.id = {json.dumps(style_id)}; s.textContent = {json.dumps(css)};"
            "document.head.appendChild(s); }"
        )


def scope_selectors(css: str, scope: str) -> str:
    """Prefix every selector with ``scope`` (e.g. ``.abt``) unless it already starts with it.

    Raises single-class rules above the app's ``body:not(.body--dark) div`` light-mode
    rule. ``body…`` selectors keep their position: ``body:not(.x) .a`` becomes
    ``body:not(.x) .abt .a``. @media blocks are scoped too; @keyframes are left alone.
    """
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out: List[str] = []
    i, n = 0, len(css)
    while i < n:
        brace = css.find("{", i)
        if brace == -1:
            out.append(css[i:])
            break
        head = css[i:brace]
        stripped = head.strip()
        if stripped.startswith("@"):
            depth, j = 1, brace + 1
            while j < n and depth:
                depth += {"{": 1, "}": -1}.get(css[j], 0)
                j += 1
            inner = css[brace + 1:j - 1]
            if stripped.startswith("@media") or stripped.startswith("@supports"):
                inner = scope_selectors(inner, scope)
            out.append(f"{head}{{{inner}}}")
            i = j
            continue
        end = css.find("}", brace)
        selectors = []
        for sel in stripped.split(","):
            sel = sel.strip()
            if not sel:
                continue
            if sel.startswith(scope) and (len(sel) == len(scope) or not (sel[len(scope)].isalnum() or sel[len(scope)] in "-_")):
                selectors.append(sel)
            elif sel.startswith("body"):
                first, _, rest = sel.partition(" ")
                if rest.startswith(scope + " ") or rest == scope:
                    selectors.append(sel)
                else:
                    selectors.append(f"{first} {scope} {rest}".strip() if rest else f"{first} {scope}")
            else:
                selectors.append(f"{scope} {sel}")
        lead = head[: len(head) - len(head.lstrip())]
        out.append(f"{lead}{', '.join(selectors)} {css[brace:end + 1]}")
        i = end + 1
    return "".join(out)


@lru_cache(maxsize=1)
def help_page_css() -> str:
    css_dir = _package_path("assets", "css")
    try:
        files = sorted(css_dir.glob("*.css"))
    except Exception:
        files = []
    css = "\n".join(f.read_text(encoding="utf-8") for f in files)
    return _promote_colors(css) + _LIGHT_MODE_INHERIT


@lru_cache(maxsize=1)
def help_page_js() -> str:
    return _read_asset("help.js")


def clear_caches() -> None:
    """Drop cached pages and assets (used by the preview tool and tests)."""
    load_raw_html.cache_clear()
    render_topic_html.cache_clear()
    topic_plain_text.cache_clear()
    shot_variants.cache_clear()
    help_page_css.cache_clear()
    help_page_js.cache_clear()
