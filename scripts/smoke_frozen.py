"""
Smoke-test a packaged Lead Engine binary (PyInstaller build).

Starts the binary headless, runs the offline demo through its real HTTP API and
checks the things that only come out right if everything was bundled correctly:
the page itself, the extractor modules (discovered at runtime, so easy to lose),
dnspython, and the files written to the data folder.

    python scripts/smoke_frozen.py dist/LeadEngine
    python scripts/smoke_frozen.py dist/LeadEngine.exe

Exit code 0 on success; on failure prints what went wrong and the app's own log.
"""

from __future__ import annotations

import csv
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

STARTUP_TIMEOUT = 90  # a one-file build unpacks itself first
RUN_TIMEOUT = 60


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(base: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"X-Leadgen": "1", "Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(base + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _check(ok: bool, what: str, failures: list[str]) -> None:
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        failures.append(what)


def main(binary: str) -> int:
    data_dir = Path(tempfile.mkdtemp(prefix="leadengine-smoke-"))
    log_path = data_dir / "server.out"
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    failures: list[str] = []
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(
            [binary, "--serve", "--port", str(port), "--data-dir", str(data_dir)],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            up = False
            deadline = time.time() + STARTUP_TIMEOUT
            while time.time() < deadline and proc.poll() is None:
                try:
                    up = _call(base, "/health")[0] == 200
                except OSError:
                    time.sleep(0.5)
                    continue
                if up:
                    break
            _check(up, "app starts and answers /health", failures)
            if not up:
                raise SystemExit(_finish(failures, log_path))

            status, page = _call(base, "/")
            _check(
                status == 200 and b"Lead Engine" in page,
                "page is served (index.html bundled)",
                failures,
            )

            status, body = _call(base, "/run", {"vertical": "web_design", "demo": True})
            _check(status == 200, "demo run starts", failures)
            job = json.loads(body)["job_id"]
            result: dict = {}
            deadline = time.time() + RUN_TIMEOUT
            while time.time() < deadline:
                result = json.loads(_call(base, f"/progress/{job}")[1])
                if result.get("done"):
                    break
                time.sleep(0.3)
            _check(
                bool(result.get("done")) and not result.get("error"),
                f"demo run finishes cleanly {result.get('error') or ''}",
                failures,
            )
            _check(
                (result.get("stats") or {}).get("total") == 4,
                "qualify gate kept 4 of 5 demo businesses",
                failures,
            )

            cafe = next(
                (r for r in result.get("leads") or [] if r.get("name") == "Sunrise Cafe"), {}
            )
            _check(
                cafe.get("owner_name") == "Maria Santos", "extractors ran: owner found", failures
            )
            _check(
                bool(cafe.get("instagram")) and bool(cafe.get("hours")),
                "extractors ran: socials + hours found",
                failures,
            )
            _check(
                cafe.get("email_status") == "unverified",
                "email gate ran (demo marks emails unchecked)",
                failures,
            )

            exports = data_dir / "exports"
            files = sorted(p.name for p in exports.glob("*"))
            _check(
                any(f.endswith("_crm.csv") for f in files)
                and any(f.endswith(".xlsx") for f in files),
                f"files written to the data folder: {files}",
                failures,
            )
            _check((data_dir / "history.sqlite").exists(), "history database created", failures)

            status, csv_bytes = _call(base, "/download/csv/1")
            header = (
                csv_bytes.decode("utf-8-sig").splitlines()[0].split(",") if status == 200 else []
            )
            _check(
                {"id", "fingerprint", "email_status", "owner_name"} <= set(header),
                "CRM csv has the identity and verification columns",
                failures,
            )
            rows = (
                list(csv.DictReader(csv_bytes.decode("utf-8-sig").splitlines()))
                if status == 200
                else []
            )
            _check(len(rows) == 4, "CRM csv has 4 rows", failures)

            status, _ = _call(base, "/health")
            _check(status == 200, "still healthy after the run", failures)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
    return _finish(failures, log_path)


def _finish(failures: list[str], log_path: Path) -> int:
    if failures:
        print(
            f"\n{len(failures)} check(s) failed. App output:\n"
            + log_path.read_text(errors="replace")[-3000:]
        )
        return 1
    print("\nAll smoke checks passed.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/smoke_frozen.py <path-to-LeadEngine-binary>")
    sys.exit(main(sys.argv[1]))
