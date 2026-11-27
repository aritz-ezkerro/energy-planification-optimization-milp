"""pint-based conversion helpers. See docs/DATA_SCHEMA.md §1 for the unit conventions."""

from __future__ import annotations

import math
from functools import cache
from typing import Any

import pint

from milp_energy.errors import UnitError

#: Spelling used for dimensionless quantities in headers, metadata and serialised values.
DIMENSIONLESS = "-"

_DIMENSIONLESS_SPELLINGS = {"", "-", "1", "dimensionless"}

#: Internal units a time-series column may be stored in (DATA_SCHEMA §4).
SERIES_INTERNAL_UNITS: tuple[str, ...] = (
    "MW",
    "MWh",
    "EUR/MWh",
    "t/MWh",
    "degC",
    DIMENSIONLESS,
)


@cache
def _registry() -> pint.UnitRegistry:
    ureg = pint.UnitRegistry()
    ureg.define("EUR = [currency] = euro")
    return ureg


def _parse_unit(unit: str) -> Any:
    ureg = _registry()
    if unit.strip() in _DIMENSIONLESS_SPELLINGS:
        return ureg.dimensionless
    try:
        return ureg.parse_units(unit)
    except (pint.errors.UndefinedUnitError, pint.errors.DefinitionSyntaxError, ValueError) as exc:
        raise UnitError(f"Unknown unit '{unit}'") from exc
    except Exception as exc:
        raise UnitError(f"Cannot parse unit '{unit}': {exc}") from exc


def to_internal(value: float, unit: str, internal_unit: str) -> float:
    """Convert ``value`` expressed in ``unit`` to ``internal_unit``."""
    ureg = _registry()
    source = _parse_unit(unit)
    target = _parse_unit(internal_unit)
    try:
        converted = ureg.Quantity(value, source).to(target).magnitude
    except pint.errors.DimensionalityError as exc:
        raise UnitError(
            f"Unit '{unit}' is not compatible with expected unit '{internal_unit}'"
        ) from exc
    return float(converted)


def parse_value(raw: Any, internal_unit: str, *, allow_bare: bool = False) -> float:
    """Parse a value such as ``"1100 EUR/kW"`` or ``0.5`` into a float in ``internal_unit``.

    A bare number (int/float, or a string without unit) is accepted only when ``allow_bare``
    is true or the internal unit is dimensionless; it is then taken as already internal.
    """
    if isinstance(raw, bool):
        raise UnitError(f"Expected a quantity in '{internal_unit}', got boolean {raw!r}")
    dimensionless_target = internal_unit.strip() in _DIMENSIONLESS_SPELLINGS
    if isinstance(raw, int | float):
        if allow_bare or dimensionless_target:
            return _finite(float(raw), raw)
        raise UnitError(
            f"Value {raw!r} needs an explicit unit compatible with '{internal_unit}' "
            f"(e.g. '{raw} {internal_unit}')"
        )
    if not isinstance(raw, str):
        raise UnitError(f"Expected a number or a string with unit, got {type(raw).__name__}")

    text = raw.strip()
    number_part, _, unit_part = text.partition(" ")
    try:
        number = float(number_part)
    except ValueError as exc:
        raise UnitError(f"Cannot read a number at the start of {raw!r}") from exc
    unit_part = unit_part.strip()
    if not unit_part:
        if allow_bare or dimensionless_target:
            return _finite(number, raw)
        raise UnitError(f"Value {raw!r} needs an explicit unit compatible with '{internal_unit}'")
    return _finite(to_internal(number, unit_part, internal_unit), raw)


def internal_unit_for_series(unit: str) -> str:
    """Return the internal unit a series given in ``unit`` must be stored in."""
    source = _parse_unit(unit)
    ureg = _registry()
    for candidate in SERIES_INTERNAL_UNITS:
        target = _parse_unit(candidate)
        if ureg.Quantity(1, source).dimensionality == ureg.Quantity(1, target).dimensionality:
            return candidate
    raise UnitError(
        f"Unit '{unit}' is not valid for a time series; expected a unit compatible with one of "
        f"{', '.join(SERIES_INTERNAL_UNITS)}"
    )


def format_quantity(value: float, internal_unit: str) -> str:
    """Serialise an internal value with its unit, losslessly (``repr`` of the float)."""
    if internal_unit.strip() in _DIMENSIONLESS_SPELLINGS:
        return repr(float(value))
    return f"{float(value)!r} {internal_unit}"


def _finite(value: float, raw: Any) -> float:
    if not math.isfinite(value):
        raise UnitError(f"Value {raw!r} is not a finite number")
    return value
