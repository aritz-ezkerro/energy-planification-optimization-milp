"""RC-9: storage, non-convex investment, prorated annual costs (w < 1). VALIDATION_PLAN §3."""

import numpy as np
import pytest

from tests.reference_cases.helpers import UNIT_ANNUITY, scenario, solve, table

HOURS = 48
W = HOURS / 8760  # W-PRORATE
CHEAP, EXPENSIVE = 20.0, 200.0
ETA = 0.9
MAX_ENERGY = 5.0
CAPEX_ENERGY, CAPEX_POWER = 1000.0, 500.0
PROFIT_PER_MWH = 2 * (EXPENSIVE * ETA - CHEAP / ETA)  # two cycles in 48 h = 315.555... EUR


def _case(fixed_cost: float) -> tuple[float, bool, float]:
    price = np.where((np.arange(HOURS) // 12) % 2 == 0, CHEAP, EXPENSIVE)
    battery = {
        "id": "battery",
        "type": "storage",
        "bus": "el",
        "technology": "li_ion",
        "capacity": {"invest": True, "max_energy": MAX_ENERGY, "fixed_cost": fixed_cost},
        "overrides": {
            "efficiency_charge": ETA,
            "efficiency_discharge": ETA,
            "self_discharge": "0 1/h",
            "c_rate_charge": "1 1/h",
            "c_rate_discharge": "1 1/h",
            "min_soc": 0.0,
            "vom": "0 EUR/MWh",
            "capex_energy": f"{CAPEX_ENERGY} EUR/MWh",
            "capex_power": f"{CAPEX_POWER} EUR/MW",
            **UNIT_ANNUITY,
        },
    }
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        components=[
            {
                "id": "grid",
                "type": "grid_import",
                "bus": "el",
                "price": "ts:price",
                "max_power": 10.0,
            },
            {
                "id": "export",
                "type": "grid_export",
                "bus": "el",
                "price": "ts:price",
                "max_power": 10.0,
            },
            battery,
        ],
        timeseries=True,
    )
    raw = solve(scn, table({"price": (price, "EUR/MWh")}))
    assert raw.objective is not None
    inv = raw.investments.loc["battery"]
    return float(inv["new"]), bool(inv["installed"]), raw.objective


@pytest.mark.solver
def test_rc9_storage_built_with_fixed_cost() -> None:
    """Each MWh of content earns 315.56 EUR in 48 h and costs (1000 + 500 * c-rate) * w.

    Net value per MWh > 0, so the maximum 5 MWh is built. Objective =
    -5 * 315.56 + 5 * 1500 * w + 1000 * w = -1531.20 EUR (offset = fixed cost * w).
    """
    energy, installed, cost = _case(fixed_cost=1000.0)
    assert energy == pytest.approx(MAX_ENERGY, abs=1e-6)
    assert installed
    expected = (
        -MAX_ENERGY * PROFIT_PER_MWH + (MAX_ENERGY * (CAPEX_ENERGY + CAPEX_POWER) + 1000.0) * W
    )
    assert cost == pytest.approx(expected, rel=1e-9)


@pytest.mark.solver
def test_rc9_storage_not_built_when_fixed_cost_too_high() -> None:
    """Net value of 5 MWh = 5 * (315.56 - 1500 * w) = 1536.7 EUR < 400 000 * w = 2191.8 EUR.

    The binary keeps the storage out (objective 0); a convex model would build it.
    """
    energy, installed, cost = _case(fixed_cost=400_000.0)
    assert energy == pytest.approx(0.0, abs=1e-6)
    assert not installed
    assert cost == pytest.approx(0.0, abs=1e-6)
