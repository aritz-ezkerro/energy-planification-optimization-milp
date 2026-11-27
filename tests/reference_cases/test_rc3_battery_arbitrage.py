"""RC-3: battery arbitrage over 48 h with two alternating prices. VALIDATION_PLAN §3."""

import numpy as np
import pytest

from tests.reference_cases.helpers import flow, scenario, solve, table

HOURS = 48
LOW, HIGH = 20.0, 200.0
ETA = 0.9


@pytest.mark.solver
def test_rc3_battery_arbitrage() -> None:
    """Blocks of 12 h: cheap (20), expensive (200), cheap, expensive.

    1 MWh battery, eta_c = eta_d = 0.9, no self-discharge, min SOC 0, C-rate 1 1/h.
    Each cheap->expensive pair is one full cycle: buy 1/0.9 MWh at 20 and sell 0.9 MWh at 200.
    Profit per cycle = 200*0.9 - 20/0.9 = 157.777...; two cycles -> cost = -315.555... EUR.
    Annual capex terms are irrelevant: the battery is existing (no investment).
    """
    price = np.where((np.arange(HOURS) // 12) % 2 == 0, LOW, HIGH)
    battery = {
        "id": "battery",
        "type": "storage",
        "bus": "el",
        "technology": "li_ion",
        "capacity": {"existing_energy": 1.0},
        "overrides": {
            "efficiency_charge": ETA,
            "efficiency_discharge": ETA,
            "self_discharge": "0 1/h",
            "c_rate_charge": "1 1/h",
            "c_rate_discharge": "1 1/h",
            "min_soc": 0.0,
        },
    }
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": "ts:price"},
            {"id": "export", "type": "grid_export", "bus": "el", "price": "ts:price"},
            battery,
        ],
        timeseries=True,
    )
    raw = solve(scn, table({"price": (price, "EUR/MWh")}))

    profit_per_cycle = HIGH * ETA - LOW / ETA
    assert raw.objective == pytest.approx(-2 * profit_per_cycle, rel=1e-9)
    charged = flow(raw, "el->battery").sum()
    discharged = flow(raw, "battery->el").sum()
    assert charged == pytest.approx(2 / ETA, rel=1e-9)
    assert discharged == pytest.approx(2 * ETA, rel=1e-9)
    # Never charges in expensive hours nor discharges in cheap hours.
    assert flow(raw, "el->battery")[price == HIGH].max() == pytest.approx(0.0, abs=1e-9)
    assert flow(raw, "battery->el")[price == LOW].max() == pytest.approx(0.0, abs=1e-9)
