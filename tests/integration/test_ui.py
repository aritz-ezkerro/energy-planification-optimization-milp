"""UI support in api.py and the Streamlit pages (AppTest), on a solved 48 h project."""

import sys
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from milp_energy import api
from milp_energy.jobs import RunStatus
from tests.conftest import write_project

APP = Path(__file__).resolve().parents[2] / "app"

pytestmark = pytest.mark.solver


@pytest.fixture
def solved_project(project_scenario: Path) -> tuple[Path, str]:
    summary = api.run_scenario(project_scenario)
    assert summary.status is RunStatus.SUCCEEDED
    return project_scenario.parents[1], summary.run_id


def test_discover_projects_and_scenarios(solved_project: tuple[Path, str]) -> None:
    root, _ = solved_project
    assert root in api.discover_projects(root.parent)
    assert [p.name for p in api.list_scenarios(root)] == ["base.yaml"]
    assert api.discover_projects(root / "missing") == []


def test_load_run_and_logs(solved_project: tuple[Path, str]) -> None:
    root, run_id = solved_project
    run = api.load_run(root, run_id)
    assert run.has_results
    assert run.manifest["status"] == "succeeded"
    assert {"flows", "storage", "status", "capacities", "costs"} == set(run.tables)
    assert run.component_types["grid_import"] == "grid_import"
    assert run.buses == {
        "el": "electricity",
        "heat": "heat_lt",
        "cold": "cold",
        "gas": "natural_gas",
    }
    assert run.file("results.xlsx") is not None
    assert run.file("nope.txt") is None
    assert api.slack_by_hour(run).empty
    assert "solver.log" in api.read_run_log(root, run_id)


def test_slack_by_hour_locates_the_shortage(
    tmp_path: Path, district_raw: dict[str, Any], table: Any
) -> None:
    district_raw["constraints"]["co2_cap"] = "0.001 t"
    summary = api.run_scenario(write_project(tmp_path, district_raw, table))
    assert summary.status is RunStatus.SUCCEEDED_WITH_SLACK
    slack = api.slack_by_hour(api.load_run(tmp_path, summary.run_id))
    assert not slack.empty
    assert set(slack["kind"]) <= {"shortage", "excess"}
    assert set(slack["bus"]) <= {"el", "heat", "cold", "gas"}


def _page(name: str, project: Path, run_id: str | None = None) -> AppTest:
    if str(APP) not in sys.path:
        sys.path.insert(0, str(APP))
    at = AppTest.from_file(str(APP / "pages" / name), default_timeout=60)
    at.session_state["project"] = str(project)
    if run_id is not None:
        at.session_state["run_id"] = run_id
    return at.run()


def test_results_page_renders(solved_project: tuple[Path, str]) -> None:
    root, run_id = solved_project
    at = _page("resultados.py", root, run_id)
    assert not at.exception, at.exception
    assert at.title[0].value == "Resultados"
    labels = [m.label for m in at.metric]
    assert "Coste anualizado (EUR/a)" in labels
    assert next(t.label for t in at.tabs) == "Flujos"
    sankey = [c for c in at.get("plotly_chart") if '"type":"sankey"' in c.proto.spec]
    assert sankey, "the Flujos tab draws a Sankey"
    assert any("Solución correcta" in s.value for s in at.success)


def test_run_page_renders(solved_project: tuple[Path, str]) -> None:
    root, _ = solved_project
    at = _page("ejecutar.py", root)
    assert not at.exception, at.exception
    assert at.title[0].value == "Ejecutar"
    assert [b.label for b in at.button][:2] == ["Validar", "Lanzar optimización"]
    at.button[0].click().run()  # Validar
    assert any("Escenario válido" in s.value for s in at.success)


def test_pages_without_project_ask_for_one() -> None:
    if str(APP) not in sys.path:
        sys.path.insert(0, str(APP))
    at = AppTest.from_file(str(APP / "pages" / "resultados.py"), default_timeout=30).run()
    assert not at.exception
    assert any("Selecciona un proyecto" in i.value for i in at.info)
