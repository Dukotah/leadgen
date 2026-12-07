"""
Regression tests for console output on a legacy Windows code page.

`gui/app.py` printed an arrow in its startup banner, so on a stock cp1252
console the GUI died with UnicodeEncodeError before the server started and
`gui/run.bat` looked like it did nothing at all.
"""

import io
import pathlib
import re
import sys

import pytest

from leadgen.console import enable_utf8

ARROW = chr(0x2192)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

# Entry points a user can launch directly; their console output must stay
# printable on a terminal that cannot encode anything outside ASCII.
ENTRY_POINTS = (
    "gui/app.py",
    "gui/launch.py",
    "gui/desktop_app.py",
    "leadgen/gui/launch.py",
    "leadgen/gui/app.py",
    "leadgen/__main__.py",
    "scripts/new_vertical.py",
)

CONSOLE_CALL = re.compile(r"(?:\bprint|\binput|std(?:out|err)\.write)\([^\n]*", re.MULTILINE)


def _cp1252_stream():
    """A text stream that behaves like a stock Windows console."""
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", line_buffering=True)


def test_cp1252_stream_really_does_reject_the_arrow():
    # Guards the premise of the bug: without the fix this is a hard crash.
    stream = _cp1252_stream()
    with pytest.raises(UnicodeEncodeError):
        stream.write(ARROW)


def test_enable_utf8_lets_a_cp1252_stream_take_non_ascii(monkeypatch):
    stream = _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", stream)
    enable_utf8()
    print(f"  Lead Engine  {ARROW}  http://127.0.0.1:5000")  # must not raise
    stream.flush()
    assert "Lead Engine" in stream.buffer.getvalue().decode("utf-8")


def test_enable_utf8_survives_a_stream_without_reconfigure(monkeypatch):
    class Dumb:
        def write(self, text):
            return len(text)

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stdout", Dumb())
    monkeypatch.setattr(sys, "stderr", Dumb())
    enable_utf8()  # no attribute error, no exception


def test_enable_utf8_survives_a_missing_console(monkeypatch):
    # A PyInstaller windowed build has no stdout/stderr at all.
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    enable_utf8()


@pytest.mark.parametrize("rel", ENTRY_POINTS)
def test_entry_point_console_output_is_ascii(rel):
    path = REPO_ROOT / rel
    if not path.exists():  # installed as a package, without the repo tree
        pytest.skip(f"{rel} not present")
    source = path.read_text(encoding="utf-8")
    offenders = [line for line in CONSOLE_CALL.findall(source) if any(ord(ch) > 127 for ch in line)]
    assert not offenders, f"{rel} prints non-ASCII; a cp1252 console cannot encode it: {offenders}"
