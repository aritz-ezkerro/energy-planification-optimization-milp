"""End-to-end run: validation -> solve -> checks -> results/<run_id>/ + runs.sqlite (Phase 3)."""

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from milp_energy import api
from milp_energy.cli import app
from milp_energy.errors import MilpEnergyError, ScenarioValidationError
from milp_energy.jobs import RunRegistry, RunStatus
from milp_energy.results.export import (
    BALANCE_CHECK,
    CAPACITIES,
    COSTS,
    EXCEL,
    FLOWS,
    KPIS,
    MANIFEST,
    RESOLVED_SCENARIO,
    STATUS,
    STORAGE,
)
from milp_energy.solve import LOG_FILE, LP_FILE
from tests.conftest import write_project

pytestmark = pytest.mark.solver

ALL_FILES = (
    MANIFEST,
    RESOLVED_SCENARIO,
    FLOWS,
    STORAGE,
    STATUS,
    CAPACITIES,
    COSTS,
    KPIS,
    BALANCE_CHECK,
    LP_FILE,
    LOG_FILE,
    EXCEL,
)

runner = CliRunner()


@pytest.fixture
def summary(project_scenario: Path) -> api.RunSummary:
    return api.run_scenario(project_scenario)


def test_run_writes_every_result_file(summary: api.RunSummary) -> None:
    assert summary.status is RunStatus.SUCCEEDED
    for name in ALL_FILES:
        assert (summary.run_dir / name).is_file(), name
    manifest = json.loads((summary.run_dir / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["status"] == "succeeded"
    assert len(manifest["input_sha256"]) == 64
    assert summary.run_id.endswith(manifest["input_sha256"][:8])
    assert {"milp_energy", "oemof.solph", "pyomo", "highspy"} <= set(manifest["versions"])
    assert manifest["n_binary_variables"] > 0
    assert manifest["n_constraints"] > 0
    assert manifest["gap"] <= 0.01
    assert all(manifest["checks_ok"].values())
    for key in ("compile_seconds", "solve_seconds", "postprocess_seconds"):
        assert manifest[key] >= 0


def test_result_tables_have_the_documented_columns(summary: api.RunSummary) -> None:
    d = summary.run_dir
    flows = pd.read_parquet(d / FLOWS)
    assert list(flows.columns) == ["t", "flow_id", "source", "target", "carrier", "value_MW"]
    assert set(flows.loc[flows["flow_id"] == "hp->heat", "carrier"]) == {"heat_lt"}
    storage = pd.read_parquet(d / STORAGE)
    assert list(storage.columns) == ["t", "storage_id", "energy_MWh", "charge_MW", "discharge_MW"]
    assert set(storage["storage_id"]) == {"battery", "tes"}
    status = pd.read_parquet(d / STATUS)
    assert set(status["flow_id"]) == {"hp->heat"}
    caps = pd.read_parquet(d / CAPACITIES)
    pv = caps[caps["flow_id"] == "pv->el"].iloc[0]
    assert pv["total"] == pytest.approx(pv["existing"] + pv["new"])
    assert set(caps.loc[caps["unit"] == "MWh", "component_id"]) == {"battery", "tes"}
    costs = pd.read_parquet(d / COSTS)
    assert set(costs["cost_type"]) <= {"capex", "fom", "var", "co2", "startup", "slack"}
    kpis = json.loads((d / KPIS).read_text(encoding="utf-8"))
    assert kpis["K-COST"]["total_EUR"] == pytest.approx(costs["value_EUR"].sum())
    for key in ("K-CO2", "K-LCOE", "K-LCOH", "K-SC", "K-SS", "K-CURT", "K-FLH", "K-SLACK"):
        assert key in kpis
    balance = json.loads((d / BALANCE_CHECK).read_text(encoding="utf-8"))
    assert balance["ok"]
    assert {"el", "heat", "cold", "gas"} == set(balance["buses"])
    resolved = yaml.safe_load((d / RESOLVED_SCENARIO).read_text(encoding="utf-8"))
    assert resolved["resolved_technologies"]["hp"]["lifetime"]
    sheets = pd.ExcelFile(d / EXCEL).sheet_names
    assert sheets == ["KPIs", "Capacidades", "Costes", "Flujos horarios"]


def test_run_is_registered(summary: api.RunSummary, project_scenario: Path) -> None:
    root = project_scenario.parents[1]
    records = api.list_runs(root)
    assert [r.run_id for r in records] == [summary.run_id]
    record = records[0]
    assert record.status is RunStatus.SUCCEEDED
    assert record.objective == pytest.approx(summary.objective)
    assert record.started_at is not None
    assert record.finished_at is not None


def test_export_xlsx_and_csv(
    summary: api.RunSummary, project_scenario: Path, tmp_path: Path
) -> None:
    root = project_scenario.parents[1]
    [xlsx] = api.export_run_files(root, summary.run_id, tmp_path / "out", fmt="xlsx")
    assert xlsx.suffix == ".xlsx"
    csvs = api.export_run_files(root, summary.run_id, tmp_path / "csv", fmt="csv")
    assert {p.name for p in csvs} >= {"flows.csv", "capacities.csv", "costs.csv", "kpis.csv"}
    with pytest.raises(MilpEnergyError, match="not found"):
        api.export_run_files(root, "nope", tmp_path / "x")


def test_infeasible_run_is_recorded(tmp_path: Path, district_raw: dict[str, Any], table) -> None:  # type: ignore[no-untyped-def]
    district_raw["constraints"]["co2_cap"] = "0.001 t"
    district_raw["solver"]["slack"] = {"auto_retry": False}
    path = write_project(tmp_path, district_raw, table)
    summary = api.run_scenario(path)
    assert summary.status is RunStatus.INFEASIBLE
    assert "infeasible" in summary.message
    manifest = json.loads((summary.run_dir / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["status"] == "infeasible"
    assert not (summary.run_dir / KPIS).exists()
    record = RunRegistry.for_project(tmp_path).get(summary.run_id)
    assert record is not None
    assert record.status is RunStatus.INFEASIBLE


def test_slack_run_is_marked_not_physical(
    tmp_path: Path, district_raw: dict[str, Any], table: Any
) -> None:
    district_raw["constraints"]["co2_cap"] = "0.001 t"  # only reachable with shortage slack
    path = write_project(tmp_path, district_raw, table)
    summary = api.run_scenario(path)
    assert summary.status is RunStatus.SUCCEEDED_WITH_SLACK
    assert summary.kpis["K-SLACK"]["total_MWh"] > 0


def test_validation_errors_do_not_create_runs(tmp_path: Path, district_raw: dict[str, Any]) -> None:
    district_raw["components"][0]["bus"] = "nowhere"
    path = write_project(tmp_path, district_raw, None)
    with pytest.raises(ScenarioValidationError):
        api.run_scenario(path)
    assert api.list_runs(tmp_path) == []


def test_cli_run_list_and_export(project_scenario: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", str(project_scenario)])
    assert result.exit_code == 0, result.output
    assert "succeeded" in result.output
    root = project_scenario.parents[1]
    listing = runner.invoke(app, ["list-runs", str(root)])
    assert listing.exit_code == 0, listing.output
    run_id = api.list_runs(root)[0].run_id
    assert run_id in listing.output
    exported = runner.invoke(
        app, ["export", run_id, str(tmp_path / "x"), "--project", str(root), "--format", "csv"]
    )
    assert exported.exit_code == 0, exported.output
    assert (tmp_path / "x" / "flows.csv").is_file()


def test_cli_run_invalid_scenario(tmp_path: Path, district_raw: dict[str, Any]) -> None:
    district_raw["components"][0]["bus"] = "nowhere"
    path = write_project(tmp_path, district_raw, None)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 1
    assert "NO válido" in result.output
