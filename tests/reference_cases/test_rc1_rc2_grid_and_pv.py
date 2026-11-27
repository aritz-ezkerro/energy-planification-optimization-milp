"""RC-1 (grid only) and RC-2 (PV investment threshold). docs/VALIDATION_PLAN.md §3."""

import numpy as np
import pytest

from milp_energy.results import emissions
from tests.reference_cases.helpers import UNIT_ANNUITY, flow, scenario, solve, table

HOURS = 8760
PRICE = 100.0  # EUR/MWh
EF = 0.2  # t/MWh

GRID = {
    "id": "grid",
    "type": "grid_import",
    "bus": "el",
    "price": PRICE,
    "emission_factor": EF,
}
LOAD = {"id": "load", "type": "demand", "bus": "el", "profile": 1.0}


@pytest.mark.solver
def test_rc1_grid_only() -> None:
    """1 MW constant demand for 8760 h at 100 EUR/MWh and 0.2 t/MWh.

    Cost = 8760 h * 1 MW * 100 = 876 000 EUR; CO2 = 8760 * 0.2 = 1752 t.
    """
    raw = solve(scenario(periods=HOURS, buses=[("el", "electricity")], components=[GRID, LOAD]))
    assert raw.objective == pytest.approx(876_000.0, rel=1e-9)
    assert flow(raw, "grid->el") == pytest.approx(np.ones(HOURS))

    assert emissions(raw) == pytest.approx(1752.0, rel=1e-9)
    assert not raw.slack_used


def _pv_case(annual_cost: float) -> tuple[float, float]:
    """PV with CF 0.5 in even hours, 0 in odd hours; ep_costs = annual_cost EUR/MW/a.

    Savings per MW while 0.5*X <= 1 MW: 4380 h * 0.5 MWh * 100 EUR = 219 000 EUR/(MW a).
    Beyond X = 2 MW the extra energy is curtailed (no value) -> optimum is 0 or exactly 2 MW.
    """
    cf = np.where(np.arange(HOURS) % 2 == 0, 0.5, 0.0)
    pv = {
        "id": "pv",
        "type": "renewable",
        "bus": "el",
        "technology": "pv_rooftop",
        "profile": "ts:pv_cf",
        "curtailable": True,
        "capacity": {"invest": True, "max": 5.0},
        "overrides": {"capex": f"{annual_cost} EUR/MW", **UNIT_ANNUITY},
    }
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        components=[{**GRID, "emission_factor": 0.0}, LOAD, pv],
        timeseries=True,
    )
    raw = solve(scn, table({"pv_cf": (cf, "-")}))
    assert raw.objective is not None
    return float(raw.investments.loc["pv", "new"]), raw.objective


@pytest.mark.solver
@pytest.mark.slow
def test_rc2_pv_pays_off_below_threshold() -> None:
    capacity, cost = _pv_case(150_000.0)
    assert capacity == pytest.approx(2.0, abs=1e-6)
    # 2 MW * 150 000 + 4380 odd hours * 100 EUR = 300 000 + 438 000
    assert cost == pytest.approx(738_000.0, rel=1e-9)


@pytest.mark.solver
@pytest.mark.slow
def test_rc2_pv_not_built_above_threshold() -> None:
    capacity, cost = _pv_case(250_000.0)
    assert capacity == pytest.approx(0.0, abs=1e-6)
    assert cost == pytest.approx(876_000.0, rel=1e-9)
