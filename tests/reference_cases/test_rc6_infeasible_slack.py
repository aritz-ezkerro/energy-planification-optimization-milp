"""RC-6: demand above grid capacity -> slack diagnosis or error. VALIDATION_PLAN §3."""

from typing import Any

import numpy as np
import pytest

from milp_energy.errors import InfeasibleModelError
from milp_energy.solve import solve_scenario
from tests.reference_cases.helpers import CATALOG, flow, scenario, solve, table

HOURS = 48
PEAK_HOURS = np.arange(10, 20)
PENALTY = 1e5


def _case(slack: dict[str, Any]) -> tuple[Any, Any]:
    demand = np.ones(HOURS)
    demand[PEAK_HOURS] = 6.0
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 100.0, "max_power": 5.0},
            {"id": "load", "type": "demand", "bus": "el", "profile": "ts:load"},
        ],
        slack=slack,
        timeseries=True,
    )
    return scn, table({"load": (demand, "MW")})


@pytest.mark.solver
def test_rc6_slack_locates_the_shortage() -> None:
    """Shortage of exactly 1 MW in the 10 peak hours; cost includes 10 MWh * penalty."""
    scn, ts = _case({"enabled": True, "penalty": PENALTY})
    raw = solve(scn, ts)
    shortage = flow(raw, "_slack_shortage__el->el")
    expected = np.zeros(HOURS)
    expected[PEAK_HOURS] = 1.0
    assert shortage == pytest.approx(expected, abs=1e-9)
    assert raw.slack_used
    grid_energy = (HOURS - 10) * 1.0 + 10 * 5.0
    assert raw.objective == pytest.approx(grid_energy * 100.0 + 10 * PENALTY, rel=1e-9)


@pytest.mark.solver
def test_rc6_auto_retry_with_slack() -> None:
    scn, ts = _case({"enabled": False, "auto_retry": True})
    raw = solve_scenario(scn, CATALOG, ts)
    assert raw.retried_with_slack
    assert raw.slack_used


@pytest.mark.solver
def test_rc6_infeasible_without_slack() -> None:
    scn, ts = _case({"enabled": False, "auto_retry": False})
    with pytest.raises(InfeasibleModelError, match=r"enable solver\.slack"):
        solve_scenario(scn, CATALOG, ts)
