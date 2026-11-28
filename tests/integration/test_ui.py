"""UI support in api.py and the Streamlit pages (AppTest), on a solved 48 h project."""

from pathlib import Path
from typing import Any

import pytest

from milp_energy import api
from milp_energy.jobs import RunStatus
from tests.conftest import ui_page, write_project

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


def test_pages_without_project_ask_for_one() -> None:
    at = ui_page("resultados.py")
    assert not at.exception
    assert any("Abre o crea un proyecto" in i.value for i in at.info)
