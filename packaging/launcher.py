# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Entry script of the packaged Windows app: runs main.pyc from the runtime folder.

This file is compiled into Mycelian.exe, and any change to it changes the exe that every
update would then download again. Keep it this small. See packaging/app_code.py.
"""
import marshal
import os
import sys

__file__ = os.path.join(sys._MEIPASS, "main.py")
with open(os.path.join(sys._MEIPASS, "main.pyc"), "rb") as _handle:
    _code = marshal.loads(_handle.read()[16:])
exec(_code)
