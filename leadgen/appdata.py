"""
Where Lead Engine keeps the things a person cares about: the CSV/XLSX files it
writes and the history of past runs.

A packaged desktop app cannot write next to its own code (a one-file PyInstaller
build unpacks into a temp folder that is deleted on exit), so everything lives in
a normal, visible folder in the user's home:

    <Documents>/Lead Engine/
        exports/        one CSV + XLSX per run
        history.sqlite  past runs, reopenable from the GUI
        webview/        the native window's browser storage (settings, tags)

Override the location with the LEADGEN_DATA_DIR environment variable (the Docker
image sets it to /data so a volume can be mounted there).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

FOLDER_NAME = "Lead Engine"


def data_dir() -> Path:
    """The root data folder (not created here; see ensure_dirs)."""
    env = os.environ.get("LEADGEN_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    home = Path.home()
    docs = home / "Documents"
    return (docs if docs.is_dir() else home) / FOLDER_NAME


def exports_dir(root: Path | None = None) -> Path:
    return (root or data_dir()) / "exports"


def history_path(root: Path | None = None) -> Path:
    return (root or data_dir()) / "history.sqlite"


def webview_dir(root: Path | None = None) -> Path:
    return (root or data_dir()) / "webview"


def ensure_dirs(root: Path | None = None) -> Path:
    """Create the data folder tree and return its root. Raises OSError if the
    location is not writable (callers fall back or report it)."""
    base = root or data_dir()
    for sub in (base, exports_dir(base), webview_dir(base)):
        sub.mkdir(parents=True, exist_ok=True)
    return base


def open_folder(path: Path) -> bool:
    """Show `path` in the system file manager. Returns False when there is no
    desktop to open it on (a server, a container, a CI runner). Never raises."""
    try:
        target = str(path)
        if sys.platform.startswith("win"):
            os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606
            return True
        if sys.platform == "darwin":
            subprocess.Popen(["open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        opener = shutil.which("xdg-open")
        has_display = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        if opener and has_display:
            subprocess.Popen([opener, target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:
        return False
    return False
