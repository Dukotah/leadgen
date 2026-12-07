"""
Background runs for the GUI: one at a time, cancellable, bounded in memory.

A run can take minutes, so the browser starts it and then polls. Only one run may
be active (the pipeline writes its output paths to a process-wide slot, and a
person pressing the button twice should not hammer public data servers twice).
Finished jobs are kept briefly so the page can fetch their result, then evicted;
the durable record is the history database, not this object.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

MAX_LOG_LINES = 2000


class Busy(Exception):
    """A run is already in progress."""


@dataclass
class Job:
    id: str
    started: float = field(default_factory=time.time)
    lines: list[str] = field(default_factory=list)
    done: bool = False
    error: str | None = None
    notice: str | None = None
    cancelled: bool = False
    stats: dict | None = None
    files: dict | None = None
    run_id: int | None = None
    leads: list[dict] | None = None
    columns: list | None = None
    default_visible: list[str] | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def log(self, msg: object = "") -> None:
        line = f"[{datetime.now():%H:%M:%S}] {msg}"
        self.lines.append(line)
        if len(self.lines) > MAX_LOG_LINES:
            del self.lines[: len(self.lines) - MAX_LOG_LINES]

    def request_cancel(self) -> None:
        if not self.done:
            self.cancel_event.set()
            self.log("Cancelling: stopping at the next safe point...")


class JobManager:
    def __init__(self, keep: int = 8) -> None:
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()
        self._keep = keep

    def start(self, target: Callable[..., None], *args: object) -> Job:
        """Run target(job, *args) on a worker thread. Raises Busy if a run is active."""
        with self._lock:
            if any(not j.done for j in self._jobs.values()):
                raise Busy()
            job = Job(id=secrets.token_urlsafe(9))
            self._jobs[job.id] = job
            while len(self._jobs) > self._keep:
                oldest_id, oldest = next(iter(self._jobs.items()))
                if not oldest.done:
                    break
                del self._jobs[oldest_id]

        def _wrapped() -> None:
            try:
                target(job, *args)
            except BaseException as e:  # a worker must always finish its job
                job.error = job.error or f"{type(e).__name__}: {e}"
            finally:
                job.done = True

        threading.Thread(target=_wrapped, name=f"leadgen-run-{job.id}", daemon=True).start()
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active(self) -> Job | None:
        with self._lock:
            return next((j for j in self._jobs.values() if not j.done), None)
