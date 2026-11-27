"""RC-12: with the default slack settings, an expensive investment beats slack. VALIDATION_PLAN §3.

Regression test for the formulation review of phase 2 (B1): with slack enabled from the
first solve, covering a 1 MWh peak with slack (1e5 EUR) was cheaper than building 1 MW of
capacity (150 000 EUR/a), and the reported cost was below any physical solution.
"""

import numpy as np
import pytest

from milp_energy.solve import solve_scenario
from tests.reference_cases.helpers import CATALOG, UNIT_ANNUITY, scenario, solve, table

HOURS = 8760
PEAK_HOUR = 100
PRICE = 100.0
CAPEX = 150_000.0  # EUR/MW/a, above the default penalty of 1e5 EUR/MWh


def _case(slack: dict[str, object] | None) -> tuple[object, object]:
    demand = np.ones(HOURS)
    demand[PEAK_HOUR] = 2.0
    cf = np.zeros(HOURS)
    cf[PEAK_HOUR] = 1.0
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": PRICE, "max_power": 1.0},
            {
                "id": "peaker",
                "type": "renewable",
                "bus": "el",
                "technology": "pv_rooftop",
                "profile": "ts:cf",
                "capacity": {"invest": True, "max": 3.0},
                "overrides": {"capex": f"{CAPEX} EUR/MW", "vom": "0 EUR/MWh", **UNIT_ANNUITY},
            },
            {"id": "load", "type": "demand", "bus": "el", "profile": "ts:load"},
        ],
        slack=slack,
        timeseries=True,
    )
    return scn, table({"load": (demand, "MW"), "cf": (cf, "-")})


@pytest.mark.solver
@pytest.mark.slow
def test_rc12_default_settings_build_capacity() -> None:
    """Default: slack off (auto_retry only). The model is feasible, so 1 MW is built.

    Cost = 8760 h * 1 MW * 100 + 1 MW * 150 000 = 1 026 000 EUR, no slack.
    """
    scn, ts = _case(None)
    raw = solve(scn, ts)
    assert not raw.retried_with_slack
    assert not raw.slack_used
    assert float(raw.investments.loc["peaker", "new"]) == pytest.approx(1.0, abs=1e-6)
    assert raw.objective == pytest.approx(HOURS * PRICE + CAPEX, rel=1e-9)


@pytest.mark.solver
@pytest.mark.slow
def test_rc12_slack_enabled_documents_the_risk() -> None:
    """With slack forced on, slack (1e5) undercuts the investment (1.5e5): known, warned."""
    scn, ts = _case({"enabled": True})
    raw = solve_scenario(scn, CATALOG, ts)
    assert raw.slack_used
    assert raw.objective == pytest.approx(HOURS * PRICE + 1e5, rel=1e-9)
