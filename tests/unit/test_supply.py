"""K-REN, supply mix and the run overview (MATH_FORMULATION §7) on small analytic cases."""

import math

import numpy as np
import pandas as pd
import pytest

from milp_energy import defaults
from milp_energy.results import compute_kpis
from milp_energy.results.overview import build_overview
from milp_energy.results.supply import renewable_share, source_family
from tests.reference_cases.helpers import scenario, solve
from tests.reference_cases.helpers import table as make_series


@pytest.mark.parametrize(
    ("kind", "name", "family"),
    [
        ("renewable", "fv_cubierta", "solar"),
        ("renewable", "Minieólica", "wind"),
        ("renewable", "minihidraulica", "other_renewable"),
        ("commodity", "Biomasa", "biomass"),
        ("commodity", "Leña", "biomass"),
        ("commodity", "Biogás local", "biogas"),
        ("commodity", "HVO", "biofuel"),
        ("commodity", "Biodiésel", "biofuel"),
        ("commodity", "Gas natural", "natural_gas"),
        ("commodity", "red_gas", "natural_gas"),
        ("commodity", "Gasóleo A", "oil"),
        ("commodity", "Hidrógeno", "other_fuel"),
        ("grid_import", "red_compra", "grid"),
        ("boiler", "caldera_biomasa", None),
    ],
)
def test_source_family(kind: str, name: str, family: str | None) -> None:
    assert source_family(kind, name) == family


def test_grid_imports_are_partly_renewable() -> None:
    """Grid only: K-REN is the grid's own share (50.3 %); with as much PV, (1 + 0.503) / 2."""
    assert defaults.GRID_RENEWABLE_SHARE == 0.503
    assert renewable_share({"grid": 10.0}) == pytest.approx(0.503)
    assert renewable_share({"grid": 10.0, "solar": 10.0}) == pytest.approx(0.7515)


def test_renewable_share_without_supply_is_undefined() -> None:
    assert math.isnan(renewable_share({}))


@pytest.mark.solver
def test_renewable_share_of_pv_biomass_gas_and_grid() -> None:
    """48 h. Electricity: 1 MW demand, 2 MW PV available only in even hours (24 MWh used,
    24 MWh curtailed), grid in odd hours (24 MWh). Heat: 1 MW demand from a biomass boiler
    limited by its 0.5 MW output and a gas boiler for the rest, both with efficiency 0.8
    (biomass cheaper): 30 MWh of each fuel.

    K-REN = (24 PV + 30 biomass + 0.503 * 24 grid) / (24 + 30 + 24 grid + 30 gas)
    = 66.072 / 108.
    """
    hours = 48
    cf = np.where(np.arange(hours) % 2 == 0, 1.0, 0.0)
    free = {"vom": "0 EUR/MWh", "fom": "0 1/a"}

    def boiler(cid: str, fuel: str, capacity: float) -> dict[str, object]:
        return {
            "id": cid,
            "type": "boiler",
            "input": fuel,
            "output": "heat",
            "technology": "gas_boiler",
            "capacity": {"existing": capacity},
            "overrides": {**free, "efficiency": 0.8},
        }

    scn = scenario(
        periods=hours,
        buses=[
            ("el", "electricity"),
            ("heat", "heat_lt"),
            ("bio", "natural_gas"),
            ("ng", "natural_gas"),
        ],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 100.0},
            {
                "id": "pv",
                "type": "renewable",
                "bus": "el",
                "technology": "pv_rooftop",
                "profile": "ts:cf",
                "capacity": {"existing": 2.0},
                "overrides": free,
            },
            {"id": "biomasa", "type": "commodity", "bus": "bio", "price": 10.0},
            {"id": "gas_natural", "type": "commodity", "bus": "ng", "price": 50.0},
            boiler("caldera_bio", "bio", 0.5),
            boiler("caldera_gas", "ng", 1.0),
            {"id": "load_el", "type": "demand", "bus": "el", "profile": 1.0},
            {"id": "load_heat", "type": "demand", "bus": "heat", "profile": 1.0},
        ],
        timeseries=True,
    )
    raw = solve(scn, make_series({"cf": (cf, "-")}))
    kpis = compute_kpis(raw, scn)
    assert kpis["K-REN"] == pytest.approx(66.072 / 108, rel=1e-9)

    # the same figure, recomputed from the persisted tables (runs saved without K-REN)
    flows = pd.DataFrame(
        [
            {"t": t, "source": flow_id.partition("->")[0], "value_MW": value}
            for flow_id in raw.flows.columns
            for t, value in enumerate(raw.flows[flow_id])
        ]
    )
    capacities = pd.DataFrame(
        [
            {"component_id": "pv", "flow_id": "pv->el", "unit": "MW", "existing": 2.0,
             "new": 0.0, "total": 2.0},
            {"component_id": "grid", "flow_id": "grid->el", "unit": "MW", "existing": 5.0,
             "new": 0.0, "total": 5.0},
        ]
    )  # fmt: skip
    del kpis["K-REN"]
    overview = build_overview(
        kpis=kpis,
        flows=flows,
        capacities=capacities,
        scenario=scn.model_dump(mode="json"),
        technologies={"pv": {"name": "FV en cubierta"}},
        co2_cap_t=None,
    )
    assert overview.renewable_share == pytest.approx(66.072 / 108, rel=1e-9)
    w = hours / 8760
    energy = {s.key: s.energy_mwh * w for s in overview.sources}
    assert energy == pytest.approx(
        {"solar": 24.0, "biomass": 30.0, "grid": 24.0, "natural_gas": 30.0}
    )
    assert sum(s.share for s in overview.sources) == pytest.approx(1.0)
    fractions = {s.key: s.renewable_fraction for s in overview.sources}
    assert fractions == {"solar": 1.0, "biomass": 1.0, "grid": 0.503, "natural_gas": 0.0}
    (pv,) = overview.generators
    assert (pv.label, pv.carrier, pv.existing, pv.new) == ("FV en cubierta", "electricity", 2, 0)
    assert overview.grid_import_mw == 5.0
    assert overview.grid_export_mw is None
    assert overview.self_sufficiency == pytest.approx(0.5)
