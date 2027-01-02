# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/overlay_recovery_inject.py (script injection, io.connect rewrite)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.spore_studio import overlay_recovery_inject as inj  # noqa: E402

SIO = '<script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.7.2/socket.io.js"></script>'
LOCAL_SIO = inj._SOCKET_IO_SCRIPT
REC = inj._OVERLAY_RECOVERY_SCRIPT
AQ = inj._ALERT_QUEUE_SCRIPT
LOG = inj._TEMPLATE_LOGGER_SCRIPT


@pytest.fixture(autouse=True)
def _fresh_client_check():
    """Other tests use an empty assets folder, and the answer for that one is remembered."""
    check = inj._has_local_socket_io  # a test replaces it
    check.cache_clear()
    yield
    check.cache_clear()


def test_injects_after_socket_io_tag_in_order():
    html = f"<html><head>{SIO}</head><body></body></html>"
    out = inj.inject_overlay_recovery(html)
    # The logger is inserted right after the recovery script, ahead of the queue script.
    assert SIO not in out
    assert out.index(LOCAL_SIO) < out.index(REC) < out.index(LOG) < out.index(AQ)
    assert out.count(REC) == 1 and out.count(AQ) == 1 and out.count(LOG) == 1


def test_socket_io_tag_match_is_case_insensitive_and_only_first():
    tag = SIO.replace("<script", "<SCRIPT").replace("</script>", "</SCRIPT>")
    out = inj.inject_overlay_recovery(f"<head>{tag}{tag}</head>")
    assert out.count(REC) == 1
    assert out.index(REC) > out.index(LOCAL_SIO)


def test_falls_back_to_head_close():
    out = inj.inject_overlay_recovery("<html><head><title>x</title></head></html>")
    assert f"    {REC}" in out and AQ in out and LOG in out
    assert out.index(REC) < out.index("</head>")


def test_no_head_no_socket_tag_only_rewrites():
    html = "<div>plain</div>"
    assert inj.inject_overlay_recovery(html) == html


def test_existing_recovery_script_is_not_duplicated():
    html = f"<head>{REC}</head>"
    out = inj.inject_overlay_recovery(html)
    assert out.count(REC) == 1
    assert AQ in out and LOG in out


def test_custom_recovery_reference_still_gets_logger_in_head():
    # Mentions overlay_recovery.js but not the exact canonical tag: the alert-queue
    # replace finds nothing to anchor to and the logger goes before </head>.
    html = '<head><script src="/x/overlay_recovery.js?v=2"></script></head>'
    out = inj.inject_overlay_recovery(html)
    assert AQ not in out
    assert f"    {LOG}\n</head>" in out


def test_custom_recovery_without_head_gets_nothing_extra():
    html = '<script src="/x/overlay_recovery.js?v=2"></script>'
    assert inj.inject_overlay_recovery(html) == html


def test_already_complete_page_is_unchanged():
    html = f"<head>{REC}{AQ}{LOG}</head>"
    assert inj.inject_overlay_recovery(html) == html


def test_rewrites_io_connect_variants():
    html = (
        "<head></head><script>"
        "var socket = io.connect('http://' + document.domain + ':' + location.port);\n"
        "const socket = io.connect('http://' + document.domain + ':' + location.port, {transports: ['websocket']});\n"
        "broadcastSocket = io.connect('http://' + document.domain + ':' + location.port);\n"
        "let other = io.connect('http://' + document.domain + ':' + location.port);\n"
        "</script>"
    )
    out = inj.inject_overlay_recovery(html)
    target = "MycelianOverlay.connect('http://' + document.domain + ':' + location.port)"
    assert f"var socket = {target};" in out
    assert f"const socket = {target};" in out
    assert f"broadcastSocket = {target};" in out
    # Only `socket` variables are rewritten.
    assert "let other = io.connect(" in out
    assert "transports" not in out


def test_socket_io_comes_from_mycelian_not_the_cdn():
    tag = (
        '<script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.0.1/socket.io.js"\n'
        '        integrity="sha512-x"\n        crossorigin="anonymous"></script>'
    )
    assert inj.use_local_socket_io(f"<head>{tag}</head>") == f"<head>{LOCAL_SIO}</head>"
    old = tag.replace("4.0.1", "2.3.0")
    assert inj.use_local_socket_io(old) == old  # speaks another protocol
    assert (ROOT / "assets" / "default_assets" / "socket.io.min.js").is_file()


def test_socket_io_stays_on_the_cdn_without_the_bundled_copy(monkeypatch):
    monkeypatch.setattr(inj, "_has_local_socket_io", lambda: False)
    out = inj.inject_overlay_recovery(f"<head>{SIO}</head>")
    assert SIO in out and out.index(SIO) < out.index(REC)


def test_every_shipped_template_gets_the_local_client():
    import re
    import subprocess

    names = subprocess.run(
        ["git", "ls-files", "templates/*.html"], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.split()
    for name in names:
        out = inj.inject_overlay_recovery((ROOT / name).read_text(encoding="utf-8"))
        assert LOCAL_SIO in out and "cdnjs.cloudflare.com/ajax/libs/socket.io" not in out, name
        assert out.index(LOCAL_SIO) < out.index(REC), name
        assert re.search(r"MycelianOverlay\.connect\(", out), name
