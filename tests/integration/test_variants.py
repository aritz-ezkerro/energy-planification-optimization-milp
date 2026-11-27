"""Variants and sweeps end to end (UC-7): files written by the api, validation, runs in this
process and in background child processes, and the CLI."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from milp_energy import api
from milp_energy.cli import app
from milp_energy.jobs import RunStatus

pytestmark = pytest.mark.solver


@pytest.fixture
def root(project_scenario: Path) -> Path:
    return project_scenario.parents[1]


def test_save_and_validate_variant(root: Path, project_scenario: Path) -> None:
    path, report = api.save_variant(
        root, project_scenario, "cap", {"constraints.co2_cap": "100 t"}, description="tope"
    )
    assert path == root / "scenarios" / "variants" / "cap.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["base"] == "../base.yaml"
    assert list(data)[:2] == ["base", "name"]
    assert report.ok, report.errors
    assert api.list_variants(root) == [path]
    assert api.derived_base(path) == project_scenario.resolve()
    with pytest.raises(api.MilpEnergyError, match="already exists"):
        api.save_variant(root, project_scenario, "cap", {})
    # a bad path and a bad unit are reported, not raised
    _, report = api.save_variant(
        root,
        project_scenario,
        "cap",
        {"components[nope].capacity.max": "1 MW", "economics.co2_price": "caro"},
        overwrite=True,
    )
    assert any("nope" in e for e in report.errors)
    with pytest.raises(api.ScenarioValidationError, match="name"):
        api.save_variant(root, project_scenario, "1 mal", {})
    api.delete_derived_scenario(root, path)
    assert api.list_variants(root) == []
    with pytest.raises(api.MilpEnergyError, match="not a variant or sweep"):
        api.delete_derived_scenario(root, project_scenario)


def test_override_paths(project_scenario: Path) -> None:
    raw = api.load_scenario_raw(project_scenario)
    paths = api.override_paths(raw)
    assert paths[:2] == ["economics.co2_price", "constraints.co2_cap"]
    assert "components[pv].capacity.max" in paths
    assert not any(p.endswith((".id", ".type", ".technology", ".bus")) for p in paths)
    assert len(paths) == len(set(paths))


def test_sweep_runs_and_is_monotone_in_co2_price(root: Path, project_scenario: Path) -> None:
    prices = ["0 EUR/t", "200 EUR/t", "1000 EUR/t"]
    sweep, report = api.save_sweep(root, project_scenario, "price", "economics.co2_price", prices)
    assert report.ok, report.errors
    assert api.sweep_points(sweep) == [f"economics.co2_price={p}" for p in prices]
    summaries = api.run_sweep(sweep)
    assert [s.status for s in summaries] == [RunStatus.SUCCEEDED] * 3
    co2 = []
    for i, summary in enumerate(summaries):
        manifest: dict[str, Any] = api.load_run(root, summary.run_id).manifest
        assert manifest["sweep_point"] == i
        assert manifest["scenario"] == f"price_{i + 1}"
        assert manifest["variant"] == f"price: economics.co2_price={prices[i]}"
        co2.append(summary.kpis["K-CO2"]["annualised_t_per_a"])
    assert co2[0] >= co2[1] - 1e-6 >= co2[2] - 2e-6  # PR-1 on the sweep
    records = {r.run_id: r for r in api.list_runs(root)}
    assert records[summaries[2].run_id].variant == manifest["variant"]


def test_sweep_validation_prefixes_each_point(root: Path, project_scenario: Path) -> None:
    sweep, report = api.save_sweep(
        root, project_scenario, "bad", "economics.co2_price", ["10 EUR/t", "mucho"]
    )
    assert not report.ok
    assert all(e.startswith("[economics.co2_price=mucho]") for e in report.errors)
    with pytest.raises(api.ScenarioValidationError):
        api.run_sweep(sweep)


@pytest.mark.slow
def test_submit_sweep_in_background(root: Path, project_scenario: Path) -> None:
    sweep, _ = api.save_sweep(
        root, project_scenario, "bg", "constraints.co2_cap", ["50000 t", "50000 t"]
    )
    manager = api.job_manager(root)
    run_ids = api.submit_sweep(sweep, manager)
    assert len(set(run_ids)) == 2  # same inputs, same second: still distinct ids
    for run_id in run_ids:
        assert manager.wait(run_id, timeout_s=600) is RunStatus.SUCCEEDED
    points = [api.load_run(root, r).manifest["sweep_point"] for r in run_ids]
    assert points == [0, 1]


def test_cli_sweep_and_run_point(root: Path, project_scenario: Path) -> None:
    sweep, _ = api.save_sweep(
        root, project_scenario, "cli", "economics.co2_price", ["0 EUR/t", "80 EUR/t"]
    )
    runner = CliRunner()
    result = runner.invoke(app, ["validate", str(sweep)])
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["run", str(sweep), "--point", "1"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["run", str(sweep)])
    assert result.exit_code == 1  # a sweep needs a point
    result = runner.invoke(app, ["sweep", str(sweep)])
    assert result.exit_code == 0, result.output
    assert result.output.count("--- economics.co2_price=") == 2
