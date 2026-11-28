"""Acceptance: with every default, a reference project goes from «Mis proyectos» to results
(Proyecto -> Escenarios -> Parámetros generales -> Consumos -> Diseño -> Restricciones ->
Ejecutar -> Resultados). The only choice asked for is «Sin restricciones» (ADR 0009)."""

from pathlib import Path

import pytest

from milp_energy import api
from milp_energy.jobs import RunStatus

READY = ("proyecto", "escenarios", "parametros", "consumos", "diseno", "restricciones")


@pytest.mark.solver
@pytest.mark.slow
def test_default_flow_solves_end_to_end(tmp_path: Path) -> None:
    root = api.create_from_reference(tmp_path, "community", name="Comunidad")
    scenario = api.scenario_file(root, "actual")
    assert api.step_states(root, scenario)["restricciones"].status == api.PENDING
    api.set_unconstrained(root, "actual", on=True)  # the explicit choice of Restricciones
    states = api.step_states(root, scenario)
    assert [states[k].status for k in READY] == [api.COMPLETE] * len(READY), {
        k: states[k].missing for k in READY
    }
    assert states["ejecutar"].unlocked and not states["comparar"].unlocked

    summary = api.run_scenario(scenario)  # full year, default solver options
    assert summary.status is RunStatus.SUCCEEDED, summary.message
    run = api.load_run(root, summary.run_id)
    checks = run.manifest["checks_ok"]
    assert checks and all(checks.values()), checks  # every V-* check passed
    capacities = run.tables["capacities"].set_index("component_id")
    assert capacities.loc["heatpump", "total"] > 0  # the heat pump is worth building
    assert run.kpis is not None and run.kpis["K-INV"] > 0

    states = api.step_states(root, scenario)
    assert states["ejecutar"].status == api.COMPLETE
    assert states["resultados"].status == api.COMPLETE and states["comparar"].unlocked
