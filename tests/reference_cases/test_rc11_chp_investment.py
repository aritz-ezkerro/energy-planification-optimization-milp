"""RC-11: CHP with non-convex investment, minimum load and start-ups. VALIDATION_PLAN §3."""

import pytest

from tests.reference_cases.helpers import UNIT_ANNUITY, flow, scenario, solve

HOURS = 48
W = HOURS / 8760  # W-PRORATE
ETA_EL, ETA_TH, ETA_BOILER = 0.38, 0.47, 0.9
GAS, GRID = 20.0, 200.0
CAPEX = 100_000.0  # EUR/MW
STARTUP = 50.0
HEAT = ETA_TH / ETA_EL  # MW, exactly the heat of 1 MW_el of CHP
GAS_CHP = HOURS * GAS / ETA_EL  # 2526.315... EUR for 1 MW_el during 48 h
NO_CHP = HOURS * (GRID + HEAT * GAS / ETA_BOILER)  # 9600 + 1319.30 EUR


def _case(fixed_cost: float) -> tuple[float, bool, float]:
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity"), ("gas", "natural_gas"), ("heat", "heat_lt")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": GRID},
            {"id": "gas_supply", "type": "commodity", "bus": "gas", "price": GAS},
            {
                "id": "chp",
                "type": "chp",
                "input": "gas",
                "output_el": "el",
                "output_heat": "heat",
                "technology": "chp_gas_engine",
                "capacity": {"invest": True, "max": 3.0, "fixed_cost": fixed_cost},
                "operation": {"nonconvex": True, "min_load": 0.4, "startup_cost": STARTUP},
                "overrides": {
                    "efficiency_el": ETA_EL,
                    "efficiency_th": ETA_TH,
                    "vom": "0 EUR/MWh",
                    "capex": f"{CAPEX} EUR/MW",
                    **UNIT_ANNUITY,
                },
            },
            {
                "id": "boiler",
                "type": "boiler",
                "input": "gas",
                "output": "heat",
                "technology": "gas_boiler",
                "capacity": {"existing": 5.0},
                "overrides": {"efficiency": ETA_BOILER, "vom": "0 EUR/MWh"},
            },
            {"id": "load_el", "type": "demand", "bus": "el", "profile": 1.0},
            {"id": "load_heat", "type": "demand", "bus": "heat", "profile": HEAT},
        ],
    )
    raw = solve(scn)
    assert raw.objective is not None
    inv = raw.investments.loc["chp"]
    if bool(inv["installed"]):
        assert flow(raw, "chp->el") == pytest.approx([1.0] * HOURS, rel=1e-9)
        assert flow(raw, "chp->heat") == pytest.approx([HEAT] * HOURS, rel=1e-9)
    return float(inv["new"]), bool(inv["installed"]), raw.objective


@pytest.mark.solver
def test_rc11_chp_built() -> None:
    """Each MWh_el from the CHP saves 200 (grid) + 27.49 (boiler gas) and costs 52.63 (gas).

    1 MW is enough: more capacity would only produce heat that cannot be dumped. Cost =
    gas 2526.32 + (100 000 * 1 MW + 50 000) * w + 1 start-up (off before t = 0) * 50.
    """
    capacity, installed, cost = _case(fixed_cost=50_000.0)
    assert installed
    assert capacity == pytest.approx(1.0, abs=1e-6)
    assert cost == pytest.approx(GAS_CHP + (CAPEX + 50_000.0) * W + STARTUP, rel=1e-9)


@pytest.mark.solver
def test_rc11_chp_not_built_when_fixed_cost_too_high() -> None:
    """Savings of 1 MW over 48 h = 10 919.30 - 2526.32 - 547.95 - 50 = 7795 EUR < 2e6 * w."""
    capacity, installed, cost = _case(fixed_cost=2_000_000.0)
    assert not installed
    assert capacity == pytest.approx(0.0, abs=1e-6)
    assert cost == pytest.approx(NO_CHP, rel=1e-9)
