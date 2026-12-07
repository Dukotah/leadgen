# Lead Engine: app launchers

The interface lives in the installable package, in [`leadgen/gui/`](../leadgen/gui).
This folder only holds small launchers for people running from a source checkout, and
the packaging recipe for the desktop app.

| File | What it is |
|---|---|
| `run.sh` / `run.bat` | Install the dependencies and open the app in your browser |
| `app.py`, `desktop_app.py`, `launch.py` | Tiny launchers that call `leadgen.gui.launch.main` and pass your command-line options through. `launch.py` is what the packaged app runs |
| `LeadEngine.spec` | The PyInstaller recipe for the one-file desktop app (see [BUILD_EXE.md](BUILD_EXE.md)) |
| `requirements.txt` | What the app needs (`pip install -r gui/requirements.txt`) |

If you installed with `pipx` or `pip`, you do not need this folder: run `leadgen-gui`.

Full guide to using the app, where your files go, and troubleshooting:
**[docs/GUI.md](../docs/GUI.md)**.
