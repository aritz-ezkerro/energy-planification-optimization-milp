"""RC-8: CHP with two coupled outputs. VALIDATION_PLAN §3."""

import pytest

from tests.reference_cases.helpers import flow, scenario, solve

HOURS = 48
ETA_EL, ETA_TH = 0.38, 0.47
GAS_PRICE = 20.0


@pytest.mark.solver
def test_rc8_chp_outputs_are_coupled() -> None:
    """The CHP is the only heat source and heat cannot be dumped (no excess sink but slack).

    Heat demand = ETA_TH/ETA_EL MW forces el output = 1 MW exactly (C-CONV on both outputs):
    gas = 1/0.38 MW, heat = 0.47/0.38 MW. Electricity demand 1 MW is fully covered by the CHP
    (grid at 200 EUR/MWh is not used). Cost = 48 h * 20 EUR/MWh / 0.38 = 2526.315... EUR.
    """
    heat_demand = ETA_TH / ETA_EL
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity"), ("gas", "natural_gas"), ("heat", "heat_lt")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 200.0},
            {"id": "gas_supply", "type": "commodity", "bus": "gas", "price": GAS_PRICE},
            {
                "id": "chp",
                "type": "chp",
                "input": "gas",
                "output_el": "el",
                "output_heat": "heat",
                "technology": "chp_gas_engine",
                "capacity": {"existing": 2.0},
                "overrides": {"efficiency_el": ETA_EL, "efficiency_th": ETA_TH, "vom": "0 EUR/MWh"},
            },
            {"id": "load_el", "type": "demand", "bus": "el", "profile": 1.0},
            {"id": "load_heat", "type": "demand", "bus": "heat", "profile": heat_demand},
        ],
    )
    raw = solve(scn)
    assert flow(raw, "chp->el") == pytest.approx([1.0] * HOURS, rel=1e-9)
    assert flow(raw, "gas->chp") == pytest.approx([1.0 / ETA_EL] * HOURS, rel=1e-9)
    assert flow(raw, "chp->heat") == pytest.approx([heat_demand] * HOURS, rel=1e-9)
    assert flow(raw, "grid->el").sum() == pytest.approx(0.0, abs=1e-9)
    assert raw.objective == pytest.approx(HOURS * GAS_PRICE / ETA_EL, rel=1e-9)
