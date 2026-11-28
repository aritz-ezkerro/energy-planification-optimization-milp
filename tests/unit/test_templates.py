"""Project templates and `milp-energy init` (synthetic data, no solver)."""

from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from milp_energy import api
from milp_energy.cli import app
from milp_energy.errors import MilpEnergyError
from milp_energy.scenarios.templates import TEMPLATES, synthetic_timeseries

runner = CliRunner()


@pytest.mark.parametrize("template", TEMPLATES)
def test_synthetic_series_are_plausible(template: str) -> None:
    table = synthetic_timeseries(template, periods=8760)  # type: ignore[arg-type]
    data = table.data
    assert table.periods == 8760
    assert not data.isna().any().any()
    assert data["pv_cf"].between(0, 1).all()
    assert (data["price_export"] <= data["price_import"]).all()
    assert data["t_ambient"].between(-15, 45).all()
    demands = [c for c in data.columns if c.startswith("demand_")]
    assert {"demand_heat"} < set(demands)
    assert (data[demands] >= 0).all().all()
    # Winter (January) needs more heat than summer (July)
    assert data["demand_heat"][:744].mean() > data["demand_heat"][4344:5088].mean()
    again = synthetic_timeseries(template, periods=8760)  # type: ignore[arg-type]
    assert np.array_equal(data.to_numpy(), again.data.to_numpy())  # deterministic


@pytest.mark.parametrize("template", TEMPLATES)
def test_init_creates_a_valid_project(tmp_path: Path, template: str) -> None:
    root = tmp_path / template
    result = runner.invoke(app, ["init", str(root), "--template", template])
    assert result.exit_code == 0, result.output
    for rel in ("project.yaml", "scenarios/base.yaml", "timeseries/base.parquet", "results"):
        assert (root / rel).exists(), rel
    report = api.validate_scenario_file(root / "scenarios" / "base.yaml")
    assert report.errors == []
    assert report.warnings == []


def test_init_without_template_and_refuses_overwrite(tmp_path: Path) -> None:
    created = api.create_project(tmp_path / "p")
    assert [p.name for p in created] == ["project.yaml"]
    with pytest.raises(MilpEnergyError, match="already exists"):
        api.create_project(tmp_path / "p")
    result = runner.invoke(app, ["init", str(tmp_path / "p")])
    assert result.exit_code == 1
    result = runner.invoke(app, ["init", str(tmp_path / "q"), "--template", "city"])
    assert result.exit_code == 2
