"""KPIs K-* and cost breakdown on small cases with analytic values (MATH_FORMULATION §7)."""

import numpy as np
import pytest

from milp_energy.catalog import load_catalog
from milp_energy.domain import Scenario, TimeSeriesTable
from milp_energy.results import compute_kpis, cost_table, levelised_costs, total_cost
from milp_energy.solve import RawResults, solve_scenario
from tests.reference_cases.helpers import UNIT_ANNUITY, scenario, solve
from tests.reference_cases.helpers import table as make_series

HOURS = 48
W = HOURS / 8760

pytestmark = pytest.mark.solver


def _hp_case() -> tuple[Scenario, RawResults]:
    """Grid 100 EUR/MWh -> HP (COP 3, existing 1 MW, no O&M) -> 1 MW heat demand."""
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity"), ("heat", "heat_lt")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 100.0},
            {
                "id": "hp",
                "type": "heat_pump",
                "input": "el",
                "output": "heat",
                "technology": "heat_pump_air_water",
                "cop": 3.0,
                "capacity": {"existing": 1.0},
                "overrides": {"vom": "0 EUR/MWh", "fom": "0 1/a"},
            },
            {"id": "load", "type": "demand", "bus": "heat", "profile": 1.0},
        ],
    )
    return scn, solve(scn)


def test_lcoh_of_heat_pump_and_lcoe() -> None:
    """LCOE = 100 EUR/MWh (all electricity feeds the HP); LCOH = 100 / COP = 33.33 EUR/MWh."""
    scn, raw = _hp_case()
    kpis = compute_kpis(raw, scn)
    assert kpis["K-LCOE"] == pytest.approx(100.0, rel=1e-9)
    assert kpis["K-LCOH"] == pytest.approx(100.0 / 3.0, rel=1e-9)
    assert kpis["K-SS"] == pytest.approx(0.0, abs=1e-12)  # everything imported
    assert kpis["K-SC"] is None  # no local generation
    assert kpis["K-COST"]["total_EUR"] == pytest.approx(HOURS * 100.0 / 3.0, rel=1e-9)
    assert kpis["K-FLH"]["hp->heat"] == pytest.approx(8760.0, rel=1e-9)


def test_pv_curtailment_self_consumption_and_flh() -> None:
    """3 MW PV with CF 0.5 in even hours, 1 MW demand, no export.

    Available 1.5 MW, used 1 MW in 24 h -> curtailment 12 MWh; K-SC = 1; K-SS = 1 - 24/48;
    FLH = 24 MWh / 3 MW / w.
    """
    cf = np.where(np.arange(HOURS) % 2 == 0, 0.5, 0.0)
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 100.0},
            {
                "id": "pv",
                "type": "renewable",
                "bus": "el",
                "technology": "pv_rooftop",
                "profile": "ts:cf",
                "capacity": {"existing": 3.0},
                "overrides": {"vom": "0 EUR/MWh", "fom": "0 1/a"},
            },
            {"id": "load", "type": "demand", "bus": "el", "profile": 1.0},
        ],
        timeseries=True,
    )
    raw = solve(scn, make_series({"cf": (cf, "-")}))
    kpis = compute_kpis(raw, scn)
    assert kpis["K-CURT"]["by_flow_MWh"]["pv->el"] == pytest.approx(12.0, rel=1e-9)
    assert kpis["K-SC"] == pytest.approx(1.0, rel=1e-9)
    assert kpis["K-SS"] == pytest.approx(0.5, rel=1e-9)
    assert kpis["K-FLH"]["pv->el"] == pytest.approx(24.0 / 3.0 / W, rel=1e-9)


def test_cost_table_matches_objective_and_fom_existing() -> None:
    """capex/fom of new capacity + var + co2 = objective; O-FOM-EX is added on top (K-COST).

    New PV would save 0.5 MWh/h * 48 h * (10 + 10 CO2) = 480 EUR/MW < 100 000 * w = 548 EUR/MW.
    """
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity")],
        co2_price=50.0,
        components=[
            {
                "id": "grid",
                "type": "grid_import",
                "bus": "el",
                "price": 10.0,
                "emission_factor": 0.2,
            },
            {
                "id": "pv",
                "type": "renewable",
                "bus": "el",
                "technology": "pv_rooftop",
                "profile": 0.5,
                "capacity": {"existing": 1.0, "invest": True, "max": 2.0},
                "overrides": {
                    "capex": "100000 EUR/MW",
                    "fom": "0.1 1/a",
                    "vom": "0 EUR/MWh",
                    **{k: v for k, v in UNIT_ANNUITY.items() if k != "fom"},
                },
            },
            {"id": "load", "type": "demand", "bus": "el", "profile": 1.0},
        ],
    )
    raw = solve(scn)
    costs = cost_table(raw)
    in_objective = costs["value_EUR"].sum() - raw.fixed_om_existing["pv"]
    assert in_objective == pytest.approx(raw.objective, rel=1e-9)
    # O-FOM-EX = fom * capex * existing * w = 0.1 * 100 000 * 1 * w
    assert raw.fixed_om_existing["pv"] == pytest.approx(10_000.0 * W, rel=1e-12)
    by = costs.groupby("cost_type")["value_EUR"].sum()
    # CO2 = 50 EUR/t * 0.2 t/MWh * grid energy
    grid_energy = float(raw.flows["grid->el"].sum())
    assert by["co2"] == pytest.approx(50.0 * 0.2 * grid_energy, rel=1e-9)
    assert by["var"] == pytest.approx(10.0 * grid_energy, rel=1e-9)
    assert grid_energy == pytest.approx(HOURS * 0.5, rel=1e-9)  # PV not expanded
    assert total_cost(costs) == pytest.approx(raw.objective + 10_000.0 * W, rel=1e-9)


def test_levelised_costs_recover_total_cost(
    district_scenario: Scenario, table: TimeSeriesTable
) -> None:
    """Energy method identity: sum_b lambda_b * demand_b = K-COST (district, 48 h)."""
    raw = solve_scenario(district_scenario, load_catalog(), table)
    costs = cost_table(raw)
    lco = levelised_costs(raw, costs)
    kpis = compute_kpis(raw, district_scenario, costs)
    recovered = sum(lco[b] * d for b, d in kpis["demand_by_bus_MWh"].items() if d > 0)
    assert recovered == pytest.approx(total_cost(costs), rel=1e-6)
    assert kpis["K-SLACK"]["total_MWh"] == 0
