"""Command-line interface. Thin layer over milp_energy.api (commands are added from phase 1 on)."""

from importlib.metadata import PackageNotFoundError, version

import typer

from milp_energy import __version__

app = typer.Typer(
    help="milp-energy: optimización MILP de sistemas energéticos.", no_args_is_help=True
)

_REPORTED_PACKAGES = ("oemof.solph", "pyomo", "highspy", "pydantic", "pandas")


def _pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "no instalado"


@app.command("version")
def show_version() -> None:
    """Muestra la versión de milp-energy y de sus dependencias clave."""
    typer.echo(f"milp-energy {__version__}")
    for pkg in _REPORTED_PACKAGES:
        typer.echo(f"  {pkg} {_pkg_version(pkg)}")


@app.callback()
def main() -> None:
    """milp-energy."""


if __name__ == "__main__":  # pragma: no cover
    app()
