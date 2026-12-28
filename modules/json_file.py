# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Read a JSON file from the user's data folder, whatever text encoding it was saved in."""

from __future__ import annotations

import json
import locale
from pathlib import Path
from typing import Any, Union


def read_json_file(path: Union[str, Path]) -> Any:
    """The contents of *path*: UTF-8, with or without a byte order mark (Notepad adds one).

    Falls back to the computer's own encoding, which older versions used on Windows.
    Raises like ``open`` and ``json.load``: OSError, or ValueError when it isn't JSON.
    """
    data = Path(path).read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode(locale.getencoding())
    return json.loads(text)
