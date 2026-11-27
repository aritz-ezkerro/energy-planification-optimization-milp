"""Service facade used by the CLI and the Streamlit UI (docs/ARCHITECTURE.md §1)."""

from __future__ import annotations

from pathlib import Path

from milp_energy.domain import TimeSeriesTable
from milp_energy.errors import ScenarioValidationError
from milp_energy.io import import_timeseries, load_bundle, save_timeseries
from milp_energy.io.timeseries import FillMethod
from milp_energy.validation import ValidationReport, validate_bundle


def validate_scenario_file(scenario_path: Path) -> ValidationReport:
    """Load a scenario with its catalogue and series and run all pre-solve checks.

    Loading errors (schema, units, missing files) are returned as report errors too.
    """
    try:
        bundle = load_bundle(scenario_path)
    except ScenarioValidationError as exc:
        return ValidationReport(errors=list(exc.problems))
    return validate_bundle(bundle)


def import_timeseries_file(
    source: Path,
    destination: Path,
    *,
    timezone: str | None = None,
    sep: str = ",",
    decimal: str = ".",
    sheet: str | int | None = None,
    fill: FillMethod = "none",
    periods: int = 8760,
    source_label: str = "",
) -> tuple[Path, TimeSeriesTable]:
    """Import CSV/Excel into ``destination`` (.parquet + .meta.yaml) in internal units."""
    table = import_timeseries(
        source,
        timezone=timezone,
        sep=sep,
        decimal=decimal,
        sheet=sheet,
        fill=fill,
        periods=periods,
        source_label=source_label,
    )
    return save_timeseries(table, destination), table
