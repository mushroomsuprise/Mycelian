# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/spore_studio/guide_index.py stays in step with the editor's guides.js."""

import re
from pathlib import Path

from modules.spore_studio import guide_index

GUIDES_JS = Path(__file__).resolve().parents[2] / "assets" / "default_assets" / "spore_studio" / "guides.js"


def test_same_guides_as_the_editor():
    source = GUIDES_JS.read_text(encoding="utf-8").split("var GUIDES = [", 1)[1]
    pairs = re.findall(r'^            id: "(\w+)", icon:.*?^            question: "([^"]+)"', source, re.S | re.M)
    assert [(g.id, g.question) for g in guide_index.GUIDES] == pairs
    assert len(pairs) >= 12
    assert guide_index.GUIDE_IDS == {gid for gid, _question in pairs}


def test_keywords_are_not_filler():
    for entry in guide_index.GUIDES:
        assert entry.keywords == entry.keywords.lower()
        assert len(set(entry.keywords.split()) - guide_index.FILLER) >= 3, entry.id
