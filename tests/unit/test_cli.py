from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from typer.testing import CliRunner

from milp_energy import __version__
from milp_energy.cli import app
from tests.conftest import write_project

runner = CliRunner()


def test_version_command_reports_core_packages() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0, result.output
    assert f"milp-energy {__version__}" in result.output
    assert "oemof.solph" in result.output
    assert "highspy" in result.output


def test_validate_valid_scenario(project_scenario: Path) -> None:
    result = runner.invoke(app, ["validate", str(project_scenario)])
    assert result.exit_code == 0, result.output
    assert "Escenario válido" in result.output


def test_validate_invalid_scenario(tmp_path: Path, district_raw: dict[str, Any]) -> None:
    district_raw["components"][0]["bus"] = "nowhere"
    path = write_project(tmp_path, district_raw, None)
    result = runner.invoke(app, ["validate", str(path)])
    assert result.exit_code == 1
    assert "ERROR" in result.output
    assert "NO válido" in result.output


def test_validate_reports_warnings(
    tmp_path: Path, district_raw: dict[str, Any], table: Any
) -> None:
    district_raw["components"][1]["price"] = "500 EUR/MWh"
    result = runner.invoke(app, ["validate", str(write_project(tmp_path, district_raw, table))])
    assert result.exit_code == 0, result.output
    assert "AVISO" in result.output


def test_import_ts(tmp_path: Path) -> None:
    src = tmp_path / "in.csv"
    pd.DataFrame({"hour": range(24), "demand [kW]": np.full(24, 250.0)}).to_csv(src, index=False)
    dest = tmp_path / "ts" / "base.parquet"
    result = runner.invoke(app, ["import-ts", str(src), str(dest), "--periods", "24"])
    assert result.exit_code == 0, result.output
    assert dest.is_file()
    assert "demand: kW -> MW" in result.output


def test_import_ts_errors(tmp_path: Path) -> None:
    src = tmp_path / "in.csv"
    pd.DataFrame({"hour": range(3), "demand [kW]": [1.0, None, 2.0]}).to_csv(src, index=False)
    dest = tmp_path / "out.parquet"
    result = runner.invoke(app, ["import-ts", str(src), str(dest), "--periods", "3"])
    assert result.exit_code == 1
    assert "missing values" in result.output
    result = runner.invoke(app, ["import-ts", str(src), str(dest), "--fill", "magic"])
    assert result.exit_code == 2
    result = runner.invoke(
        app, ["import-ts", str(src), str(dest), "--periods", "3", "--fill", "linear"]
    )
    assert result.exit_code == 0, result.output
