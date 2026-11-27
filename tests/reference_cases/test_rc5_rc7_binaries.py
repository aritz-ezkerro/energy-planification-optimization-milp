"""RC-5 (minimum load, on/off) and RC-7 (non-convex investment). VALIDATION_PLAN §3."""

import numpy as np
import pytest

from tests.reference_cases.helpers import UNIT_ANNUITY, flow, scenario, solve, table

GAS_PRICE = 30.0


@pytest.mark.solver
def test_rc5_minimum_load_switches_unit_off() -> None:
    """Heat demand 0.2 MW (odd h) / 1 MW (even h) for 48 h.

    Boiler A: 1 MW, eta 0.9 (33.3 EUR/MWh_th), min load 0.5 -> cannot serve 0.2 MW.
    Boiler B: 1 MW, eta 0.5 (60 EUR/MWh_th), no minimum load.
    Even hours: A on at 1 MW. Odd hours: A off (u = 0), B supplies 0.2 MW.
    Cost = 24*1/0.9*30 + 24*0.2/0.5*30 = 800 + 288 = 1088 EUR.
    """
    hours = 48
    demand = np.where(np.arange(hours) % 2 == 0, 1.0, 0.2)
    boiler = {"type": "boiler", "input": "gas", "output": "heat", "technology": "gas_boiler"}
    scn = scenario(
        periods=hours,
        buses=[("gas", "natural_gas"), ("heat", "heat_lt")],
        components=[
            {"id": "gas_supply", "type": "commodity", "bus": "gas", "price": GAS_PRICE},
            {
                **boiler,
                "id": "a",
                "capacity": {"existing": 1.0},
                "operation": {"nonconvex": True, "min_load": 0.5},
                "overrides": {"efficiency": 0.9},
            },
            {**boiler, "id": "b", "capacity": {"existing": 1.0}, "overrides": {"efficiency": 0.5}},
            {"id": "load", "type": "demand", "bus": "heat", "profile": "ts:heat"},
        ],
        timeseries=True,
    )
    raw = solve(scn, table({"heat": (demand, "MW")}))
    assert raw.objective == pytest.approx(1088.0, rel=1e-9)
    status = raw.status_on["a->heat"].to_numpy()
    assert (status == (np.arange(hours) % 2 == 0)).all()
    assert flow(raw, "b->heat") == pytest.approx(np.where(demand < 0.5, 0.2, 0.0), abs=1e-9)


HOURS = 8760
PV_ANNUAL = 150_000.0  # EUR/(MW a); savings 219 000 EUR/(MW a) up to 2 MW (see RC-2)


def _pv_nonconvex(min_size: float, fixed_cost: float) -> tuple[float, bool, float]:
    cf = np.where(np.arange(HOURS) % 2 == 0, 0.5, 0.0)
    pv = {
        "id": "pv",
        "type": "renewable",
        "bus": "el",
        "technology": "pv_rooftop",
        "profile": "ts:pv_cf",
        "capacity": {
            "invest": True,
            "max": 5.0,
            "min": min_size or None,
            "fixed_cost": fixed_cost or None,
        },
        "overrides": {"capex": f"{PV_ANNUAL} EUR/MW", **UNIT_ANNUITY},
    }
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 100.0},
            {"id": "load", "type": "demand", "bus": "el", "profile": 1.0},
            pv,
        ],
        timeseries=True,
    )
    raw = solve(scn, table({"pv_cf": (cf, "-")}))
    assert raw.objective is not None
    inv = raw.investments.loc["pv"]
    return float(inv["new"]), bool(inv["installed"]), raw.objective


@pytest.mark.solver
@pytest.mark.slow
def test_rc7_fixed_cost_still_worth_it() -> None:
    """Install 2 MW: 2*150 000 + F + 438 000 = 838 000 < 876 000 with F = 100 000."""
    new, installed, cost = _pv_nonconvex(min_size=0.0, fixed_cost=100_000.0)
    assert installed
    assert new == pytest.approx(2.0, abs=1e-6)
    assert cost == pytest.approx(838_000.0, rel=1e-9)


@pytest.mark.solver
@pytest.mark.slow
def test_rc7_fixed_cost_too_high() -> None:
    """With F = 200 000: 2*150 000 + 200 000 + 438 000 = 938 000 > 876 000 -> do not build."""
    new, installed, cost = _pv_nonconvex(min_size=0.0, fixed_cost=200_000.0)
    assert not installed
    assert new == pytest.approx(0.0, abs=1e-6)
    assert cost == pytest.approx(876_000.0, rel=1e-9)


@pytest.mark.solver
@pytest.mark.slow
def test_rc7_minimum_size_prevents_build() -> None:
    """Minimum size 3 MW: 3*150 000 + 438 000 = 888 000 > 876 000 -> 0 MW (an LP would pick 2)."""
    new, installed, cost = _pv_nonconvex(min_size=3.0, fixed_cost=0.0)
    assert not installed
    assert new == pytest.approx(0.0, abs=1e-6)
    assert cost == pytest.approx(876_000.0, rel=1e-9)
