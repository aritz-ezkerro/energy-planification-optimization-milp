from typer.testing import CliRunner

from milp_energy import __version__
from milp_energy.cli import app


def test_version_command_reports_core_packages() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0, result.output
    assert f"milp-energy {__version__}" in result.output
    assert "oemof.solph" in result.output
    assert "highspy" in result.output
