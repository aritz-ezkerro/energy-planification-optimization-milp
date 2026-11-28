"""Quantities in the forms: a number plus a unit that is fixed or chosen from a closed list.

Units are never typed (ADR 0009). Values are written to the YAML as ``"<number> <unit>"`` and
converted to internal units when the scenario is read (DATA_SCHEMA.md §1), so the forms need
no conversion of their own. One widget for every page, so the unit lists live in one place.
"""

from __future__ import annotations

import re
from typing import Any

import streamlit as st

#: Unit choices of each kind of quantity; the first one is the default.
UNITS: dict[str, list[str]] = {
    "price": ["EUR/MWh", "EUR/kWh"],
    "emission_factor": ["t/MWh", "kg/MWh", "kg/kWh"],
    "power": ["MW", "kW"],
    "energy": ["MWh", "kWh"],
    "money": ["EUR"],
    "co2_price": ["EUR/t"],
    "co2_mass": ["t", "kt"],
    "duration": ["s", "min", "h"],
    "capex": ["EUR/kW", "EUR/MW"],
    "capex_energy": ["EUR/kWh", "EUR/MWh"],
    "fom": ["%/a"],
    "vom": ["EUR/MWh"],
    "lifetime": ["a"],
    "temperature": ["degC"],
    "per_hour": ["1/h", "%/h"],
}
#: How a unit is shown (the value saved keeps the unit code on the left).
UNIT_DISPLAY: dict[str, str] = {
    "degC": "°C",
    "a": "años",
    "%/a": "% al año",
    "t": "tCO₂",
    "kt": "ktCO₂",
    "EUR/t": "EUR/tCO₂",
    "t/MWh": "tCO₂/MWh",
    "kg/MWh": "kgCO₂/MWh",
    "kg/kWh": "kgCO₂/kWh",
}


def unit_label(unit: str) -> str:
    return UNIT_DISPLAY.get(unit, unit)


_NUMBER = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*)$")


def split(value: Any) -> tuple[float | None, str | None]:
    """``"45 EUR/MWh"`` -> (45.0, "EUR/MWh"); a bare number -> (number, None); else (None, None)."""
    if isinstance(value, bool) or value is None:
        return None, None
    if isinstance(value, int | float):
        return float(value), None
    match = _NUMBER.match(str(value))
    if match is None:
        return None, None
    return float(match.group(1)), (match.group(2).strip() or None)


def quantity_input(
    label: str,
    current: Any,
    kind: str,
    *,
    key: str,
    help: str | None = None,
    min_value: float | None = 0.0,
    container: Any = None,
    disabled: bool = False,
) -> str | None:
    """Number and unit for a quantity of ``kind`` (see :data:`UNITS`); ``None`` when empty.

    With one possible unit it goes in the label («Precio del CO₂ (EUR/tCO₂)»); with several,
    a closed list next to the number. A unit found in the file but not in the list is offered
    too, so opening a form never changes a value. Units are shown with :func:`unit_label`.
    """
    target = container if container is not None else st
    value, unit = split(current)
    choices = list(UNITS[kind])
    if unit and unit not in choices:
        choices.append(unit)
    unit = unit or choices[0]
    if len(choices) == 1:
        number = target.number_input(
            f"{label} ({unit_label(unit)})",
            value=value,
            min_value=min_value,
            format="%g",
            placeholder="vacío",
            key=key,
            help=help,
            disabled=disabled,
        )
        chosen = unit
    else:
        c1, c2 = target.columns([3, 1], vertical_alignment="bottom")
        number = c1.number_input(
            label,
            value=value,
            min_value=min_value,
            format="%g",
            placeholder="vacío",
            key=key,
            help=help,
            disabled=disabled,
        )
        chosen = c2.selectbox(
            "Unidad",
            choices,
            index=choices.index(unit),
            format_func=unit_label,
            key=f"{key}:unit",
            label_visibility="collapsed",
            disabled=disabled,
        )
    if number is None:
        return None
    return f"{float(number):g} {chosen}"


def number_input(
    label: str,
    current: Any,
    *,
    key: str,
    help: str | None = None,
    min_value: float | None = 0.0,
    integer: bool = False,
    container: Any = None,
    disabled: bool = False,
    percent: bool = False,
) -> float | int | None:
    """A dimensionless number (COP, fraction, count); ``None`` when empty.

    With ``percent`` a fraction is shown and typed as a percentage («Rendimiento (%)») and
    returned as the fraction again, so the saved value does not change.
    """
    target = container if container is not None else st
    value, _ = split(current)
    if integer:
        number = target.number_input(
            label,
            value=None if value is None else int(value),
            min_value=None if min_value is None else int(min_value),
            step=1,
            placeholder="vacío",
            key=key,
            help=help,
            disabled=disabled,
        )
        return None if number is None else int(number)
    scale = 100.0 if percent else 1.0
    number = target.number_input(
        f"{label} (%)" if percent else label,
        value=None if value is None else round(value * scale, 10),
        min_value=min_value,
        format="%g",
        placeholder="vacío",
        key=key,
        help=help,
        disabled=disabled,
    )
    if number is None:
        return None
    return round(float(number) / scale, 12) if percent else float(number)
