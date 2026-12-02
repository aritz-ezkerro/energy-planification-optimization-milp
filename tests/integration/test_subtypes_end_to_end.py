"""End to end: a building type split into two subtypes, solved with all V-* checks (ADR 0013).

One type of 10 single-family buildings with a heat consumption, split 6/4 into two subtypes
heated by the gas boiler of the project catalogue and fed by a natural-gas commodity, plus an
investable heat pump added to ONE subtype through the real Diseño path. 48 h, ``mip_gap = 0``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from milp_energy import api
from milp_energy import workspace as ws
from milp_energy.io import load_bundle
from milp_energy.results import assert_energy_balance
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios import subtypes as st
from milp_energy.solve import RawResults, solve_scenario
from milp_energy.validation import validate_bundle

PERIODS = 48
UNITS = 10
ANNUAL_HEAT_MWH = 8.0  # per building
ENTITY = "unifamiliar"
SUBTYPES = {"gas_natural": 6, "gasoleo": 4}
HEAT_PROFILE = "unifamiliar_calefaccion"


def _spec(fuel_bus: str) -> dict[str, Any]:
    return {
        "entities": [
            {
                "id": ENTITY,
                "name": "Unifamiliar",
                "sector": "domestico",
                "building_type": "unifamiliar",
                "units": UNITS,
                "consumptions": [
                    {
                        "id": "electricidad",
                        "name": "Electricidad",
                        "carrier": "electricity",
                        "annual": "3 MWh",
                        "profile": "unifamiliar_electricidad",
                    },
                    {
                        "id": "calefaccion",
                        "name": "Calefacción",
                        "carrier": "heat_lt",
                        "annual": f"{ANNUAL_HEAT_MWH} MWh",
                        "profile": HEAT_PROFILE,
                    },
                ],
                "subtypes": [
                    {
                        "id": "gas_natural",
                        "name": "Gas natural",
                        "units": SUBTYPES["gas_natural"],
                        "heating": "gas_boiler",
                        "fuel_bus": fuel_bus,
                    },
                    {
                        "id": "gasoleo",
                        "name": "Gasóleo",
                        "units": SUBTYPES["gasoleo"],
                        "heating": "gas_boiler",
                        "fuel_bus": fuel_bus,
                    },
                ],
            }
        ]
    }


def _project(tmp_path: Path) -> tuple[Path, str]:
    """Blank project, 48 h; gas supply, consumptions with subtypes, grid and a heat pump in
    the ``gasoleo`` subtype. Returns the scenario file and the heat pump id."""
    root = api.create_blank_project(tmp_path, name="Subtipos E2E", lifetime_years=20)
    scenario = api.scenario_file(root, "actual")
    diagram, gas_bus = dg.add_block(api.load_diagram(scenario), "bus_gas")
    diagram, gas = dg.add_block(diagram, "grid_gas")
    diagram = dg.connect(diagram, gas, gas_bus)
    assert api.save_diagram(scenario, diagram)[0]
    # the real save path: flatten, split demands and series, managed boilers
    assert api.apply_consumptions(scenario, _spec(gas_bus)) == []

    diagram = api.load_diagram(scenario)
    diagram, grid = dg.add_block(diagram, "grid_el")
    diagram = dg.update_block(
        diagram,
        grid,
        {
            **diagram.block(grid).data,
            "price": "60 EUR/MWh",
            "emission_factor": "0.25 t/MWh",
            "max_power": "10 MW",
        },
    )
    diagram = dg.connect(diagram, grid, "bus_electricidad")
    diagram, heat_pump = api.add_cell_block(
        scenario,
        diagram,
        ENTITY,
        "heat_pump",
        {"input": "bus_electricidad"},
        subtype_id="gasoleo",
    )
    # explicit COP: no ambient temperature series needed (P-COP not under test here)
    diagram = dg.update_block(diagram, heat_pump, {**diagram.block(heat_pump).data, "cop": 3.0})
    ok, report = api.save_diagram(scenario, diagram)
    assert ok, report.errors

    raw = api.load_scenario_raw(scenario)
    raw["time"] = {**raw["time"], "periods": PERIODS}
    raw["solver"] = {**raw["solver"], "mip_gap": 0.0}
    ok, problems = api.save_scenario_raw(scenario, raw)
    assert ok, problems
    assert api.apply_consumptions(scenario, _spec(gas_bus)) == []  # series cut to the horizon
    api.set_unconstrained(root, "actual", on=True)
    return scenario, heat_pump


def _solve(scenario: Path) -> RawResults:
    """Validate (error-free), solve and run every post-solve V-* check."""
    bundle = load_bundle(scenario)
    assert bundle.scenario.time.periods == PERIODS
    assert bundle.scenario.solver.mip_gap == 0.0
    report = validate_bundle(bundle)
    assert report.errors == [], report.errors
    raw = solve_scenario(bundle.scenario, bundle.catalog, bundle.timeseries)
    assert_energy_balance(raw)  # V-*: balance, capacity, objective, CO2...
    return raw


def _mw(text: Any) -> float:
    value = str(text)
    assert value.endswith(" MW"), value
    return float(value.removesuffix(" MW"))


@pytest.mark.solver
def test_two_subtypes_solve_with_their_own_heat_bus_and_existing_boiler(tmp_path: Path) -> None:
    scenario, heat_pump = _project(tmp_path)
    components = {c["id"]: c for c in api.load_scenario_raw(scenario)["components"]}
    spec = api.load_consumptions(scenario)
    profiles = ws.scenario_profiles(scenario)
    found = {s: st.find_subtype(spec, ENTITY, s) for s in SUBTYPES}
    heat_buses = {s: st.heat_bus_id(*found[s]) for s in SUBTYPES}
    assert heat_buses == {s: f"bus_{ENTITY}_heat_lt_{s}" for s in SUBTYPES}

    def _heat_bus(subtype: str) -> str:
        return heat_buses[subtype]

    # (b) each managed boiler: existing power = its subtype's heat peak, on its own bus
    for subtype in SUBTYPES:
        boiler = components[st.boiler_id(*found[subtype])]
        peak = st.peak_heat_mw(spec, profiles, ENTITY, subtype)
        assert peak > 0
        assert boiler["capacity"] == {"existing": boiler["capacity"]["existing"]}
        assert _mw(boiler["capacity"]["existing"]) == pytest.approx(peak, rel=1e-9)
        assert boiler["output"] == _heat_bus(subtype)
        assert boiler["subtype"] == subtype
    assert components[heat_pump]["subtype"] == "gasoleo"
    assert components[heat_pump]["output"] == _heat_bus("gasoleo")

    raw = _solve(scenario)  # (d) all V-* checks pass

    # (a) the two subtype demands add up to the type's heat demand over the horizon
    table = raw.flow_table
    demand = {
        subtype: raw.flows[
            table.index[table["component_id"] == f"dem_{ENTITY}_calefaccion_{subtype}"]
        ].sum(axis=1)
        for subtype in SUBTYPES
    }
    profile = profiles[HEAT_PROFILE].to_numpy()[:PERIODS]
    whole = ANNUAL_HEAT_MWH * UNITS * profile / raw.dt_h
    np.testing.assert_allclose(
        (demand["gas_natural"] + demand["gasoleo"]).to_numpy(), whole, rtol=1e-9, atol=1e-12
    )
    for subtype, units in SUBTYPES.items():
        share = ANNUAL_HEAT_MWH * units * profile / raw.dt_h
        np.testing.assert_allclose(demand[subtype].to_numpy(), share, rtol=1e-9, atol=1e-12)

    # (c) the heat pump only feeds its own subtype's bus, and no block joins the two buses
    hp_out = table[(table["component_id"] == heat_pump) & (table["sign"] > 0)]
    assert set(hp_out["bus_id"]) == {_heat_bus("gasoleo")}
    into_other = table[(table["bus_id"] == _heat_bus("gas_natural")) & (table["sign"] > 0)]
    assert heat_pump not in set(into_other["component_id"])
    for component, rows in table.groupby("component_id"):
        buses = set(rows["bus_id"])
        assert not {_heat_bus("gas_natural"), _heat_bus("gasoleo")} <= buses, component
    # cheap electricity: the heat pump does run, but only covers (part of) its own subtype
    hp_heat = float(raw.flows[hp_out.index].to_numpy().sum()) * raw.dt_h
    own_demand = float(demand["gasoleo"].sum()) * raw.dt_h
    assert 0.0 < hp_heat <= own_demand + 1e-9
    # the other subtype is served by its own existing boiler only
    other_boiler = st.boiler_id(*found["gas_natural"])
    assert set(into_other["component_id"]) == {other_boiler}
    supplied = float(raw.flows[into_other.index].to_numpy().sum()) * raw.dt_h
    assert supplied == pytest.approx(float(demand["gas_natural"].sum()) * raw.dt_h, rel=1e-6)
