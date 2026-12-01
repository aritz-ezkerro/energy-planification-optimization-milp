"""Annotated float types carrying an internal unit, and time-series references.

Validation modes (pydantic validation ``context``):

* ``{"strict_units": True}`` — used when loading user YAML (``milp_energy.io``): every value
  must carry an explicit unit, except fields declared ``allow_bare`` (fractions, years, counts)
  and dimensionless fields. This implements the rule of docs/DATA_SCHEMA.md §1.
* default (no context) — programmatic construction: bare numbers are taken as already being
  in the internal unit. Strings with units are still parsed and converted.

JSON serialisation writes ``"<repr(float)> <unit>"`` so that a dump can be re-loaded in strict mode.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    ValidationInfo,
)

from milp_energy.errors import UnitError
from milp_energy.units import DIMENSIONLESS, format_quantity, parse_value

SERIES_PREFIX = "ts:"


class SeriesRef(BaseModel):
    """Reference to a column of the scenario time-series table (``ts:<column>`` in YAML)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    column: str = Field(min_length=1)
    #: Internal unit the referenced column must have.
    unit: str

    def __str__(self) -> str:
        return f"{SERIES_PREFIX}{self.column}"


def _strict(info: ValidationInfo) -> bool:
    return bool((info.context or {}).get("strict_units", False))


def _parser(unit: str, *, allow_bare: bool = False, allow_series: bool = False) -> BeforeValidator:
    def _parse(raw: Any, info: ValidationInfo) -> Any:
        if isinstance(raw, SeriesRef):
            if not allow_series:
                raise ValueError("a time-series reference is not allowed here")
            return raw
        if isinstance(raw, str) and raw.strip().startswith(SERIES_PREFIX):
            if not allow_series:
                raise ValueError(f"'{raw}': a time-series reference is not allowed here")
            column = raw.strip()[len(SERIES_PREFIX) :].strip()
            if not column:
                raise ValueError(f"'{raw}': missing column name after '{SERIES_PREFIX}'")
            return SeriesRef(column=column, unit=unit)
        bare_ok = allow_bare or not _strict(info)
        try:
            return parse_value(raw, unit, allow_bare=bare_ok)
        except UnitError as exc:  # pydantic only wraps ValueError/AssertionError
            raise ValueError(str(exc)) from exc

    return BeforeValidator(_parse)


def _serializer(unit: str) -> PlainSerializer:
    def _serialize(value: Any) -> Any:
        if isinstance(value, SeriesRef):
            return str(value)
        return format_quantity(float(value), unit)

    return PlainSerializer(_serialize, when_used="json")


# --- Shared aliases (internal units, docs/DATA_SCHEMA.md §1) -------------------------------
# Range checks for the *OrSeries forms are done in milp_energy.validation (they depend on role).
Power = Annotated[float, _parser("MW"), _serializer("MW"), Field(ge=0)]
Energy = Annotated[float, _parser("MWh"), _serializer("MWh"), Field(ge=0)]
Money = Annotated[float, _parser("EUR"), _serializer("EUR"), Field(ge=0)]
Emissions = Annotated[float, _parser("t"), _serializer("t"), Field(ge=0)]
Area = Annotated[float, _parser("m**2"), _serializer("m**2"), Field(ge=0)]
Fraction = Annotated[float, _parser(DIMENSIONLESS), _serializer(DIMENSIONLESS), Field(ge=0, le=1)]
PositiveFactor = Annotated[float, _parser(DIMENSIONLESS), _serializer(DIMENSIONLESS), Field(gt=0)]
Years = Annotated[float, _parser("a", allow_bare=True), _serializer("a"), Field(gt=0)]
PerYear = Annotated[float, _parser("1/a", allow_bare=True), _serializer("1/a"), Field(ge=0)]
PerHour = Annotated[float, _parser("1/h", allow_bare=True), _serializer("1/h"), Field(ge=0)]
CostPerPower = Annotated[float, _parser("EUR/MW"), _serializer("EUR/MW"), Field(ge=0)]
CostPerEnergy = Annotated[float, _parser("EUR/MWh"), _serializer("EUR/MWh"), Field(ge=0)]
CostPerTonne = Annotated[float, _parser("EUR/t"), _serializer("EUR/t"), Field(ge=0)]
Temperature = Annotated[float, _parser("degC"), _serializer("degC")]
Seconds = Annotated[float, _parser("s"), _serializer("s"), Field(gt=0)]
Hours = Annotated[float, _parser("h"), _serializer("h"), Field(gt=0)]

PriceOrSeries = Annotated[
    float | SeriesRef, _parser("EUR/MWh", allow_series=True), _serializer("EUR/MWh")
]
EmissionFactorOrSeries = Annotated[
    float | SeriesRef, _parser("t/MWh", allow_series=True), _serializer("t/MWh")
]
PowerOrSeries = Annotated[float | SeriesRef, _parser("MW", allow_series=True), _serializer("MW")]
ProfileOrSeries = Annotated[
    float | SeriesRef, _parser(DIMENSIONLESS, allow_series=True), _serializer(DIMENSIONLESS)
]
