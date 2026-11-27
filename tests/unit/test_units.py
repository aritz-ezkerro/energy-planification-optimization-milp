import math

import pytest

from milp_energy.errors import UnitError
from milp_energy.units import (
    DIMENSIONLESS,
    format_quantity,
    internal_unit_for_series,
    parse_value,
    to_internal,
)


@pytest.mark.parametrize(
    ("raw", "unit", "expected"),
    [
        ("1100 EUR/kW", "EUR/MW", 1_100_000.0),
        ("300 EUR/kWh", "EUR/MWh", 300_000.0),
        ("1.5 %/a", "1/a", 0.015),
        ("0.25 kg/kWh", "t/MWh", 0.25),
        ("200 kW", "MW", 0.2),
        ("55 degC", "degC", 55.0),
        ("300 K", "degC", 26.85),
        ("10 min", "s", 600.0),
        ("1e5 EUR/MWh", "EUR/MWh", 1e5),
        ("80 EUR/t", "EUR/t", 80.0),
        ("  5   MW ", "MW", 5.0),
    ],
)
def test_parse_value_converts_to_internal(raw: str, unit: str, expected: float) -> None:
    assert parse_value(raw, unit) == pytest.approx(expected)


def test_bare_numbers_need_explicit_permission() -> None:
    with pytest.raises(UnitError, match="explicit unit"):
        parse_value(5, "MW")
    with pytest.raises(UnitError, match="explicit unit"):
        parse_value("5", "MW")
    assert parse_value(5, "MW", allow_bare=True) == 5.0
    assert parse_value("25", "a", allow_bare=True) == 25.0


def test_dimensionless_accepts_bare_numbers() -> None:
    assert parse_value(0.5, DIMENSIONLESS) == 0.5
    assert parse_value("0.95", DIMENSIONLESS) == 0.95


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("5 MWh", "not compatible"),
        ("5 furlongs_per_fortnight", "Unknown unit"),
        ("abc MW", "Cannot read a number"),
        (True, "boolean"),
        ([5], "Expected a number"),
        (math.inf, "not a finite"),
    ],
)
def test_parse_value_errors(raw: object, message: str) -> None:
    with pytest.raises(UnitError, match=message):
        parse_value(raw, "MW", allow_bare=True)


@pytest.mark.parametrize(
    ("unit", "internal"),
    [
        ("kW", "MW"),
        ("GW", "MW"),
        ("kWh", "MWh"),
        ("EUR/kWh", "EUR/MWh"),
        ("kg/kWh", "t/MWh"),
        ("degF", "degC"),
        ("-", DIMENSIONLESS),
        ("", DIMENSIONLESS),
    ],
)
def test_internal_unit_for_series(unit: str, internal: str) -> None:
    assert internal_unit_for_series(unit) == internal


def test_internal_unit_for_series_rejects_other_dimensions() -> None:
    with pytest.raises(UnitError, match="not valid for a time series"):
        internal_unit_for_series("EUR")


def test_offset_units_convert_affinely() -> None:
    assert to_internal(32.0, "degF", "degC") == pytest.approx(0.0)
    assert to_internal(212.0, "degF", "degC") == pytest.approx(100.0)


def test_format_quantity_round_trips() -> None:
    value = 1_100_000.0 / 3
    assert parse_value(format_quantity(value, "EUR/MW"), "EUR/MW") == value
    assert format_quantity(0.5, DIMENSIONLESS) == "0.5"
