"""The example project «Gorbeialdea» builds and is complete (nothing is solved)."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from milp_energy import api

SCRIPT = Path(__file__).resolve().parents[2] / "examples" / "gorbeialdea" / "build_project.py"
SCENARIOS = ["actual", "r1", "r2", "r3", "r4"]
CURRENT_CO2 = 87227.2


def test_allot_buildings_keeps_the_total_and_drops_empty_fuels() -> None:
    allot = _script().allot_buildings
    assert allot(10, {"a": 60.0, "b": 40.0}) == {"a": 6, "b": 4}
    assert allot(3, {"a": 776.0, "b": 187.0, "c": 50.0}) == {"a": 2, "b": 1}
    assert sum(allot(13, {"a": 745.0, "b": 180.0, "c": 48.0}).values()) == 13


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gorbeialdea_build", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _totals(root: Path, scenario: str) -> dict[str, float]:
    """Annual MWh by carrier from the consumptions of a scenario."""
    table = api.consumption_table(api.load_consumptions(api.scenario_file(root, scenario)))
    return {str(k): float(v) for k, v in table.groupby("carrier")["annual_total_MWh"].sum().items()}


def _check_current_subtypes(root: Path) -> None:
    # today: every type is split into subtypes by fuel, in proportion to the heat of each
    spec = api.load_consumptions(api.scenario_file(root, "actual"))
    types = {e.id: e for e in spec.entities if e.subtypes}
    assert types["unifamiliar"].units == 3880 and types["industrial"].units == 1050
    for entity in types.values():
        assert sum(s.units for s in entity.subtypes) == entity.units
        assert all(s.heating and s.fuel_bus and s.existing_power for s in entity.subtypes)
        assert not any(c.circuit for c in entity.consumptions if str(c.carrier) == "heat_lt")
    domestic = {s.name: s.units for s in types["unifamiliar"].subtypes}
    assert domestic["Gas natural"] == round(3880 * 4573 / (4573 + 13575 + 11110 + 2642))
    assert [s.name for s in types["industrial"].subtypes] == ["Gas natural"]
    actual_components = api.load_scenario_raw(api.scenario_file(root, "actual"))["components"]
    boilers = {c["id"]: c for c in actual_components if c["type"] == "boiler"}
    assert len(boilers) == sum(len(e.subtypes) for e in types.values())
    assert boilers["caldera_unifamiliar_gasoleo_c"]["input"] == "bus_gasoleo_c"


@pytest.mark.slow
def test_build_gorbeialdea(tmp_path: Path) -> None:
    root = _script().build(tmp_path)

    assert [e.id for e in api.list_scenario_entries(root)] == SCENARIOS
    for scenario in SCENARIOS:
        path = api.scenario_file(root, scenario)
        assert api.validate_scenario_file(path).errors == [], scenario
        states = api.step_states(root, path, record=False)
        for step in ("proyecto", "escenarios", "parametros", "consumos", "diseno"):
            assert states[step].status == "completo", (scenario, step, states[step].missing)
        assert states["restricciones"].status == "completo", (scenario, states["restricciones"])

    electricity = 13380 + 47707 + 109579
    heat = (4573 + 13575 + 11110 + 2642) + (24166 + 5817 + 1560) + 54283
    fuel = 85418 + 8190 + 60374
    actual = _totals(root, "actual")
    assert actual["electricity"] == pytest.approx(electricity, rel=1e-3)
    assert actual["heat_lt"] == pytest.approx(heat, rel=1e-3)
    assert actual["natural_gas"] == pytest.approx(fuel, rel=1e-3)

    # R1: only buildings reduce their demand; transport is split by electric share
    light, heavy = 85418 + 8190, 60374
    r1 = _totals(root, "r1")
    assert r1["heat_lt"] == pytest.approx((heat - 54283) * 0.7 + 54283, rel=1e-3)
    assert r1["electricity"] == pytest.approx(
        (13380 + 47707) * 0.8 + 109579 + light * 0.33 + heavy * 0.6 * 0.45, rel=1e-3
    )
    assert r1["natural_gas"] == pytest.approx(heavy * 0.4, rel=1e-3)
    assert _totals(root, "r4")["natural_gas"] == pytest.approx(light * 0.3 + heavy * 0.7, rel=1e-3)

    r4 = api.load_scenario_raw(api.scenario_file(root, "r4"))
    components = {c["id"]: c for c in r4["components"]}
    assert components["bateria_respaldo"]["capacity"]["min_energy"] == "84 MWh"
    assert "existing" in components["caldera_industrial_gas_natural"]["capacity"]
    assert r4["constraints"]["min_self_sufficiency"] == 0.4

    _check_current_subtypes(root)
    for sid in ("r1", "r4"):
        comps = api.load_scenario_raw(api.scenario_file(root, sid))["components"]
        roof = [c for c in comps if c.get("technology") == "pv_rooftop"]
        assert all(c.get("entity") for c in roof)
        total = sum(float(c["capacity"]["max"].split()[0]) for c in roof)
        assert total == pytest.approx(80.0, rel=1e-3)
    r1 = {c["id"]: c for c in api.load_scenario_raw(api.scenario_file(root, "r1"))["components"]}
    domestic = ("bdc_unifamiliar", "bdc_multifamiliar")
    assert sum(float(r1[i]["capacity"]["max"].split()[0]) for i in domestic) == pytest.approx(60.0)
    for cid, comp in r1.items():
        if comp["type"] in ("storage", "grid_import", "grid_export", "commodity", "chp"):
            assert "entity" not in comp, cid
    assert _script().analytic_current_co2(_script().load_assumptions()) == pytest.approx(
        CURRENT_CO2, abs=1
    )
    with pytest.raises(FileExistsError):
        _script().build(tmp_path)


@pytest.mark.solver
@pytest.mark.slow
def test_gorbeialdea_current_emissions(tmp_path: Path) -> None:
    """Today's scenario emits what its subtypes imply: every demand has a single supply."""
    root = _script().build(tmp_path)
    summary = api.run_scenario(api.scenario_file(root, "actual"))
    assert str(summary.status) == "succeeded", summary.message
    assert summary.kpis["K-CO2"]["annualised_t_per_a"] == pytest.approx(CURRENT_CO2, rel=1e-3)
