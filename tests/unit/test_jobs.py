"""Run registry (runs.sqlite) and background job manager (child processes)."""

import sys
import threading
import time
from pathlib import Path

import pytest

from milp_energy import api
from milp_energy.jobs import JobManager, RunRegistry, RunStatus


def test_registry_create_update_list(tmp_path: Path) -> None:
    reg = RunRegistry.for_project(tmp_path)
    reg.create("a", "s.yaml")
    reg.create("b", "s.yaml", status=RunStatus.RUNNING, variant="v1")
    reg.update("a", status=RunStatus.SUCCEEDED, objective=12.5, mip_gap=0.0)
    a = reg.get("a")
    assert a is not None
    assert a.status is RunStatus.SUCCEEDED
    assert a.status.finished
    assert a.objective == 12.5
    assert reg.get("missing") is None
    assert {r.run_id for r in reg.list()} == {"a", "b"}
    assert [r.run_id for r in reg.list(status=RunStatus.RUNNING)] == ["b"]
    assert not RunStatus.RUNNING.finished
    with pytest.raises(KeyError, match="missing"):
        reg.update("missing", status=RunStatus.FAILED)
    with pytest.raises(ValueError, match="unknown run fields"):
        reg.update("a", colour="red")


def _manager(tmp_path: Path, script: str, **kwargs: float) -> tuple[JobManager, RunRegistry]:
    """A manager whose child runs ``script`` instead of the real CLI (fast, no solver)."""
    reg = RunRegistry.for_project(tmp_path)
    manager = JobManager(reg, **kwargs)  # type: ignore[arg-type]
    manager.command = lambda job: [sys.executable, "-c", script.format(run_id=job.run_id)]  # type: ignore[method-assign]
    return manager, reg


FINISH = (
    "from pathlib import Path; from milp_energy.jobs import RunRegistry, RunStatus; "
    "RunRegistry(Path(r'{db}')).update('{{run_id}}', status=RunStatus.SUCCEEDED)"
)


def test_manager_runs_child_that_updates_registry(tmp_path: Path) -> None:
    manager, reg = _manager(tmp_path, FINISH.format(db=tmp_path / "runs.sqlite"))
    reg.create("r1", "s.yaml")
    manager.submit("r1", tmp_path / "s.yaml", tmp_path / "results" / "r1")
    assert manager.wait("r1", timeout_s=60) is RunStatus.SUCCEEDED
    record = reg.get("r1")
    assert record is not None
    assert record.pid is not None
    assert (tmp_path / "results" / "r1" / "process.log").is_file()


def test_manager_marks_crashed_child_as_failed(tmp_path: Path) -> None:
    manager, reg = _manager(tmp_path, "import sys; sys.exit(7)")
    reg.create("r1", "s.yaml")
    manager.submit("r1", tmp_path / "s.yaml", tmp_path / "r1")
    assert manager.wait("r1", timeout_s=60) is RunStatus.FAILED
    record = reg.get("r1")
    assert record is not None
    assert "code 7" in (record.message or "")


def test_manager_timeout_cancel_and_queue(tmp_path: Path) -> None:
    sleep = "import time; time.sleep(60)"
    manager, reg = _manager(tmp_path, sleep, timeout_s=0.5)
    for run_id in ("r1", "r2", "r3"):
        reg.create(run_id, "s.yaml")
        manager.submit(run_id, tmp_path / "s.yaml", tmp_path / run_id)
    assert manager.active() == ["r1", "r2", "r3"]  # one running, two queued (max_parallel=1)
    assert manager.cancel("r3")  # cancelled while queued
    assert manager.wait("r1", timeout_s=60) is RunStatus.TIMEOUT
    assert manager.cancel("r2")  # r2 started after r1; cancel the running child
    assert reg.get("r2").status is RunStatus.CANCELLED  # type: ignore[union-attr]
    assert reg.get("r3").status is RunStatus.CANCELLED  # type: ignore[union-attr]
    assert not manager.cancel("r1")
    assert manager.active() == []


def test_background_polling_advances_the_queue(tmp_path: Path) -> None:
    """With start_polling nobody has to call poll(): the queued run starts and finishes."""
    manager, reg = _manager(tmp_path, FINISH.format(db=tmp_path / "runs.sqlite"))
    manager.start_polling(interval_s=0.05)
    manager.start_polling(interval_s=0.05)  # idempotent: one thread
    for run_id in ("r1", "r2"):
        reg.create(run_id, "s.yaml")
        manager.submit(run_id, tmp_path / "s.yaml", tmp_path / run_id)
    deadline = time.monotonic() + 60
    while manager.active() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert manager.active() == []
    assert all(reg.get(r).status is RunStatus.SUCCEEDED for r in ("r1", "r2"))  # type: ignore[union-attr]
    pollers = [t for t in threading.enumerate() if t.name == "milp-energy-jobs"]
    assert len(pollers) >= 1


@pytest.mark.solver
@pytest.mark.slow
def test_submit_run_with_real_child_process(project_scenario: Path) -> None:
    """The real path: api.submit_run -> python -m milp_energy.cli run --run-id."""
    root = project_scenario.parents[1]
    manager = api.job_manager(root)
    run_id = api.submit_run(project_scenario, manager)
    assert manager.wait(run_id, timeout_s=600) is RunStatus.SUCCEEDED
    assert (root / "results" / run_id / "kpis.json").is_file()
