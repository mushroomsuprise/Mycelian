#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Drop bundle data files that nothing reads at runtime (loaded by the build spec).

Windows and Linux builds are onefile, so every data file is extracted to a temp
folder on every launch. Each rule below names files that were checked to be
unread by Mycelian and by the library code that owns them:

- ``nicegui/**/*.js.map``: source maps. NiceGUI serves them only when a browser
  asks for one (``/libraries/*.map`` and the ``/esm/`` route), which happens only
  with DevTools open; a missing map is a 404 the page never sees.
- ``pycountry/locales/**``: gettext catalogs. pycountry only builds the
  ``LOCALES_DIR`` path string; psnawp (its only user) calls
  ``countries.get(alpha_2=...)``, which reads ``pycountry/databases/*.json``.
- ``nicegui/**/__pycache__/*.pyc``: every NiceGUI module is in the PYZ, which the
  frozen importer uses; these caches are never consulted.
- ``nicegui/elements/<pkg>/{package.json,package-lock.json,rollup.config.mjs}``
  and ``nicegui/elements/<pkg>/src/**``: npm build inputs for the ``dist/``
  bundles. NiceGUI registers and serves ``dist/`` only.
- ``nicegui/elements/{plotly,mermaid,json_editor,aggrid,scene,leaflet,xterm,
  joystick,anywidget}/`` (everything but ``.py``): elements Mycelian never creates
  (it uses ``ui.echart``, ``ui.codemirror`` and ``ui.markdown``). NiceGUI
  registers an element's files with a glob when its class is defined, so missing
  files only leave that element unregistered; it is never imported in a page.
- ``nicegui/static/{quasar.umd.js,vue.esm-browser.js,quasar.important.css,
  quasar.unimportant.css}``: development builds. ``ui.run`` keeps the default
  ``prod_js=True``, so pages load the ``.prod`` files.
- ``nicegui/static/sass.{dart,default}.js``: the Sass compiler behind
  ``ui.add_scss``/``ui.add_sass``, which Mycelian does not call.
- ``nicegui/static/lang/*`` except ``en-US``: Quasar language packs. A page loads
  only the pack for ``ui.run(language=...)``, which Mycelian leaves at ``en-US``.

Linux also carries Qt, for the native window (pywebview's ``QWebEngineView`` widget):

- ``PyQt6/Qt6/qml/**`` and the Qt libraries only those files use (3D, multimedia,
  Quick Controls...): PyInstaller adds them because Qt's web engine links to QtQml, but
  only an app with ``.qml`` screens loads them. The libraries are found by following
  what every remaining binary links to (``trim_linux_libraries``), not by name.
- ``qtwebengine_devtools_resources.pak``: the web inspector, which pywebview opens only
  with ``debug=True``.
- ``qtwebengine_locales/*`` except ``en-US``: Chromium's own texts (pop-up menus, form
  hints). It falls back to en-US, the language of the rest of the app.
- ``libstdc++.so.6`` and ``libgcc_s.so.1``: the system's graphics driver loads into the
  same process and needs a copy at least as new as the one it was built with, which a
  bundled copy stops being after some system updates (blank window). Every Linux desktop
  has both; the package depends on them.

Everything else is kept, including NiceGUI's ``.py`` copies (they give logged
tracebacks their source lines). This directory must not contain ``__init__.py``
(see payload.py).
"""

from __future__ import annotations

import re
from typing import Iterable, Optional, Sequence

# Extension modules left out of the bundle (passed to Analysis(excludes=...)).
# PIL/_avif is the AVIF codec (~8 MB on Windows, plus libavif elsewhere). Mycelian
# opens only PNG files with Pillow (tray icon, About logo, Factorio icons) and
# writes PNG; without the codec Pillow still imports AvifImagePlugin and only
# AVIF images become unsupported.
UNUSED_EXTENSION_MODULES = ("PIL._avif",)

_RULES = (
    ("source-map", re.compile(r"^nicegui/.+\.js\.map$")),
    ("pycountry-locales", re.compile(r"^pycountry/locales/.+\.mo$")),
    ("nicegui-pycache", re.compile(r"^nicegui/(?:.+/)?__pycache__/[^/]+\.pyc$")),
    (
        "nicegui-npm-build-input",
        re.compile(
            r"^nicegui/elements/[^/]+/"
            r"(?:package\.json|package-lock\.json|rollup\.config\.mjs|src/.+)$"
        ),
    ),
    (
        "nicegui-unused-element",
        re.compile(
            r"^nicegui/elements/"
            r"(?:plotly|mermaid|json_editor|aggrid|scene|leaflet|xterm|joystick|anywidget)/"
            r"(?!.*\.py$).+$"
        ),
    ),
    (
        "nicegui-dev-build",
        re.compile(
            r"^nicegui/static/"
            r"(?:quasar\.umd\.js|vue\.esm-browser\.js|quasar\.important\.css|quasar\.unimportant\.css)$"
        ),
    ),
    ("nicegui-sass", re.compile(r"^nicegui/static/sass\.(?:dart|default)\.js$")),
    ("quasar-lang", re.compile(r"^nicegui/static/lang/(?!en-US\.umd\.prod\.js$).+$")),
    ("qt-qml", re.compile(r"^PyQt6/Qt6/qml/.+$")),
    ("qt-devtools", re.compile(r"^PyQt6/Qt6/resources/qtwebengine_devtools_resources\.pak$")),
    (
        "qt-web-locales",
        re.compile(r"^PyQt6/Qt6/translations/qtwebengine_locales/(?!en-US\.pak$).+\.pak$"),
    ),
)

_QT_LIBRARY = re.compile(r"^PyQt6/Qt6/lib/[^/]+$")
# Linux: libraries from the build computer's system folders stay out of the app. Graphics
# drivers and the desktop load the system's own copies into the same process, and an older
# copy from the build computer in between breaks them on a newer system. The installers
# declare what is needed instead (DEPENDS in linux_packages.py).
_SYSTEM_FOLDER = re.compile(r"^(/usr)?/lib(64)?(/[a-z0-9_]+-linux-gnu)?(/nss|/pulseaudio)?/[^/]+$")
# Except these: small, compatible with any version of the rest, and often not installed.
_BUNDLED_SYSTEM_LIBRARY = re.compile(
    r"^(libpython3[^/]*|libxcb-(cursor|icccm|image|keysyms|render-util|util))\.so"
)
# The native window can't open without these.
REQUIRED_QT = (
    "PyQt6/Qt6/lib/libQt6WebEngineCore.so.6",
    "PyQt6/Qt6/libexec/QtWebEngineProcess",
    "PyQt6/Qt6/plugins/platforms/libqxcb.so",
    "PyQt6/Qt6/resources/qtwebengine_resources.pak",
    "PyQt6/Qt6/resources/icudtl.dat",
    "PyQt6/Qt6/translations/qtwebengine_locales/en-US.pak",
)

# Files the running app reads; the build fails if a rule ever matches one of these
# or if they go missing from the filtered bundle.
REQUIRED_DATA = (
    "nicegui/static/vue.esm-browser.prod.js",
    "nicegui/static/quasar.umd.prod.js",
    "nicegui/static/socket.io.min.js",
    "nicegui/static/nicegui.js",
    "nicegui/static/dompurify.mjs",
    "nicegui/templates/index.html",
    "nicegui/static/quasar.important.prod.css",
    "nicegui/static/quasar.unimportant.prod.css",
    "nicegui/static/lang/en-US.umd.prod.js",
    "pycountry/databases/iso3166-1.json",
)
REQUIRED_DATA_PREFIXES = (
    "nicegui/elements/echart/dist/",
    "nicegui/elements/codemirror/dist/",
    "nicegui/elements/markdown.js",
)


def normalize_dest(dest: str) -> str:
    return str(dest).replace("\\", "/")


def unused_data_rule(dest: str) -> Optional[str]:
    """Name of the rule that drops this bundle destination, or None to keep it."""
    d = normalize_dest(dest)
    for name, pattern in _RULES:
        if pattern.match(d):
            return name
    return None


def filter_unused_data(datas: Iterable[Sequence]) -> tuple[list, dict]:
    """Split PyInstaller datas TOC entries; returns (kept, {rule: [count, bytes]})."""
    import os

    kept = []
    removed: dict = {}
    for entry in datas:
        rule = unused_data_rule(entry[0])
        if rule is None:
            kept.append(entry)
            continue
        stats = removed.setdefault(rule, [0, 0])
        stats[0] += 1
        try:
            stats[1] += os.path.getsize(entry[1])
        except (OSError, IndexError, TypeError):
            pass
    verify_filtered(kept)
    return kept, removed


def _base_name(path) -> str:
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]


def trim_linux_libraries(binaries: Iterable[Sequence], imports_of) -> tuple[list, list]:
    """Drop Qt libraries nothing links to once QML is gone, and the system's libraries.

    ``binaries`` are PyInstaller TOC entries ``(dest, source, type)``, where a ``SYMLINK``
    entry's source is the destination it points to. ``imports_of(path)`` gives the names of
    the libraries a file links to. Returns ``(kept, dropped destinations)``.
    """
    binaries = list(binaries)
    entries = [e for e in binaries if unused_data_rule(e[0]) is None]
    # A system Python links to more libraries (OpenSSL, SQLite) than the packages declare.
    # uv's own Python, which the release builds use, has them built in.
    python_uses, window_uses = set(), set()
    for dest, source, kind in entries:
        if kind != "SYMLINK" and "/lib-dynload/" in str(source):
            python_uses |= set(imports_of(source))
        elif kind != "SYMLINK" and normalize_dest(dest).startswith("PyQt6/"):
            window_uses |= set(imports_of(source))
    entries = [
        e for e in entries
        if e[2] == "SYMLINK"
        or not _SYSTEM_FOLDER.match(str(e[1]))
        or _BUNDLED_SYSTEM_LIBRARY.match(_base_name(e[1]))
        or _base_name(e[1]) in python_uses - window_uses
    ]
    libraries = {
        normalize_dest(e[0]).rsplit("/", 1)[-1]: e
        for e in entries
        if e[2] != "SYMLINK" and _QT_LIBRARY.match(normalize_dest(e[0]))
    }
    todo = [e for e in entries if e[2] != "SYMLINK" and not _QT_LIBRARY.match(normalize_dest(e[0]))]
    used = set()
    while todo:
        for name in imports_of(todo.pop()[1]):
            if name in libraries and name not in used:
                used.add(name)
                todo.append(libraries[name])
    unused = {normalize_dest(e[0]) for name, e in libraries.items() if name not in used}
    present = {normalize_dest(e[0]) for e in entries} - unused
    kept = [
        e for e in entries
        if normalize_dest(e[0]) in present and (e[2] != "SYMLINK" or normalize_dest(e[1]) in present)
    ]
    kept_dests = {normalize_dest(e[0]) for e in kept}
    return kept, sorted({normalize_dest(e[0]) for e in binaries} - kept_dests)


def verify_qt(dests: Iterable[str]) -> None:
    """Raise if the Linux native window would be missing one of its parts."""
    found = {normalize_dest(d) for d in dests}
    missing = [d for d in REQUIRED_QT if d not in found]
    if missing:
        raise RuntimeError(f"bundle filter: required Qt files missing: {missing}")


def verify_filtered(kept: Iterable[Sequence]) -> None:
    """Raise if a file the app needs is missing after filtering."""
    dests = {normalize_dest(entry[0]) for entry in kept}
    missing = [d for d in REQUIRED_DATA if d not in dests]
    missing += [
        p for p in REQUIRED_DATA_PREFIXES if not any(d.startswith(p) for d in dests)
    ]
    if missing:
        raise RuntimeError(f"bundle filter: required data missing: {missing}")
    wrongly = [d for d in REQUIRED_DATA if unused_data_rule(d)]
    if wrongly:
        raise RuntimeError(f"bundle filter: rule matches required data: {wrongly}")
