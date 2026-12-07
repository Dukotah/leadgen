"""
Start Lead Engine's interface.

    leadgen-gui                 native window, or your browser if there is no window system
    leadgen-gui --browser       always use your default browser
    leadgen-gui --serve         headless: just serve (Docker, a server); print the address
    leadgen-gui --port 8080 --data-dir ~/leads

This is also the entry point the packaged desktop app runs, so it must work with
no console at all (a double-clicked .exe has no stdout) and fail with a message in
a log file instead of vanishing.
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from .. import appdata
from .._version import __version__
from ..console import enable_utf8

PREFERRED_PORTS = (5000, 5001, 5050, 8000, 8080, 8765, 8910)


def pick_port(host: str, preferred: int | None = None) -> int:
    """A free port, preferring a stable one (the page's saved settings are keyed by
    address, so the same port each launch keeps them), else any the OS offers."""
    candidates = ([preferred] if preferred else []) + [p for p in PREFERRED_PORTS if p != preferred]
    for p in candidates:
        with socket.socket() as s:
            try:
                s.bind((host, p))
                return p
            except OSError:
                continue
    with socket.socket() as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _wait_for_server(host: str, port: int, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def _resolve_data_dir(arg: str | None) -> Path:
    """The data folder, falling back to a temp folder (with a warning) if the
    preferred location cannot be written, so the app still starts."""
    wanted = Path(arg).expanduser() if arg else None
    try:
        return appdata.ensure_dirs(wanted)
    except OSError as e:
        fallback = Path(tempfile.gettempdir()) / appdata.FOLDER_NAME
        sys.stderr.write(f"Could not use {wanted or appdata.data_dir()} ({e}); using {fallback}\n")
        return appdata.ensure_dirs(fallback)


def run_native_window(url: str, root: Path) -> bool:
    """Open the app in a native window. Returns False if that is not possible here
    (no pywebview, no window system) so the caller can fall back to the browser."""
    try:
        import webview
    except Exception:
        return False
    try:
        # Without this the native window silently ignores every download link.
        settings = getattr(webview, "settings", None)
        if isinstance(settings, dict):
            settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            "Lead Engine", url, width=1180, height=900, min_size=(860, 640), resizable=True
        )
        # Persist the window's storage: by default it runs in private mode, which
        # forgets saved settings, the intro tour and "contacted" marks every launch.
        webview.start(private_mode=False, storage_path=str(appdata.webview_dir(root)))
        return True
    except Exception as e:
        logging.getLogger("leadgen.gui").warning("native window unavailable: %s", e)
        return False


def _setup_logging(root: Path) -> None:
    try:
        logging.basicConfig(
            filename=str(root / "lead-engine.log"),
            level=logging.WARNING,
            format="%(asctime)s %(name)s %(levelname)s %(message)s",
        )
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    enable_utf8()
    ap = argparse.ArgumentParser(prog="leadgen-gui", description="Lead Engine desktop app")
    ap.add_argument("--browser", action="store_true", help="use your default browser, not a window")
    ap.add_argument("--serve", action="store_true", help="headless: serve only, open nothing")
    ap.add_argument("--host", default=os.environ.get("LEADGEN_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--data-dir", default=None, help="where exports and history are kept")
    ap.add_argument("--version", action="version", version=f"Lead Engine {__version__}")
    args = ap.parse_args(argv)

    try:
        from werkzeug.serving import make_server

        from .app import create_app
    except ImportError:
        sys.stderr.write('The interface needs Flask: pip install "leadgen[gui]"\n')
        return 1

    root = _resolve_data_dir(args.data_dir)
    _setup_logging(root)
    app = create_app(root)
    port = pick_port(args.host, args.port)
    server = make_server(args.host, port, app, threaded=True)
    threading.Thread(target=server.serve_forever, name="leadgen-http", daemon=True).start()

    shown_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host  # noqa: S104
    url = f"http://{shown_host}:{port}"
    print("\n" + "=" * 50)
    print(f"  Lead Engine {__version__}  ->  {url}")
    print(f"  Your files are saved in: {root}")
    print("=" * 50 + "\n")

    if not _wait_for_server(shown_host, port):
        sys.stderr.write(f"Lead Engine failed to start on {url}\n")
        logging.getLogger("leadgen.gui").error("server did not start on %s", url)
        return 1

    try:
        if args.serve:
            print("Serving. Press Ctrl+C to stop.")
        elif args.browser or not run_native_window(url, root):
            if not args.serve and not webbrowser.open(url):
                print(f"Open {url} in your browser.")
            print("Lead Engine is running. Close this window or press Ctrl+C to quit.")
            while True:
                time.sleep(1)
        else:
            return 0  # the native window was used and has been closed
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
