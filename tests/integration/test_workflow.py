"""Guided workflow of ADR 0008 through ``milp_energy.api``: project -> scenarios -> consumptions
-> design -> constraints -> variability -> run -> results -> comparison."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml

from milp_energy import api
from milp_energy.scenarios import diagram as dg

ANNUAL_HEAT = 120.0  # MWh/a per dwelling
ANNUAL_EL = 3.5  # MWh/a per dwelling
UNITS = 25


def _spec(*, units: int = UNITS) -> dict[str, Any]:
    return {
        "entities": [
            {
                "id": "residencial_a",
                "name": "Residencial A",
                "units": units,
                "consumptions": [
                    {
                        "id": "electricidad",
                        "name": "Electricidad",
                        "carrier": "electricity",
                        "annual": f"{ANNUAL_EL} MWh",
                        "profile": "unifamiliar_electricidad",
                    },
                    {
                        "id": "calefaccion",
                        "name": "Calefacción",
                        "carrier": "heat_lt",
                        "annual": f"{ANNUAL_HEAT} MWh",
                        "profile": "unifamiliar_calefaccion",
                    },
                ],
            }
        ]
    }


def _project(tmp_path: Path) -> tuple[Path, Path]:
    root = api.create_blank_project(
        tmp_path, name="Barrio Norte", description="prueba", lifetime_years=25
    )
    return root, api.scenario_file(root, "actual")


def _design(scenario: Path) -> None:
    """Grid on the electricity bus and an electric boiler for heat, the way the editor does."""
    diagram = api.load_diagram(scenario)
    el_bus = next(b for b, c in diagram.buses().items() if c == "electricity")
    heat_bus = next(b for b, c in diagram.buses().items() if c == "heat_lt")
    diagram, grid = dg.add_block(diagram, "grid_el")
    diagram.block(grid).data.pop("max_power", None)
    diagram = dg.connect(diagram, grid, el_bus)
    diagram, heater = dg.add_block(diagram, "electric_heater")
    diagram.block(heater).data["capacity"] = {"invest": True, "max": "10 MW"}
    diagram = dg.connect(diagram, el_bus, heater)
    diagram = dg.connect(diagram, heater, heat_bus)
    saved, report = api.save_diagram(scenario, diagram)
    assert saved, report.errors


def test_new_project_has_a_reference_scenario(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    settings = api.read_settings(root)
    assert settings.name == "Barrio Norte" and settings.lifetime == 25
    assert settings.reference_scenario == "actual"
    entries = api.list_scenario_entries(root)
    assert [(e.id, e.title, e.is_reference) for e in entries] == [
        ("actual", "Escenario actual", True)
    ]
    states = api.step_states(root, scenario)
    assert states["proyecto"].done and states["escenarios"].done
    assert states["consumos"].status == api.PENDING and states["consumos"].unlocked
    assert not states["diseno"].unlocked
    # the library of default profiles exists and is normalised
    profiles = api.load_profiles(root)
    assert {"unifamiliar_calefaccion", "unifamiliar_electricidad", "refrigeracion"} <= set(
        profiles.columns
    )
    assert all(api.profile_problems(profiles[c]) == [] for c in profiles.columns)


def test_project_needs_lifetime(tmp_path: Path) -> None:
    root = api.create_blank_project(tmp_path, name="Sin duración")
    assert api.step_states(root)["proyecto"].status == api.INCOMPLETE
    api.update_settings(root, name="Sin duración", description="", lifetime_years=20)
    assert api.step_states(root)["proyecto"].status == api.COMPLETE
    # the scenario inherits the project lifetime (P-ANN-PRJ)
    scenario = api.scenario_file(root, "actual")
    assert api.apply_consumptions(scenario, _spec()) == []
    _design(scenario)
    bundle = api.load_bundle(scenario)
    assert bundle.scenario.economics.project_lifetime == 20


def test_consumptions_generate_hourly_demand(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _spec()) == []
    table = api.load_timeseries(root / "timeseries" / "actual.parquet").data
    heat = table["dem_residencial_a_calefaccion"].to_numpy()
    assert len(heat) == 8760
    assert heat.sum() == pytest.approx(ANNUAL_HEAT * UNITS, rel=1e-9)  # sum D_t dt = A N
    assert (heat >= 0).all()
    raw = api.load_scenario_raw(scenario)
    demands = {c["id"]: c for c in raw["components"] if c["type"] == "demand"}
    assert set(demands) == {"dem_residencial_a_electricidad", "dem_residencial_a_calefaccion"}
    assert demands["dem_residencial_a_calefaccion"]["profile"] == "ts:dem_residencial_a_calefaccion"
    # each consumption starts on its own bus
    assert len({d["bus"] for d in demands.values()}) == 2
    states = api.step_states(root, scenario)
    assert states["consumos"].done and states["diseno"].unlocked


def test_invalid_consumptions_are_kept_but_block_the_step(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    spec = _spec()
    spec["entities"][0]["consumptions"][0]["profile"] = "no_existe"
    problems = api.apply_consumptions(scenario, spec)
    assert any("no_existe" in p for p in problems)
    assert api.load_consumptions(scenario).entities[0].consumptions[0].profile == "no_existe"
    assert api.step_states(root, scenario)["consumos"].status == api.INCOMPLETE
    bad = _spec()
    bad["entities"][0]["consumptions"][0]["annual"] = "-5 MWh"
    problems = api.apply_consumptions(scenario, bad)
    assert problems  # negative annual energy is rejected by the schema


def test_profiles_are_validated(tmp_path: Path) -> None:
    root, _ = _project(tmp_path)
    assert api.save_profile(root, "corto", np.ones(100))  # wrong length
    assert api.save_profile(root, "sin_normalizar", np.ones(8760))  # sums 8760
    assert api.save_profile(root, "normalizado", np.ones(8760), normalise=True) == []
    assert api.load_profiles(root)["normalizado"].sum() == pytest.approx(1.0)
    values = np.ones(8760)
    values[3] = -1
    assert any("negativos" in p for p in api.save_profile(root, "neg", values, normalise=True))


def test_scenarios_duplicate_and_delete(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _spec()) == []
    sid = api.create_scenario(root, "Futuro 2030", "más FV", copy_from="actual")
    copy_path = api.scenario_file(root, sid)
    assert sid == "futuro_2030" and copy_path.is_file()
    assert api.load_scenario_raw(copy_path)["timeseries"] == "timeseries/futuro_2030.parquet"
    # independent: changing the copy leaves the original untouched
    assert api.apply_consumptions(copy_path, _spec(units=10)) == []
    original = api.load_timeseries(root / "timeseries" / "actual.parquet").data
    copied = api.load_timeseries(root / "timeseries" / "futuro_2030.parquet").data
    column = "dem_residencial_a_calefaccion"
    assert original[column].sum() == pytest.approx(ANNUAL_HEAT * UNITS)
    assert copied[column].sum() == pytest.approx(ANNUAL_HEAT * 10)
    # the reference cannot go while another scenario depends on it
    with pytest.raises(api.MilpEnergyError, match="referencia"):
        api.delete_scenario(root, "actual")
    api.delete_scenario(root, sid)
    assert not copy_path.exists()
    assert not (root / "timeseries" / "futuro_2030.parquet").exists()
    assert [e.id for e in api.list_scenario_entries(root)] == ["actual"]


def test_merge_and_split_vector_groups(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    spec = _spec()
    spec["entities"].append(
        {
            "id": "servicios",
            "name": "Servicios",
            "units": 1,
            "consumptions": [
                {
                    "id": "calor",
                    "name": "Calor",
                    "carrier": "heat_lt",
                    "annual": "50 MWh",
                    "profile": "unifamiliar_calefaccion",
                }
            ],
        }
    )
    assert api.apply_consumptions(scenario, spec) == []
    diagram = api.load_diagram(scenario)
    heat_buses = [b for b, c in diagram.buses().items() if c == "heat_lt"]
    assert len(heat_buses) == 2
    merged, group = dg.merge_buses(diagram, heat_buses[1], heat_buses[0])
    assert api.save_diagram(scenario, merged)[0]
    reloaded = api.load_diagram(scenario)
    assert dg.is_group(reloaded, group)
    assert sorted(dg.group_members(reloaded, group)) == sorted(heat_buses)
    heat_demands = [b for b in reloaded.blocks if b.kind == "demand" and b.data["bus"] == group]
    assert len(heat_demands) == 2
    # re-saving the consumptions keeps the group
    assert api.apply_consumptions(scenario, spec) == []
    assert dg.is_group(api.load_diagram(scenario), group)
    # dissolving restores the buses and the original connections
    split = dg.split_group(api.load_diagram(scenario), group)
    assert api.save_diagram(scenario, split)[0]
    restored = api.load_diagram(scenario)
    assert sorted(b for b, c in restored.buses().items() if c == "heat_lt") == sorted(heat_buses)
    assert {b.data["bus"] for b in restored.blocks if b.kind == "demand"} >= set(heat_buses)
    with pytest.raises(dg.DiagramError, match="same vector"):
        el_bus = next(b for b, c in restored.buses().items() if c == "electricity")
        dg.merge_buses(restored, el_bus, heat_buses[0])


def test_legacy_scenario_imports_its_demands(tmp_path: Path) -> None:
    root = tmp_path / "legacy"
    api.create_project(root, template="community")
    settings = api.migrate_project(root)
    assert settings.reference_scenario == "base" and "base" in settings.scenarios
    api.update_settings(root, name="legacy", description="", lifetime_years=25)
    scenario = root / "scenarios" / "base.yaml"
    before = api.load_timeseries(root / "timeseries" / "base.parquet").data
    # old demand name -> the series column it read
    old = {
        str(c.get("description") or c["id"]): c["profile"][3:]
        for c in api.load_scenario_raw(scenario)["components"]
        if c["type"] == "demand"
    }
    assert api.ensure_consumptions(scenario)
    spec = api.load_consumptions(scenario)
    # ids follow the names (ADR 0009): one consumption per old demand
    assert sorted(c.name for _, c in spec.items()) == sorted(old)
    raw_spec = yaml.safe_load(yaml.safe_dump(api.dump_consumptions(spec)))
    assert api.apply_consumptions(scenario, raw_spec) == []
    after = api.load_timeseries(root / "timeseries" / "base.parquet").data
    demands = [c for c in api.load_scenario_raw(scenario)["components"] if c["type"] == "demand"]
    assert len(demands) == len(old)
    for comp in demands:
        # the same hourly values as before the import, under the new id
        assert comp["profile"] == f"ts:{comp['id']}"
        name = str(comp["description"]).split(" · ", 1)[1]
        assert after[comp["id"]].to_numpy() == pytest.approx(before[old[name]].to_numpy(), rel=1e-9)
    assert api.step_states(root, scenario)["diseno"].done


@pytest.mark.solver
@pytest.mark.slow
def test_run_variability_and_compare(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _spec()) == []
    _design(scenario)
    api.set_unconstrained(root, "actual", on=True)  # the explicit choice of Restricciones
    states = api.step_states(root, scenario)
    assert states["diseno"].done and states["restricciones"].done, states["diseno"].missing
    assert states["ejecutar"].unlocked and not states["comparar"].unlocked

    summary = api.run_scenario(scenario)
    assert str(summary.status) == "succeeded", summary.message
    states = api.step_states(root, scenario)
    assert states["resultados"].done and states["comparar"].unlocked

    # emission reduction relative to the current scenario
    emissions = api.reference_emissions(root)
    assert emissions is not None and emissions[1] == summary.run_id

    # variability: one parameter, one percentage
    params = api.variability_parameters(scenario)
    grid_price = next(k for k in params if k.endswith(".price"))
    view = api.add_variability_case(scenario, grid_price, -50)
    assert view.name.startswith("variabilidad_") and view.name.endswith("_-50")
    with pytest.raises(api.MilpEnergyError):
        api.add_variability_case(scenario, grid_price, -50)
    heat_key = next(k for k in params if k.startswith("consumption:") and "calefaccion" in k)
    api.add_variability_case(scenario, heat_key, 20)
    case_path = api.materialise_case(scenario, view.name)
    case_raw = api.load_scenario_raw(case_path)
    assert case_raw["timeseries"].startswith("timeseries/variability/actual/")
    base_series = api.load_timeseries(root / "timeseries" / "actual.parquet").data
    case_series = api.load_timeseries(root / case_raw["timeseries"]).data
    column = "price_import"
    assert case_series[f"{column}__var"].to_numpy() == pytest.approx(
        0.5 * base_series[column].to_numpy()
    )
    for name in [v.name for v in api.variability_cases(scenario)]:
        path = api.materialise_case(scenario, name)
        assert str(api.run_scenario(path, variant=name).status) == "succeeded"
    var_runs = api.variability_runs(root, "actual")
    assert {r.variant for r in var_runs} == {v.name for v in api.variability_cases(scenario)}
    assert len(api.scenario_runs(root, "actual")) == 1  # the cases stay apart

    # a second scenario with a CO2 reduction target, then the comparison
    sid = api.create_scenario(root, "Futuro 2030", copy_from="actual")
    future = api.scenario_file(root, sid)
    raw = api.load_scenario_raw(future)
    raw["constraints"] = {
        "co2_reduction": 0.3,
        "co2_reference": f"{emissions[0]} t",
    }
    saved, report = api.save_scenario_raw(future, raw)
    assert saved, report.errors
    # without any clean supply a 30 % cut is infeasible: diagnosed with slack, never compared
    future_run = api.run_scenario(future)
    assert str(future_run.status) == "succeeded_with_slack"
    comparison, titles = api.compare_scenarios(root)
    assert titles == {summary.run_id: "Escenario actual"}
    assert list(comparison.kpis.index) == [summary.run_id]
