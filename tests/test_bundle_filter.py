#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The build's unused-data filter only drops files nothing reads at runtime."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_filter():
    spec = importlib.util.spec_from_file_location(
        "mycelian_bundle_filter_test", ROOT / "packaging" / "bundle_filter.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bf = _load_filter()

# Anything NiceGUI or the browser loads from the package directory.
_SERVED_SUFFIXES = (".js", ".mjs", ".css", ".vue", ".html", ".svg", ".ico", ".woff",
                    ".woff2", ".ttf", ".png", ".json", ".txt")


def _package_dests(package: str):
    spec = importlib.util.find_spec(package)
    base = Path(spec.origin).parent
    for path in base.rglob("*"):
        if path.is_file():
            yield f"{package}/{path.relative_to(base).as_posix()}", path


class RuleTests(unittest.TestCase):
    def test_rules_match_only_the_intended_files(self) -> None:
        drop = {
            "nicegui/static/socket.io.min.js.map": "source-map",
            "nicegui/elements/echart/dist/index.js.map": "source-map",
            "nicegui\\elements\\codemirror\\dist\\css-C4GSMmGA.js.map": "source-map",
            "pycountry/locales/de/LC_MESSAGES/iso3166-1.mo": "pycountry-locales",
            "nicegui/elements/__pycache__/button.cpython-314.pyc": "nicegui-pycache",
            "nicegui/__pycache__/ui.cpython-314.pyc": "nicegui-pycache",
            "nicegui/elements/aggrid/package.json": "nicegui-npm-build-input",
            "nicegui/elements/aggrid/package-lock.json": "nicegui-npm-build-input",
            "nicegui/elements/aggrid/rollup.config.mjs": "nicegui-npm-build-input",
            "nicegui/elements/aggrid/src/index.mjs": "nicegui-npm-build-input",
            "nicegui/elements/aggrid/aggrid.js": "nicegui-unused-element",
            "nicegui/elements/plotly/dist/index.js": "nicegui-unused-element",
            "nicegui/elements/mermaid/mermaid.js": "nicegui-unused-element",
            "nicegui/static/quasar.umd.js": "nicegui-dev-build",
            "nicegui/static/vue.esm-browser.js": "nicegui-dev-build",
            "nicegui/static/quasar.important.css": "nicegui-dev-build",
            "nicegui/static/sass.dart.js": "nicegui-sass",
            "nicegui/static/lang/de.umd.prod.js": "quasar-lang",
        }
        for dest, rule in drop.items():
            self.assertEqual(bf.unused_data_rule(dest), rule, dest)
        keep = [
            "nicegui/static/socket.io.min.js",
            "nicegui/static/dompurify.mjs",
            "nicegui/static/nicegui.js",
            "nicegui/elements/echart/dist/index.js",
            "nicegui/elements/markdown.js",
            "nicegui/elements/button.py",
            "nicegui/templates/index.html",
            "nicegui/static/lang/en-US.umd.prod.js",
            "nicegui/static/quasar.umd.prod.js",
            "nicegui/static/quasar.important.prod.css",
            "nicegui/elements/aggrid/aggrid.py",
            "nicegui/elements/codemirror/dist/index.js",
            "nicegui/elements/sortable/dist/index.js",
            "pycountry/databases/iso3166-1.json",
            "pycountry/locales/README",
            "PIL/__pycache__/Image.cpython-314.pyc",
            "webview/js/api.js.map",
            "certifi/cacert.pem",
            "modules/help_system/assets/help.js",
            "factorio_mod/package.json",
            "nicegui/package.json",
            "nicegui/static/src/x.js",
        ]
        for dest in keep:
            self.assertIsNone(bf.unused_data_rule(dest), dest)

    def test_required_data_is_never_matched(self) -> None:
        for dest in bf.REQUIRED_DATA:
            self.assertIsNone(bf.unused_data_rule(dest), dest)

    def test_verify_fails_when_required_data_is_missing(self) -> None:
        with self.assertRaises(RuntimeError):
            bf.verify_filtered([("nicegui/static/nicegui.js", "x", "DATA")])


class InstalledPackageTests(unittest.TestCase):
    """Apply the rules to the installed NiceGUI/pycountry trees."""

    # Rules that drop files NiceGUI could serve, but only for features Mycelian never uses.
    _UNUSED_FEATURE_RULES = ("nicegui-unused-element", "nicegui-dev-build", "nicegui-sass", "quasar-lang")

    def test_every_served_nicegui_file_except_maps_is_kept(self) -> None:
        dropped_rules = set()
        for dest, _path in _package_dests("nicegui"):
            rule = bf.unused_data_rule(dest)
            if rule:
                dropped_rules.add(rule)
            served = "/dist/" in dest or dest.startswith(
                ("nicegui/static/", "nicegui/templates/")
            )
            if dest.endswith(_SERVED_SUFFIXES) and served:
                if not dest.endswith(".js.map") and rule not in self._UNUSED_FEATURE_RULES:
                    self.assertIsNone(rule, dest)
            if dest.endswith(".py"):
                self.assertIsNone(rule, dest)
        self.assertIn("source-map", dropped_rules)

    def test_nicegui_rules_only_drop_maps_caches_and_npm_inputs(self) -> None:
        for dest, path in _package_dests("nicegui"):
            rule = bf.unused_data_rule(dest)
            if rule == "source-map":
                self.assertTrue(path.name.endswith(".js.map"), dest)
            elif rule == "nicegui-pycache":
                self.assertEqual(path.parent.name, "__pycache__", dest)
            elif rule == "nicegui-npm-build-input":
                parts = dest.split("/")
                self.assertEqual(parts[1], "elements", dest)
                self.assertTrue(
                    parts[3] in ("package.json", "package-lock.json", "rollup.config.mjs")
                    or parts[3] == "src",
                    dest,
                )
            elif rule == "nicegui-unused-element":
                parts = dest.split("/")
                self.assertIn(parts[2], ("plotly", "mermaid", "json_editor", "aggrid", "scene", "leaflet",
                                         "xterm", "joystick", "anywidget"), dest)
                self.assertFalse(dest.endswith(".py"), dest)
            elif rule == "nicegui-dev-build":
                self.assertTrue(dest.startswith("nicegui/static/") and ".prod." not in dest, dest)
            elif rule == "nicegui-sass":
                self.assertIn("/static/sass.", dest)
            elif rule == "quasar-lang":
                self.assertTrue(dest.startswith("nicegui/static/lang/") and "en-US" not in dest, dest)
            else:
                self.assertIsNone(rule, dest)

    def test_pycountry_keeps_databases_and_drops_only_mo(self) -> None:
        for dest, _path in _package_dests("pycountry"):
            rule = bf.unused_data_rule(dest)
            if "/databases/" in dest or dest.endswith(".py"):
                self.assertIsNone(rule, dest)
            if rule:
                self.assertTrue(dest.endswith(".mo") and "/locales/" in dest, dest)

    def test_shipped_windows_exe_drops_only_expected_entries(self) -> None:
        exe = ROOT / "packaged" / "windows" / "Mycelian.exe"
        try:
            from PyInstaller.archive.readers import CArchiveReader
        except ImportError:
            self.skipTest("PyInstaller not installed")
        if not exe.is_file():
            self.skipTest("no packaged Windows build")
        toc = list(CArchiveReader(str(exe)).toc)
        # Folder layout (build.py --layout folder): the data files sit in runtime\ next to
        # the exe instead of inside it, so they are part of what ships too.
        runtime = exe.parent / "runtime"
        if runtime.is_dir():
            toc += [p.relative_to(runtime).as_posix() for p in runtime.rglob("*") if p.is_file()]
        datas = [(name, "", "DATA") for name in toc]
        kept, _removed = bf.filter_unused_data(datas)  # raises if REQUIRED_DATA lost
        kept_names = {bf.normalize_dest(e[0]) for e in kept}
        for name in toc:
            dest = bf.normalize_dest(name)
            if dest not in kept_names:
                self.assertTrue(
                    dest.endswith((".js.map", ".mo", ".pyc", "package.json",
                                   "package-lock.json", "rollup.config.mjs"))
                    or "/src/" in dest
                    or bf.unused_data_rule(dest) in InstalledPackageTests._UNUSED_FEATURE_RULES,
                    dest,
                )
            elif dest.startswith("nicegui/") and "/dist/" in dest:
                self.assertFalse(dest.endswith(".map"), dest)


_NO_LOCALES_PROBE = textwrap.dedent(
    """
    import sys
    opened = []
    sys.addaudithook(lambda ev, args: opened.append(str(args[0])) if ev == "open" else None)
    import base64
    from psnawp_api.utils.misc import extract_region_from_npid
    country = extract_region_from_npid(base64.b64encode(b"VaultTec-Co@b7.us").decode())
    assert country is not None and country.alpha_2 == "US", country
    print("COUNTRY", country.name)
    import pycountry
    assert pycountry.countries.get(alpha_2="JP").name == "Japan"
    hits = [p for p in opened if "locales" in p and "pycountry" in p]
    print("LOCALE_OPENS", len(hits))
    print("DB_OPENS", sum(1 for p in opened if p.endswith("iso3166-1.json")))
    """
)

_NO_AVIF_PROBE = textwrap.dedent(
    """
    import io, sys
    sys.modules["PIL._avif"] = None  # behave as if the extension is not bundled
    from PIL import Image
    for path in sys.argv[1:]:
        with Image.open(path) as im:
            im.load()
            buf = io.BytesIO()
            im.save(buf, format="PNG")
    Image.new("RGB", (4, 4)).save(io.BytesIO(), "PNG")
    Image.init()
    from PIL import AvifImagePlugin
    print("AVIF_SUPPORTED", AvifImagePlugin.SUPPORTED)
    print("OK")
    """
)


class RuntimeEvidenceTests(unittest.TestCase):
    def _run(self, code: str, *args: str) -> str:
        result = subprocess.run(
            [sys.executable, "-c", code, *args],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        return result.stdout

    def test_psn_country_lookup_never_opens_pycountry_locales(self) -> None:
        if importlib.util.find_spec("psnawp_api") is None:
            self.skipTest("psnawp not installed")
        out = self._run(_NO_LOCALES_PROBE)
        self.assertIn("LOCALE_OPENS 0", out)
        self.assertNotIn("DB_OPENS 0", out)  # the audit hook did see the real read

    def test_app_images_open_without_the_avif_codec(self) -> None:
        assets = ROOT / "assets" / "default_assets"
        paths = [
            assets / "icons" / "Mycelian.png",
            assets / "icons" / "Mycelian.ico",
            assets / "images" / "Mycelian.png",
        ]
        paths = [str(p) for p in paths if p.is_file()]
        if not paths:
            self.skipTest("assets missing")
        out = self._run(_NO_AVIF_PROBE, *paths)
        self.assertIn("AVIF_SUPPORTED False", out)
        self.assertIn("OK", out)



class LinuxQtTests(unittest.TestCase):
    """Qt parts the native window doesn't use (Linux only; nothing else bundles Qt)."""

    LIB = "PyQt6/Qt6/lib/"
    LINKS = {
        "app": {"libQt6Core.so.6", "libstdc++.so.6"},
        "webengine-binding": {"libQt6WebEngineCore.so.6"},
        "libQt6WebEngineCore.so.6": {"libQt6Quick.so.6", "libQt6Core.so.6", "libnss3.so"},
        "libQt6Quick.so.6": {"libQt6Core.so.6"},
        "qml-plugin": {"libQt6Quick3D.so.6"},
        "libQt6Quick3D.so.6": {"libQt6ShaderTools.so.6"},
    }

    def _binaries(self):
        libs = ["Core", "WebEngineCore", "Quick", "Quick3D", "ShaderTools"]
        real = [(f"{self.LIB}libQt6{n}.so.6", f"libQt6{n}.so.6", "BINARY") for n in libs]
        links = [(f"libQt6{n}.so.6", f"{self.LIB}libQt6{n}.so.6", "SYMLINK") for n in libs]
        return real + links + [
            ("Mycelian", "app", "EXTENSION"),
            ("PyQt6/QtWebEngineCore.abi3.so", "webengine-binding", "EXTENSION"),
            ("PyQt6/Qt6/qml/QtQuick3D/libplugin.so", "qml-plugin", "BINARY"),
            ("libstdc++.so.6", "/lib/x86_64-linux-gnu/libstdc++.so.6", "BINARY"),
            ("libnss3.so", "/usr/lib/libnss3.so", "BINARY"),
            ("nss/libsoftokn3.so", "/usr/lib/x86_64-linux-gnu/nss/libsoftokn3.so", "BINARY"),
            ("libxcb-cursor.so.0", "/usr/lib64/libxcb-cursor.so.0", "BINARY"),
            ("libxcb-randr.so.0", "/usr/lib64/libxcb-randr.so.0", "BINARY"),
            ("libpython3.14.so.1.0", "/usr/lib/libpython3.14.so.1.0", "BINARY"),
            ("pillow.libs/libtiff.so.6", "/p/site-packages/pillow.libs/libtiff.so.6", "BINARY"),
        ]

    def test_keeps_what_is_linked_and_drops_the_rest_with_its_links(self) -> None:
        kept, dropped = bf.trim_linux_libraries(self._binaries(), lambda path: self.LINKS.get(path, set()))
        self.assertEqual(
            {e[0] for e in kept},
            {
                "Mycelian", "PyQt6/QtWebEngineCore.abi3.so", "libxcb-cursor.so.0", "libpython3.14.so.1.0",
                "pillow.libs/libtiff.so.6",
            }
            | {f"{p}libQt6{n}.so.6" for p in ("", self.LIB) for n in ("Core", "WebEngineCore", "Quick")},
        )
        self.assertEqual(
            set(dropped),
            {
                "libstdc++.so.6", "libnss3.so", "nss/libsoftokn3.so", "libxcb-randr.so.0",
                "PyQt6/Qt6/qml/QtQuick3D/libplugin.so",
            }
            | {f"{p}libQt6{n}.so.6" for p in ("", self.LIB) for n in ("Quick3D", "ShaderTools")},
        )

    def test_system_python_keeps_the_libraries_only_it_uses(self) -> None:
        links = {
            "/usr/lib/python3.14/lib-dynload/_ssl.so": {"libssl.so.3", "libz.so.1"},
            "qtcore": {"libz.so.1"},
        }
        kept, _ = bf.trim_linux_libraries(
            [
                ("python3.14/lib-dynload/_ssl.so", "/usr/lib/python3.14/lib-dynload/_ssl.so", "EXTENSION"),
                ("PyQt6/QtCore.abi3.so", "qtcore", "EXTENSION"),
                ("libssl.so.3", "/usr/lib/libssl.so.3", "BINARY"),
                ("libz.so.1", "/usr/lib/libz.so.1", "BINARY"),
            ],
            lambda path: links.get(path, set()),
        )
        self.assertEqual(
            [e[0] for e in kept], ["python3.14/lib-dynload/_ssl.so", "PyQt6/QtCore.abi3.so", "libssl.so.3"]
        )

    def test_window_parts_are_kept_and_required(self) -> None:
        for dest in bf.REQUIRED_QT:
            self.assertIsNone(bf.unused_data_rule(dest), dest)
        bf.verify_qt(bf.REQUIRED_QT)
        with self.assertRaisesRegex(RuntimeError, "libqxcb.so"):
            bf.verify_qt([d for d in bf.REQUIRED_QT if "libqxcb" not in d])
        self.assertEqual(bf.unused_data_rule("PyQt6/Qt6/translations/qtwebengine_locales/de.pak"), "qt-web-locales")
        self.assertIsNone(bf.unused_data_rule("PyQt6/Qt6/translations/qtbase_de.qm"))


if __name__ == "__main__":
    unittest.main()
