# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/editor_steps.py: the numbered steps of the connector and chatbot editors."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from nicegui import ui  # noqa: E402

from modules.uiwindows.chatbot_editor import ChatbotEditor  # noqa: E402
from modules.uiwindows.connector_editor import ConnectorEditor  # noqa: E402
from modules.uiwindows.editor_steps import EditorSteps  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class Editor(EditorSteps):
    def __init__(self):
        self._live = []


def test_both_editors_share_the_step():
    assert ConnectorEditor._step is EditorSteps._step and ChatbotEditor._step is EditorSteps._step


def test_step_shows_its_number_titles_and_body():
    editor, made = Editor(), {}

    def build():
        made["body"] = editor._step(2, "IF", "Conditions", "All must match", lambda box: ui.label("Body here"))

    async def check(user):
        for text in ("IF", "Conditions", "All must match", "Body here"):
            await user.should_see(text)
        body = made["body"]
        assert body.classes == ["ce-stack"]
        rail, main = body.parent_slot.parent.parent_slot.parent.default_slot.children
        assert '<span class="ce-step-n">2</span>' in rail.content
        head = main.default_slot.children[0]
        assert [c.classes for c in head.default_slot.children] == [["ce-step-key"], ["ce-step-title"], ["ce-step-sub"], ["ce-spacer"]]
        assert [child.text for child in body.default_slot.children] == ["Body here"]  # returned: what holds the body
        assert editor._live == []  # no tag, nothing to refresh

    run_ui(build, check)


def test_tag_follows_its_text_until_the_step_is_gone():
    editor, now, made = Editor(), {"text": "2 actions"}, {}

    def build():
        with ui.column() as made["page"]:
            editor._step(3, "THEN", "Actions", "", lambda box: None, tag=lambda: now["text"])

    async def check(user):
        await user.should_see("2 actions")
        (refresh,) = editor._live
        tag = next(e for e in made["page"].descendants() if "ce-tag" in e.classes)
        now["text"] = ""
        assert refresh() is True and tag.visible is False
        now["text"] = "3 actions"
        assert refresh() is True and tag.text == "3 actions" and tag.visible is True
        made["page"].clear()
        assert refresh() is False

    run_ui(build, check)
