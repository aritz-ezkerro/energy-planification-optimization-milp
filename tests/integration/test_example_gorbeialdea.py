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
    assert "existing" in components["caldera_industria_gas_natural"]["capacity"]
    assert r4["constraints"]["min_self_sufficiency"] == 0.4
    with pytest.raises(FileExistsError):
        _script().build(tmp_path)
