"""Command-line interface. Thin layer over milp_energy.api; user-facing text in Spanish."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated

import typer

from milp_energy import __version__, api
from milp_energy.errors import MilpEnergyError, ScenarioValidationError
from milp_energy.io import find_project_root
from milp_energy.jobs import RunStatus
from milp_energy.scenarios.templates import TEMPLATES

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


#: Exit codes of ``run``: 0 = optimal/feasible solution without slack.
EXIT_CODES = {
    RunStatus.SUCCEEDED: 0,
    RunStatus.SUCCEEDED_WITH_SLACK: 3,
    RunStatus.SUCCEEDED_SUBOPTIMAL: 6,
    RunStatus.INFEASIBLE: 4,
    RunStatus.FAILED: 5,
}


@app.command("init")
def init(
    project: Annotated[Path, typer.Argument(help="Carpeta del proyecto nuevo.")],
    template: Annotated[
        str | None,
        typer.Option(help="Plantilla con datos sintéticos: 'building' o 'district'."),
    ] = None,
    name: Annotated[str, typer.Option(help="Nombre del proyecto.")] = "",
) -> None:
    """Crea un proyecto (project.yaml, scenarios/, timeseries/, results/)."""
    if template is not None and template not in TEMPLATES:
        typer.echo(f"ERROR: --template debe ser uno de {', '.join(TEMPLATES)}.", err=True)
        raise typer.Exit(code=2)
    try:
        created = api.create_project(
            project,
            template=template,  # narrowed by the TEMPLATES check above
            name=name,
        )
    except MilpEnergyError as exc:
        typer.echo(f"ERROR: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Proyecto creado en {project}:")
    for path in created:
        typer.echo(f"  {path}")


@app.command("run")
def run(
    scenario: Annotated[Path, typer.Argument(help="Fichero YAML del escenario.")],
    run_id: Annotated[
        str | None, typer.Option(help="Id de ejecución ya registrado (uso interno de jobs).")
    ] = None,
    point: Annotated[
        int | None, typer.Option(help="Punto de un barrido (0, 1, ...), si el fichero es uno.")
    ] = None,
) -> None:
    """Valida, optimiza y guarda los resultados en results/<run_id>/ (escenario o variante)."""
    try:
        summary = api.run_scenario(scenario, run_id=run_id, point=point)
    except ScenarioValidationError as exc:
        for problem in exc.problems:
            typer.echo(f"ERROR: {problem}", err=True)
        typer.echo("Escenario NO válido: no se ha ejecutado.", err=True)
        raise typer.Exit(code=1) from exc
    _print_summary(summary)
    code = EXIT_CODES.get(summary.status, 5)
    if code:
        raise typer.Exit(code=code)


@app.command()
def sweep(
    sweep_file: Annotated[
        Path, typer.Argument(help="Fichero YAML del barrido (scenarios/sweeps/).")
    ],
) -> None:
    """Optimiza todos los puntos de un barrido, uno tras otro, y resume sus KPIs."""
    try:
        summaries = api.run_sweep(sweep_file)
    except ScenarioValidationError as exc:
        for problem in exc.problems:
            typer.echo(f"ERROR: {problem}", err=True)
        typer.echo("Barrido NO válido: no se ha ejecutado.", err=True)
        raise typer.Exit(code=1) from exc
    for label, summary in zip(api.sweep_points(sweep_file), summaries, strict=True):
        typer.echo(f"--- {label}")
        _print_summary(summary)
    code = max(EXIT_CODES.get(s.status, 5) for s in summaries)
    if code:
        raise typer.Exit(code=code)


def _print_summary(summary: api.RunSummary) -> None:
    for warning in summary.warnings:
        typer.echo(f"AVISO: {warning}")
    typer.echo(f"Ejecución {summary.run_id}: {summary.status}")
    if summary.message:
        typer.echo(f"  {summary.message}")
    if summary.objective is not None:
        gap = f"{summary.gap:.2%}" if summary.gap is not None else "n/d"
        typer.echo(f"  Objetivo: {summary.objective:,.2f} EUR (gap {gap})")
    cost = summary.kpis.get("K-COST", {})
    co2 = summary.kpis.get("K-CO2", {})
    if cost:
        typer.echo(f"  Coste total anualizado: {cost['annualised_EUR_per_a']:,.2f} EUR/a")
    if co2:
        typer.echo(f"  Emisiones: {co2['annualised_t_per_a']:,.2f} tCO2eq/a")
    typer.echo(f"  Resultados: {summary.run_dir}")


@app.command("list-runs")
def list_runs(
    project: Annotated[Path, typer.Argument(help="Carpeta del proyecto.")] = Path(),
    limit: Annotated[int, typer.Option(help="Número máximo de ejecuciones.")] = 20,
) -> None:
    """Lista las ejecuciones registradas en runs.sqlite (las más recientes primero)."""
    root = find_project_root(project / "project.yaml") if project.is_dir() else project
    records = api.list_runs(root, limit=limit)
    if not records:
        typer.echo("No hay ejecuciones registradas.")
        return
    typer.echo(f"{'run_id':<34} {'estado':<22} {'objetivo (EUR)':>16} {'gap':>7}  escenario")
    for r in records:
        objective = f"{r.objective:,.0f}" if r.objective is not None else "-"
        gap = f"{r.mip_gap:.2%}" if r.mip_gap is not None else "-"
        typer.echo(f"{r.run_id:<34} {r.status!s:<22} {objective:>16} {gap:>7}  {r.scenario}")


@app.command("export")
def export(
    run_id: Annotated[str, typer.Argument(help="Id de la ejecución.")],
    destination: Annotated[Path, typer.Argument(help="Carpeta de destino.")],
    project: Annotated[Path, typer.Option(help="Carpeta del proyecto.")] = Path(),
    fmt: Annotated[str, typer.Option("--format", help="'xlsx' o 'csv'.")] = "xlsx",
) -> None:
    """Exporta los resultados de una ejecución a Excel o CSV."""
    if fmt not in ("xlsx", "csv"):
        typer.echo("ERROR: --format debe ser 'xlsx' o 'csv'.", err=True)
        raise typer.Exit(code=2)
    try:
        written = api.export_run_files(project, run_id, destination, fmt=fmt)
    except MilpEnergyError as exc:
        typer.echo(f"ERROR: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    for path in written:
        typer.echo(f"Escrito {path}")


if __name__ == "__main__":  # pragma: no cover
    app()
