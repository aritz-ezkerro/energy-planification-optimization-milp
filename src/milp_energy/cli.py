"""Command-line interface. Thin layer over milp_energy.api; user-facing text in Spanish."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated

import typer

from milp_energy import __version__, api
from milp_energy.errors import ScenarioValidationError

app = typer.Typer(
    help="milp-energy: optimización MILP de sistemas energéticos.", no_args_is_help=True
)

_REPORTED_PACKAGES = ("oemof.solph", "pyomo", "highspy", "pydantic", "pandas")


def _pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "no instalado"


@app.callback()
def main() -> None:
    """milp-energy."""


@app.command("version")
def show_version() -> None:
    """Muestra la versión de milp-energy y de sus dependencias clave."""
    typer.echo(f"milp-energy {__version__}")
    for pkg in _REPORTED_PACKAGES:
        typer.echo(f"  {pkg} {_pkg_version(pkg)}")


@app.command("validate")
def validate(
    scenario: Annotated[Path, typer.Argument(help="Fichero YAML del escenario.")],
) -> None:
    """Valida un escenario (esquema, unidades, topología, series y rangos) sin optimizar."""
    report = api.validate_scenario_file(scenario)
    for warning in report.warnings:
        typer.echo(f"AVISO: {warning}")
    for error in report.errors:
        typer.echo(f"ERROR: {error}", err=True)
    if not report.ok:
        typer.echo(f"Escenario NO válido: {len(report.errors)} error(es).", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Escenario válido ({len(report.warnings)} aviso(s)).")


@app.command("import-ts")
def import_ts(
    source: Annotated[Path, typer.Argument(help="CSV o Excel con columnas 'nombre [unidad]'.")],
    destination: Annotated[Path, typer.Argument(help="Fichero .parquet de destino.")],
    timezone: Annotated[
        str | None, typer.Option(help="Zona horaria de marcas sin desfase (p. ej. Europe/Madrid).")
    ] = None,
    sep: Annotated[str, typer.Option(help="Separador de columnas del CSV.")] = ",",
    decimal: Annotated[str, typer.Option(help="Separador decimal del CSV.")] = ".",
    sheet: Annotated[
        str | None, typer.Option(help="Hoja del Excel (por defecto la primera).")
    ] = None,
    fill: Annotated[str, typer.Option(help="'none' (error si faltan datos) o 'linear'.")] = "none",
    periods: Annotated[int, typer.Option(help="Número de pasos horarios esperado.")] = 8760,
    source_label: Annotated[str, typer.Option(help="Descripción de la fuente de los datos.")] = "",
) -> None:
    """Importa series horarias, las convierte a unidades internas y las guarda en Parquet."""
    if fill not in ("none", "linear"):
        typer.echo("ERROR: --fill debe ser 'none' o 'linear'.", err=True)
        raise typer.Exit(code=2)
    try:
        path, table = api.import_timeseries_file(
            source,
            destination,
            timezone=timezone,
            sep=sep,
            decimal=decimal,
            sheet=sheet,
            fill="linear" if fill == "linear" else "none",
            periods=periods,
            source_label=source_label,
        )
    except ScenarioValidationError as exc:
        for problem in exc.problems:
            typer.echo(f"ERROR: {problem}", err=True)
        raise typer.Exit(code=1) from exc
    for note in table.meta.notes:
        typer.echo(f"NOTA: {note}")
    typer.echo(f"Guardado {path} ({table.periods} pasos, {len(table.data.columns)} columnas):")
    for name, meta in table.meta.columns.items():
        typer.echo(f"  {name}: {meta.unit_source} -> {meta.unit_internal}")


if __name__ == "__main__":  # pragma: no cover
    app()
