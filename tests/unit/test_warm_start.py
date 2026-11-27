"""MIP start rounded from the LP relaxation (solve/warm_start.py, MATH_FORMULATION S-WARM)."""

from pathlib import Path

import pytest

from milp_energy.catalog import load_catalog
from milp_energy.domain import Scenario, TimeSeriesTable
from milp_energy.results import assert_energy_balance
from milp_energy.solve import RawResults, solve_scenario
from milp_energy.solve.warm_start import RELAXATION_LOG_FILE
from tests.reference_cases.helpers import scenario

pytestmark = pytest.mark.solver


def _solve(
    scn: Scenario, table: TimeSeriesTable, warm_start: bool, out: Path | None = None
) -> RawResults:
    solver = scn.solver.model_copy(update={"warm_start": warm_start, "mip_gap": 0.0})
    return solve_scenario(
        scn.model_copy(update={"solver": solver}), load_catalog(), table, output_dir=out
    )


def test_warm_start_does_not_change_the_optimum(
    district_scenario: Scenario, table: TimeSeriesTable, tmp_path: Path
) -> None:
    """Same optimum with and without the MIP start (gap 0); details recorded for the manifest."""
    warm = _solve(district_scenario, table, True, tmp_path / "warm")
    cold = _solve(district_scenario, table, False)
    assert warm.objective == pytest.approx(cold.objective, rel=1e-6)
    assert_energy_balance(warm)
    details = warm.solver_details
    assert details["warm_start"] is True
    assert details["start_binaries"] >= 48  # at least the HP on/off status per hour
    assert details["relaxation_bound"] <= warm.objective + 1e-6
    assert (tmp_path / "warm" / RELAXATION_LOG_FILE).is_file()
    assert cold.solver_details == {}


def test_no_relaxation_without_on_off_binaries() -> None:
    """A pure LP (no on/off flows) is solved directly."""
    scn = scenario(
        periods=4,
        buses=[("el", "electricity")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 10.0},
            {"id": "load", "type": "demand", "bus": "el", "profile": 1.0},
        ],
    )
    raw = solve_scenario(scn, load_catalog(), None)
    assert raw.objective == pytest.approx(40.0)
    assert raw.solver_details == {}
