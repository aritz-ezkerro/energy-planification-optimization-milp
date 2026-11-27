"""RC-4: heat pump vs gas boiler, price-driven and CO2-cap-driven. VALIDATION_PLAN §3."""

from typing import Any

import pytest

from milp_energy.results import emissions
from tests.reference_cases.helpers import flow, scenario, solve

HOURS = 48
COP = 3.0
ETA_BOILER = 0.9


def _case(
    gas_price: float, *, ef_el: float = 0.0, ef_gas: float = 0.0, cap: float | None = None
) -> Any:
    components = [
        {
            "id": "grid",
            "type": "grid_import",
            "bus": "el",
            "price": 100.0,
            "emission_factor": ef_el,
        },
        {
            "id": "gas_supply",
            "type": "commodity",
            "bus": "gas",
            "price": gas_price,
            "emission_factor": ef_gas,
        },
        {
            "id": "hp",
            "type": "heat_pump",
            "input": "el",
            "output": "heat",
            "technology": "heat_pump_air_water",
            "cop": COP,
            "capacity": {"existing": 1.0},
        },
        {
            "id": "boiler",
            "type": "boiler",
            "input": "gas",
            "output": "heat",
            "technology": "gas_boiler",
            "capacity": {"existing": 1.0},
            "overrides": {"efficiency": ETA_BOILER},
        },
        {"id": "load", "type": "demand", "bus": "heat", "profile": 1.0},
    ]
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity"), ("gas", "natural_gas"), ("heat", "heat_lt")],
        components=components,
        co2_cap=cap,
    )
    return solve(scn)


@pytest.mark.solver
def test_rc4_heat_pump_wins_on_price() -> None:
    """HP heat costs 100/3 = 33.3 EUR/MWh < boiler 40/0.9 = 44.4 -> all heat from HP."""
    raw = _case(40.0)
    assert raw.objective == pytest.approx(HOURS * 100.0 / COP, rel=1e-9)
    assert flow(raw, "hp->heat").sum() == pytest.approx(HOURS)
    assert flow(raw, "el->hp").sum() == pytest.approx(HOURS / COP)  # C-CONV


@pytest.mark.solver
def test_rc4_boiler_wins_with_cheap_gas() -> None:
    """Boiler heat 25/0.9 = 27.8 EUR/MWh < 33.3 -> all heat from the boiler."""
    raw = _case(25.0)
    assert raw.objective == pytest.approx(HOURS * 25.0 / ETA_BOILER, rel=1e-9)
    assert flow(raw, "boiler->heat").sum() == pytest.approx(HOURS)


@pytest.mark.solver
def test_rc4_co2_cap_forces_mix() -> None:
    """Cheap gas but a CO2 cap. Emissions per MWh heat: HP 0.4/3, boiler 0.2/0.9.

    Effective cap over 48 h = 8 t (annual 8*8760/48 t prorated by 48/8760, MATH §4).
    6.4 + x*(0.2/0.9 - 0.4/3) <= 8  ->  boiler heat x = 18 MWh, HP 30 MWh.
    Cost = 18*25/0.9 + 30*100/3 = 500 + 1000 = 1500 EUR.
    """
    raw = _case(25.0, ef_el=0.4, ef_gas=0.2, cap=8.0 * 8760 / HOURS)
    assert raw.co2_cap == pytest.approx(8.0)
    assert emissions(raw) == pytest.approx(8.0, rel=1e-7)
    assert flow(raw, "boiler->heat").sum() == pytest.approx(18.0, rel=1e-7)
    assert raw.objective == pytest.approx(1500.0, rel=1e-7)
