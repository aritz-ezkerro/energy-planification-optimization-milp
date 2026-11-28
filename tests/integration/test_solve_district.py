"""End-to-end: the 48 h district fixture (MILP with investments, storages and on/off)."""

from pathlib import Path

import numpy as np
import pytest

from milp_energy.catalog import load_catalog
from milp_energy.domain import Scenario, TimeSeriesTable
from milp_energy.errors import EnergyBalanceError
from milp_energy.results import assert_energy_balance, objective_terms, run_checks
from milp_energy.solve import LOG_FILE, LP_FILE, RawResults, SolveStatus, solve_scenario

pytestmark = pytest.mark.solver


@pytest.fixture
def solved(
    district_scenario: Scenario, table: TimeSeriesTable, tmp_path: Path
) -> tuple[RawResults, Path]:
    raw = solve_scenario(district_scenario, load_catalog(), table, output_dir=tmp_path / "run")
    return raw, tmp_path / "run"


def test_district_solves_and_passes_all_checks(solved: tuple[RawResults, Path]) -> None:
    raw, out = solved
    assert raw.status is SolveStatus.OPTIMAL
    assert raw.gap is not None
    assert raw.gap <= 0.01
    assert not raw.slack_used
    results = assert_energy_balance(raw)
    assert {r.check_id for r in results} == {
        "V-BAL",
        "V-STO",
        "V-CYC",
        "V-CAP",
        "V-CONV",
        "V-FIX",
        "V-OBJ",
        "V-CO2",
        "V-BUDGET",
        "V-SS",
        "V-SLACK",
    }
    assert all(r.ok for r in results)
    assert (out / LP_FILE).stat().st_size > 0
    assert (out / LOG_FILE).stat().st_size > 0


def test_raw_results_structure(solved: tuple[RawResults, Path]) -> None:
    raw, _ = solved
    assert raw.flows.shape[0] == 48
    assert raw.storage_content.shape[0] == 49  # time points 0..N
    assert set(raw.storages.index) == {"battery", "tes"}
    assert {"pv", "hp", "chiller", "battery", "tes"} <= set(raw.investments.index)
    pv = raw.investments.loc["pv"]
    assert pv["total"] == pytest.approx(pv["new"] + 0.2)
    assert "hp->heat" in raw.status_on.columns
    assert set(np.unique(raw.status_on.to_numpy())) <= {0, 1}
    terms = objective_terms(raw)
    assert terms["slack"] == pytest.approx(0.0)
    assert terms["total"] == pytest.approx(raw.objective)


def test_hp_respects_minimum_load(solved: tuple[RawResults, Path]) -> None:
    raw, _ = solved
    heat = raw.flows["hp->heat"].to_numpy()
    on = raw.status_on["hp->heat"].to_numpy()
    capacity = float(raw.investments.loc["hp", "total"])
    assert np.all(heat[on == 0] <= 1e-9)
    assert np.all(heat[on == 1] >= 0.3 * capacity - 1e-6)


def test_checks_detect_tampered_results(solved: tuple[RawResults, Path]) -> None:
    raw, _ = solved
    raw.flows.loc[5, "grid_import->el"] += 0.5  # break the balance and the objective
    failed = {r.check_id for r in run_checks(raw) if not r.ok}
    assert {"V-BAL", "V-OBJ"} <= failed
    with pytest.raises(EnergyBalanceError, match="V-BAL"):
        assert_energy_balance(raw)


def test_storage_tampering_detected(solved: tuple[RawResults, Path]) -> None:
    raw, _ = solved
    raw.storage_content.loc[10, "tes"] += 1.0
    failed = {(r.check_id, r.detail) for r in run_checks(raw) if not r.ok}
    assert ("V-STO", "tes") in failed


def test_conversion_and_profile_tampering_detected(solved: tuple[RawResults, Path]) -> None:
    raw, _ = solved
    raw.flows.loc[3, "hp->heat"] *= 1.1
    raw.flows.loc[7, "el->demand_el"] += 0.2
    failed = {(r.check_id, r.detail) for r in run_checks(raw) if not r.ok}
    assert ("V-CONV", "hp->heat") in failed
    assert ("V-FIX", "el->demand_el") in failed


def test_co2_cap_violation_detected(solved: tuple[RawResults, Path]) -> None:
    raw, _ = solved
    raw.co2_cap = 1.0
    failed = {r.check_id for r in run_checks(raw) if not r.ok}
    assert "V-CO2" in failed
