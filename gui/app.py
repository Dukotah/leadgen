"""Compatibility shim: the interface now lives in the installable package.

Kept so ``python gui/app.py``, run.sh / run.bat and the PyInstaller build keep
working from a source checkout. Command-line options are passed through, so the
packaged app accepts them too (``LeadEngine.exe --serve --port 8080``). New code
should use ``leadgen-gui`` or ``python -m leadgen.gui``.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from leadgen.gui.launch import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["--browser"] + sys.argv[1:]))
