"""
Console output that survives a legacy Windows code page.

A stock `cmd.exe` / PowerShell window still reports cp1252, so printing any
character outside that code page raises `UnicodeEncodeError` and kills the
process. That is not a cosmetic problem: the GUI banner's arrow was the very
first line `gui/app.py` printed, so `gui/run.bat` died instantly on a clean
Windows machine before the server ever started.

`enable_utf8()` is the one-line guard every entry point calls first. Entry
points also keep their console strings ASCII, so the output stays readable on a
terminal that cannot render UTF-8 at all.
"""

from __future__ import annotations

import sys
from typing import Any


def enable_utf8() -> None:
    """Make stdout/stderr tolerate non-ASCII instead of crashing.

    Best effort and never raises: streams may be replaced (pytest), redirected,
    or absent entirely (a PyInstaller windowed build has no console at all).
    """
    for name in ("stdout", "stderr"):
        stream: Any = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            # Encoding is locked (or not a TextIOWrapper); at least stop a
            # stray glyph from raising.
            try:
                reconfigure(errors="replace")
            except Exception:
                pass
