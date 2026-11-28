"""Acceptance: with every default, Proyecto -> Entradas -> Escenario -> calcular works."""

from pathlib import Path

import pytest

from milp_energy import api
from milp_energy.jobs import RunStatus


@pytest.mark.solver
@pytest.mark.slow
def test_default_flow_solves_end_to_end(tmp_path: Path) -> None:
    root = tmp_path / "comunidad"
    api.create_project(root, template="community")  # Proyecto, with the default template
    scenario = root / "scenarios" / "base.yaml"
    states = api.step_states(root, scenario)
    assert [states[k].status for k in ("proyecto", "entradas", "escenario")] == [api.COMPLETE] * 3
    assert states["ejecutar"].unlocked and not states["resultados"].unlocked

    summary = api.run_scenario(scenario)  # full year, default solver options
    assert summary.status is RunStatus.SUCCEEDED, summary.message
    run = api.load_run(root, summary.run_id)
    checks = run.manifest["checks_ok"]
    assert checks and all(checks.values()), checks  # every V-* check passed
    capacities = run.tables["capacities"].set_index("component_id")
    assert capacities.loc["heatpump", "total"] > 0  # the heat pump is worth building

    states = api.step_states(root, scenario)
    assert states["ejecutar"].status == api.COMPLETE
    assert states["resultados"].unlocked and states["comparar"].unlocked
