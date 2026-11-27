"""milp_energy: local MILP optimisation of energy-system decarbonisation on top of oemof.solph."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("milp-energy")
except PackageNotFoundError:  # pragma: no cover - only when running from a raw checkout
    __version__ = "0.0.0"

__all__ = ["__version__"]
