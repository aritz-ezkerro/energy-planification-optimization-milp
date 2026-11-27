"""Unit parsing and conversion to internal units (MW, MWh, EUR, tCO2eq) with pint.

Used only at the input/output boundary (ADR 0005). Nothing downstream of the domain model
converts units: every float stored in the domain is already in its internal unit.
"""

from milp_energy.units.core import (
    DIMENSIONLESS,
    SERIES_INTERNAL_UNITS,
    format_quantity,
    internal_unit_for_series,
    parse_value,
    to_internal,
)

__all__ = [
    "DIMENSIONLESS",
    "SERIES_INTERNAL_UNITS",
    "format_quantity",
    "internal_unit_for_series",
    "parse_value",
    "to_internal",
]
