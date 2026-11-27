"""Background runs as child processes (docs/ARCHITECTURE.md §3).

Each run is ``python -m milp_energy.cli run <scenario> --run-id <id>``: the child updates the
registry itself (running -> final status); the manager starts queued runs, enforces the
timeout, cancels on request and marks crashed children as failed.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from milp_energy.jobs.registry import RunRegistry, RunStatus, now

log = logging.getLogger(__name__)

PROCESS_LOG = "process.log"


@dataclass
class _Job:
    run_id: str
    scenario_path: Path
    run_dir: Path
    point: int | None = None
    process: subprocess.Popen[bytes] | None = None
    started: float = 0.0
    log_file: IO[bytes] | None = None


class JobManager:
    """Owns the child processes of one project. Call :meth:`poll` periodically."""

    def __init__(
        self,
        registry: RunRegistry,
        *,
        max_parallel: int = 1,
        timeout_s: float | None = None,
        python: str = sys.executable,
    ) -> None:
        self.registry = registry
        self.max_parallel = max_parallel
        self.timeout_s = timeout_s
        self.python = python
        self._queue: list[_Job] = []
        self._running: dict[str, _Job] = {}
        #: Guards the queue and the running jobs: the UI and the poller thread share them.
        self._lock = threading.RLock()
        self._poller: threading.Thread | None = None

    def submit(
        self, run_id: str, scenario_path: Path, run_dir: Path, *, point: int | None = None
    ) -> None:
        """Queue a run already registered as ``queued`` and start it if there is room.

        ``point`` selects the point of a sweep file (``--point`` of the child command).
        """
        with self._lock:
            self._queue.append(_Job(run_id, scenario_path, run_dir, point))
        self.poll()

    def command(self, job: _Job) -> list[str]:
        cmd = [
            self.python,
            "-m",
            "milp_energy.cli",
            "run",
            str(job.scenario_path),
            "--run-id",
            job.run_id,
        ]
        if job.point is not None:
            cmd += ["--point", str(job.point)]
        return cmd

    def _start(self, job: _Job) -> None:
        job.run_dir.mkdir(parents=True, exist_ok=True)
        job.log_file = (job.run_dir / PROCESS_LOG).open("wb")
        job.process = subprocess.Popen(
            self.command(job), stdout=job.log_file, stderr=subprocess.STDOUT
        )
        job.started = time.monotonic()
        self._running[job.run_id] = job
        self.registry.update(job.run_id, pid=job.process.pid)
        log.info("started run %s (pid %d)", job.run_id, job.process.pid)

    def _finish(self, job: _Job, status: RunStatus | None, message: str | None = None) -> None:
        """Close the job; ``status`` overrides what the child wrote (cancel, timeout, crash)."""
        if job.log_file is not None:
            job.log_file.close()
        self._running.pop(job.run_id, None)
        if status is not None:
            self.registry.update(job.run_id, status=status, finished_at=now(), message=message)

    def _stop(self, job: _Job) -> None:
        assert job.process is not None
        job.process.terminate()
        try:
            job.process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - stubborn child
            job.process.kill()
            job.process.wait()

    def start_polling(self, interval_s: float = 2.0) -> None:
        """Poll from a daemon thread every ``interval_s`` (idempotent).

        Without it the queue only advances when someone calls :meth:`poll` (e.g. the Ejecutar
        page), so a queued sweep would stall while the user looks at another page.
        """
        with self._lock:
            if self._poller is not None and self._poller.is_alive():
                return

            def loop() -> None:
                while True:
                    try:
                        self.poll()
                    except Exception:  # pragma: no cover - keep polling after a bad tick
                        log.exception("job poller tick failed")
                    time.sleep(interval_s)

            self._poller = threading.Thread(target=loop, name="milp-energy-jobs", daemon=True)
            self._poller.start()

    def poll(self) -> None:
        """Reap finished children, enforce timeouts and start queued runs."""
        with self._lock:
            self._poll()

    def _poll(self) -> None:
        for job in list(self._running.values()):
            assert job.process is not None
            code = job.process.poll()
            if code is None:
                if self.timeout_s is not None and time.monotonic() - job.started > self.timeout_s:
                    self._stop(job)
                    self._finish(job, RunStatus.TIMEOUT, f"exceeded {self.timeout_s:g} s")
                continue
            record = self.registry.get(job.run_id)
            crashed = record is None or not record.status.finished
            if crashed:
                self._finish(job, RunStatus.FAILED, f"process exited with code {code}")
            else:
                self._finish(job, None)
        while self._queue and len(self._running) < self.max_parallel:
            job = self._queue.pop(0)
            record = self.registry.get(job.run_id)
            if record is not None and record.status is RunStatus.QUEUED:
                self._start(job)

    def cancel(self, run_id: str) -> bool:
        """Cancel a queued or running run. Returns False if it was not active here."""
        with self._lock:
            return self._cancel(run_id)

    def _cancel(self, run_id: str) -> bool:
        for job in self._queue:
            if job.run_id == run_id:
                self._queue.remove(job)
                self.registry.update(run_id, status=RunStatus.CANCELLED, finished_at=now())
                return True
        job_running = self._running.get(run_id)
        if job_running is None:
            return False
        self._stop(job_running)
        self._finish(job_running, RunStatus.CANCELLED, "cancelled by the user")
        return True

    def active(self) -> list[str]:
        with self._lock:
            return [*self._running, *(j.run_id for j in self._queue)]

    def wait(self, run_id: str, *, timeout_s: float = 3600.0, interval_s: float = 0.2) -> RunStatus:
        """Block until ``run_id`` finishes (polling); returns its final status."""
        deadline = time.monotonic() + timeout_s
        while True:
            self.poll()
            record = self.registry.get(run_id)
            if record is not None and record.status.finished and run_id not in self.active():
                return record.status
            if time.monotonic() > deadline:
                raise TimeoutError(f"run '{run_id}' did not finish in {timeout_s:g} s")
            time.sleep(interval_s)
