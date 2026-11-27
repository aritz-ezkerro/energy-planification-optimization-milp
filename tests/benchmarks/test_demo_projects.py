"""Benchmarks on the demo projects (VALIDATION_PLAN §6; ROADMAP phase 3 DoD).

Run with ``uv run pytest -m benchmark``; excluded from the default run. Each run appends a line
to ``tests/benchmarks/benchmarks.csv`` (time and gap) to spot performance regressions.
"""

import csv
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from milp_energy import api
from milp_energy.jobs import RunStatus

HERE = Path(__file__).parent
PROJECTS = HERE.parents[1] / "projects"
LOG = HERE / "benchmarks.csv"
MAX_SECONDS = 600.0
MAX_GAP = 0.01

pytestmark = [pytest.mark.benchmark, pytest.mark.solver, pytest.mark.slow]


@pytest.mark.parametrize("project", ["demo_building", "demo_district"])
def test_demo_project_solves_within_budget(project: str, tmp_path: Path) -> None:
    """Copy of the demo (inputs only) solved end to end: < 10 min, gap <= 1 %, all files."""
    root = tmp_path / project
    created = api.create_project(root, template=project.removeprefix("demo_"))  # type: ignore[arg-type]
    started = time.perf_counter()
    summary = api.run_scenario(created[1])
    elapsed = time.perf_counter() - started
    with LOG.open("a", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow(
            [
                datetime.now(UTC).isoformat(timespec="seconds"),
                project,
                f"{elapsed:.1f}",
                summary.gap,
                summary.objective,
                summary.status,
            ]
        )
    assert summary.status is RunStatus.SUCCEEDED, summary.message
    assert summary.gap is not None
    assert summary.gap <= MAX_GAP
    assert elapsed < MAX_SECONDS
