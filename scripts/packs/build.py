# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Build Mycelian's own template packs for the gallery (gallery_repo/packs, its previews and index.json).

    .venv/bin/python scripts/packs/build.py

gallery_repo/ is a clone of the mycelian-gallery repository (see .gitignore): commit and push there to publish.
A pack that is there already is replaced.

``build.mjs`` makes the overlays with the real Spore Studio editor (needs Node). Pictures come from
``scripts/packs/previews/<pack>.webp``. The files only change when the overlays do: no dates, no version.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GALLERY = ROOT / "gallery_repo"
sys.path[:0] = [str(ROOT), str(GALLERY / "tools")]

import gallery  # noqa: E402
from modules import template_packs  # noqa: E402
from modules.spore_studio.template_codegen import compile_model  # noqa: E402

PACKS = {
    "speedrun": ("Speedrun layout", "Speedrun",
                 "One screen for the whole run: live splits, personal best, attempts and heart rate around your game. "
                 "Turn on LiveSplit in Settings → LiveSplit, and Heart Rate if you wear a monitor. Put your game and camera behind it in OBS."),
    "subathon": ("Subathon", "Subathon",
                 "A clock that grows with subs, bits and tips, a sub goal, the top gifters, and a wheel that spins for 5 or more gifted subs "
                 "and adds the time it lands on. All in one scene. Start the clock in Source Controls."),
    "neon": ("Neon Arcade", "Theme", "Glowing signs on a dark skyline: starting, break and ending screens, with chat and alerts to match."),
    "forest": ("Mushroom Forest", "Theme", "A cozy clearing with fireflies: starting, break and ending screens, with chat and alerts to match."),
    "paper": ("Print Shop", "Theme", "Bold black type on paper with one red accent: starting, break and ending screens, with chat and alerts to match."),
}


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "packs.json"
        subprocess.run(["node", str(HERE / "build.mjs"), str(data)], check=True)
        packs = json.loads(data.read_text(encoding="utf-8"))
        for key, (title, category, description) in PACKS.items():
            pack = packs[key]
            parts = [(model, compile_model(json.loads(json.dumps(model)))[1], []) for model in pack["templates"]]
            path = Path(template_packs.write_pack(
                str(Path(tmp) / f"{key}.mycelian"), parts=parts, scenes=pack.get("scenes") or [], looks=pack.get("looks") or {},
                preview=(HERE / "previews" / f"{key}.webp").read_bytes(), title=title, author="Mycelian", description=description,
                category=category, app_version="", created=0))
            listed = gallery.base_id(title)
            replace = listed if (GALLERY / "packs" / f"{listed}.mycelian").exists() else ""
            pack_id = gallery.add(GALLERY, path.read_bytes(), time.strftime("%Y-%m-%d"), replace=replace)
            print(f"{pack_id}: {len(parts)} templates, {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
