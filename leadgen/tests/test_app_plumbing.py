"""Data folder, history store, job manager, launcher and packaging facts (offline)."""

import socket
import sys
import threading
import time
from pathlib import Path

import pytest

import leadgen
from leadgen import appdata
from leadgen.config import tomllib
from leadgen.gui.jobs import Busy, Job, JobManager
from leadgen.store import RunStore


# ── data folder ───────────────────────────────────────────────────────────────
def test_data_dir_honours_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("LEADGEN_DATA_DIR", str(tmp_path / "mine"))
    assert appdata.data_dir() == tmp_path / "mine"


def test_default_data_dir_is_a_visible_folder_in_documents(monkeypatch, tmp_path):
    monkeypatch.delenv("LEADGEN_DATA_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert appdata.data_dir() == tmp_path / "Lead Engine"  # no Documents folder yet
    (tmp_path / "Documents").mkdir()
    assert appdata.data_dir() == tmp_path / "Documents" / "Lead Engine"


def test_ensure_dirs_creates_the_tree(tmp_path):
    root = appdata.ensure_dirs(tmp_path / "x" / "Lead Engine")
    assert appdata.exports_dir(root).is_dir() and appdata.webview_dir(root).is_dir()
    assert appdata.history_path(root) == root / "history.sqlite"


def test_open_folder_is_false_without_a_desktop(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert appdata.open_folder(tmp_path) is False


# ── history store ─────────────────────────────────────────────────────────────
def test_store_delete_prune_and_summaries(tmp_path):
    st = RunStore(tmp_path / "h.sqlite")
    ids = [
        st.save_run({"vertical": "v", "market": f"m{i}", "files": {"csv": f"{i}.csv"}}, [{"i": i}])
        for i in range(5)
    ]
    assert [r["meta"]["market"] for r in st.list_summaries(3)] == ["m4", "m3", "m2"]
    dropped = st.prune(keep=2)
    assert sorted(m["market"] for m in dropped) == ["m0", "m1", "m2"]
    assert [r["id"] for r in st.list_summaries(10)] == [ids[4], ids[3]]
    assert st.delete_run(ids[4]) is True and st.delete_run(ids[4]) is False
    assert st.get_run(ids[3])["leads"] == [{"i": 3}]


# ── job manager ───────────────────────────────────────────────────────────────
def test_one_job_at_a_time_then_the_next_may_start():
    jm = JobManager()
    release = threading.Event()
    first = jm.start(lambda job: release.wait(5))
    with pytest.raises(Busy):
        jm.start(lambda job: None)
    assert jm.active() is first
    release.set()
    deadline = time.time() + 5
    while not first.done and time.time() < deadline:
        time.sleep(0.02)
    assert first.done and jm.active() is None
    assert jm.start(lambda job: None).id != first.id


def test_a_crashing_job_still_finishes_with_an_error():
    jm = JobManager()

    def boom(job):
        raise RuntimeError("kaboom")

    job = jm.start(boom)
    deadline = time.time() + 5
    while not job.done and time.time() < deadline:
        time.sleep(0.02)
    assert job.done and "kaboom" in job.error


def test_finished_jobs_are_evicted_and_ids_are_not_guessable():
    jm = JobManager(keep=3)
    jobs = []
    for _ in range(6):
        j = jm.start(lambda job: None)
        while not j.done:
            time.sleep(0.005)
        jobs.append(j)
    assert jm.get(jobs[0].id) is None and jm.get(jobs[-1].id) is jobs[-1]
    assert len({j.id for j in jobs}) == 6 and all(len(j.id) >= 12 for j in jobs)


def test_job_log_is_bounded_and_cancel_is_ignored_once_done():
    j = Job(id="x")
    for i in range(2500):
        j.log(i)
    assert len(j.lines) == 2000 and j.lines[-1].endswith("2499")
    j.request_cancel()
    assert j.cancel_event.is_set()
    k = Job(id="y")
    k.done = True
    k.request_cancel()
    assert not k.cancel_event.is_set()


# ── launcher ──────────────────────────────────────────────────────────────────
def test_pick_port_prefers_the_requested_port_and_skips_busy_ones():
    from leadgen.gui.launch import pick_port

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
    assert pick_port("127.0.0.1", free) == free
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert pick_port("127.0.0.1", taken) != taken


def test_unwritable_data_dir_falls_back_to_a_temp_folder(monkeypatch, tmp_path):
    import tempfile

    from leadgen.gui.launch import _resolve_data_dir

    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    root = _resolve_data_dir(str(blocker / "sub"))
    assert root == tmp_path / "tmp" / "Lead Engine" and (root / "exports").is_dir()


def test_leadgen_gui_subcommand_is_wired(capsys):
    from leadgen.__main__ import main

    with pytest.raises(SystemExit) as e:
        main(["gui", "--version"])
    assert e.value.code == 0 and f"Lead Engine {leadgen.__version__}" in capsys.readouterr().out


def test_demo_flag_with_a_business_type(tmp_path, capsys):
    from leadgen.__main__ import main

    assert (
        main(
            [
                "--demo",
                "--category",
                "plumber",
                "--quiet",
                "--json-summary",
                "--out",
                str(tmp_path / "d"),
            ]
        )
        == 0
    )
    assert '"total":1' in capsys.readouterr().out


# ── packaging facts ───────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parents[2]


def test_versions_agree():
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert meta["project"]["version"] == leadgen.__version__


def test_the_gui_is_packaged_with_its_page():
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "leadgen.gui" in meta["tool"]["setuptools"]["packages"]
    assert "index.html" in meta["tool"]["setuptools"]["package-data"]["leadgen.gui"]
    assert meta["project"]["scripts"]["leadgen-gui"] == "leadgen.gui.launch:main"
    assert (ROOT / "leadgen" / "gui" / "index.html").is_file()


def test_release_notes_come_from_the_changelog(capsys):
    import subprocess

    out = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "release_notes.py"),
            str(ROOT / "CHANGELOG.md"),
            "v" + leadgen.__version__,
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stderr
    assert "### Added" in out.stdout and "SHA256SUMS" in out.stdout
    assert "## [" not in out.stdout  # only this version's section
    missing = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "release_notes.py"),
            str(ROOT / "CHANGELOG.md"),
            "v0.0.1",
        ],
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 1
