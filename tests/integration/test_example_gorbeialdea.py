"""The example project «Gorbeialdea» builds and is complete (nothing is solved)."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from milp_energy import api

SCRIPT = Path(__file__).resolve().parents[2] / "examples" / "gorbeialdea" / "build_project.py"
SCENARIOS = ["actual", "r1", "r2", "r3", "r4"]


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

    table = api.consumption_table(api.load_consumptions(api.scenario_file(root, "actual")))
    heat = (
        table[table["carrier"] == "heat_lt"]
        .groupby(["sector", "circuit"])["annual_total_MWh"]
        .sum()
    )
    assert heat["domestico", "Gas natural"] == pytest.approx(4573, rel=1e-5)
    assert heat["servicios", "Gasóleo C"] == pytest.approx(5817, rel=1e-5)
    assert heat["industria", "Gas natural"] == pytest.approx(54283, rel=1e-5)
    units = table.drop_duplicates("entity_id").set_index("entity_id")["units"]
    assert units["unifamiliar"] == 3880 and units["industrial"] == 1050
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
        87255, abs=1
    )
    with pytest.raises(FileExistsError):
        _script().build(tmp_path)


@pytest.mark.solver
@pytest.mark.slow
def test_gorbeialdea_current_emissions(tmp_path: Path) -> None:
    """Today's scenario emits the same as before the split by building type."""
    root = _script().build(tmp_path)
    summary = api.run_scenario(api.scenario_file(root, "actual"))
    assert str(summary.status) == "succeeded", summary.message
    assert summary.kpis["K-CO2"]["annualised_t_per_a"] == pytest.approx(87255, rel=1e-3)
