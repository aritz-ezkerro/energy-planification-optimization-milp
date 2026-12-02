"""Variability analysis: one parameter of a scenario changed by a percentage (ADR 0008).

Each case changes exactly ONE parameter by ``percent`` (e.g. electricity price -50 %). It is
resolved into a complete scenario (like a variant, docs/DATA_SCHEMA.md §3) that is solved on
its own and whose results stay linked to the scenario it comes from. Parameters that are time
series (``ts:<column>``) are scaled by writing a scaled copy of the column; constants keep
their unit. The cases of a scenario live in ``scenarios/variability/<scenario>.yaml``.

Pure functions on plain dicts: no Streamlit, no solph, no I/O.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from milp_energy.scenarios.consumptions import (
    ConsumptionSpec,
    demand_id,
    flatten,
    slug,
    split_consumption,
)
from milp_energy.scenarios.overrides import parse_path, set_path

VARIABILITY_DIR = "variability"
SERIES_PREFIX = "ts:"
CONSUMPTION_PREFIX = "consumption:"
ENTITY_PREFIX = "entity:"
_NUMBER = re.compile(r"^\s*(?P<num>[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?)\s*(?P<unit>.*)$")

#: Component fields offered as parameters: field -> Spanish label.
COMPONENT_FIELDS: dict[str, str] = {
    "price": "precio",
    "emission_factor": "factor de emisión",
    "max_power": "potencia máxima",
    "capacity.max": "capacidad máxima nueva",
    "capacity.existing": "capacidad existente",
    "capacity.max_energy": "energía máxima nueva",
}
#: Catalogue costs offered per technology component (set as a component override).
TECH_COST_FIELDS: dict[str, str] = {
    "capex": "CAPEX",
    "capex_energy": "CAPEX de energía",
    "capex_power": "CAPEX de potencia",
}
SCENARIO_FIELDS: dict[str, str] = {
    "economics.co2_price": "Precio del CO₂",
    "economics.discount_rate": "Tasa de descuento",
    "constraints.co2_cap": "Tope de CO₂",
    "constraints.max_investment": "Presupuesto de inversión",
}


class VariabilityCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Parameter key (see :func:`parameters`).
    parameter: str = Field(min_length=1)
    #: Change in percent: -50 halves the parameter, +20 multiplies it by 1.2.
    percent: float

    @field_validator("percent")
    @classmethod
    def _valid(cls, value: float) -> float:
        if value == 0:
            raise ValueError("a change of 0 % gives the same scenario")
        if value <= -100:
            raise ValueError("the change must be greater than -100 %")
        return value

    @property
    def factor(self) -> float:
        return 1.0 + self.percent / 100.0


class VariabilitySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cases: list[VariabilityCase] = Field(default_factory=list)


@dataclass
class ResolvedCase:
    """A case applied to a scenario: the new raw scenario and the series to scale."""

    raw: dict[str, Any]
    #: original column -> (new column, factor).
    scaled_columns: dict[str, tuple[str, float]] = field(default_factory=dict)


def percent_text(percent: float) -> str:
    """``-50`` -> ``"-50"``, ``20`` -> ``"+20"``, ``12.5`` -> ``"+12.5"``."""
    text = f"{percent:+g}"
    return text


def case_name(case: VariabilityCase, parameter_label: str) -> str:
    """Automatic descriptive name, e.g. ``variabilidad_precio_red_elec_-50``."""
    return f"variabilidad_{slug(parameter_label, fallback='p')}_{percent_text(case.percent)}"


def case_scenario_name(base: str, case: VariabilityCase, parameter_label: str) -> str:
    """Identifier-safe scenario name of a case (no ``+`` allowed)."""
    pct = percent_text(case.percent).replace("+", "p").replace("-", "m").replace(".", "_")
    return f"{base}_var_{slug(parameter_label, fallback='p')}_{pct}"[:64]


def case_title(case: VariabilityCase, parameter_label: str) -> str:
    return f"{parameter_label} ({percent_text(case.percent)} %)"


def _get(raw: dict[str, Any], path: str) -> Any:
    node: Any = raw
    for key, item_id in parse_path(path):
        if not isinstance(node, dict):
            return None
        node = node.get(key)
        if item_id is not None:
            items = node if isinstance(node, list) else []
            node = next(
                (x for x in items if isinstance(x, dict) and str(x.get("id")) == item_id), None
            )
    return node


def _scalable(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, int | float):
        return True
    if isinstance(value, str):
        return value.strip().startswith(SERIES_PREFIX) or _NUMBER.match(value) is not None
    return False


def parameters(
    raw: dict[str, Any],
    consumptions: ConsumptionSpec | None = None,
    technologies: dict[str, dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Parameters of a scenario that a case can change: key -> Spanish label.

    ``technologies`` maps catalogue ids to their raw fields (to offer cost parameters).
    """
    out: dict[str, str] = {}
    for path, text in SCENARIO_FIELDS.items():
        if _scalable(_get(raw, path)) and _get(raw, path) != 0:
            out[path] = text
    if consumptions is not None:
        for e in consumptions.entities:
            if len(e.consumptions) > 1:
                out[f"{ENTITY_PREFIX}{e.id}"] = f"Consumo total de {e.name}"
            for c in e.consumptions:
                out[f"{CONSUMPTION_PREFIX}{e.id}/{c.id}"] = f"Consumo {e.name} · {c.name}"
    for comp in raw.get("components") or []:
        if isinstance(comp, dict) and comp.get("type") != "demand":
            out |= _component_parameters(raw, comp, technologies or {})
    return out


def _component_parameters(
    raw: dict[str, Any], comp: dict[str, Any], technologies: dict[str, dict[str, Any]]
) -> dict[str, str]:
    out: dict[str, str] = {}
    cid = str(comp.get("id"))
    name = str(comp.get("description") or cid)
    for f, text in COMPONENT_FIELDS.items():
        path = f"components[{cid}].{f}"
        value = _get(raw, path)
        if _scalable(value) and value != 0:
            out[path] = f"{text.capitalize()} · {name}"
    tech = technologies.get(str(comp.get("technology")))
    for f, text in TECH_COST_FIELDS.items():
        if tech and tech.get(f) is not None:
            out[f"components[{cid}].overrides.{f}"] = f"{text} · {name}"
    return out


def _scale_value(value: Any, factor: float) -> Any:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value) * factor
    match = _NUMBER.match(str(value))
    if match is None:
        raise ValueError(f"'{value}' is not a number with a unit")
    number = float(match["num"]) * factor
    unit = match["unit"].strip()
    return f"{number:.10g} {unit}".strip()


def apply_case(
    raw: dict[str, Any],
    case: VariabilityCase,
    *,
    consumptions: ConsumptionSpec | None = None,
    technologies: dict[str, dict[str, Any]] | None = None,
    suffix: str = "var",
) -> ResolvedCase:
    """The scenario with the parameter of ``case`` multiplied by ``case.factor``.

    Raises ValueError if the parameter does not exist or cannot be scaled.
    """
    out = copy.deepcopy(raw)
    factor = case.factor
    key = case.parameter
    scaled: dict[str, tuple[str, float]] = {}
    if key.startswith(CONSUMPTION_PREFIX) or key.startswith(ENTITY_PREFIX):
        for column in _consumption_columns(key, consumptions):
            scaled[column] = (f"{column}__{suffix}", factor)
            for comp in out.get("components") or []:
                if isinstance(comp, dict) and comp.get("profile") == f"{SERIES_PREFIX}{column}":
                    comp["profile"] = f"{SERIES_PREFIX}{column}__{suffix}"
        return ResolvedCase(out, scaled)
    if ".overrides." in key:
        path, tech_field = key.rsplit(".", 1)
        comp = _get(out, path.removesuffix(".overrides"))
        if not isinstance(comp, dict):
            raise ValueError(f"parameter '{key}': component not found")
        current = (comp.get("overrides") or {}).get(tech_field)
        if current is None:
            current = ((technologies or {}).get(str(comp.get("technology"))) or {}).get(tech_field)
        if current is None:
            raise ValueError(f"parameter '{key}': the technology has no '{tech_field}'")
        comp.setdefault("overrides", {})
        comp["overrides"] = {
            **(comp.get("overrides") or {}),
            tech_field: _scale_value(current, factor),
        }
        return ResolvedCase(out, scaled)
    current = _get(out, key)
    if not _scalable(current):
        raise ValueError(f"parameter '{key}' has no numeric value to change")
    if isinstance(current, str) and current.strip().startswith(SERIES_PREFIX):
        column = current.strip()[len(SERIES_PREFIX) :]
        new_column = f"{column}__{suffix}"
        scaled[column] = (new_column, factor)
        set_path(out, key, f"{SERIES_PREFIX}{new_column}")
    else:
        set_path(out, key, _scale_value(current, factor))
    return ResolvedCase(out, scaled)


def _consumption_columns(key: str, consumptions: ConsumptionSpec | None) -> list[str]:
    """Demand columns of an entity or of one consumption as the user wrote it (the stored
    spec): a heat consumption of a type with subtypes covers the demand of every subtype."""
    if consumptions is None:
        raise ValueError(f"parameter '{key}': the scenario has no consumptions")
    if key.startswith(ENTITY_PREFIX):
        entity = flatten(consumptions).entity(key[len(ENTITY_PREFIX) :])
        if entity is None:
            raise ValueError(f"parameter '{key}': entity not found")
        return [demand_id(entity, c) for c in entity.consumptions]
    entity_id, _, consumption_id = key[len(CONSUMPTION_PREFIX) :].partition("/")
    entity = consumptions.entity(entity_id)
    match = [c for c in (entity.consumptions if entity else []) if c.id == consumption_id]
    if entity is None or not match:
        raise ValueError(f"parameter '{key}': consumption not found")
    flat = flatten(consumptions).entity(entity_id)
    if flat is None:  # flatten keeps every entity: never happens
        raise ValueError(f"parameter '{key}': entity not found")
    # a consumption flatten did not split keeps its id; a split one is replaced by its parts
    ids = ({match[0].id} & {c.id for c in flat.consumptions}) or {
        split_consumption(entity, match[0], s).id for s in entity.subtypes
    }
    return [demand_id(flat, c) for c in flat.consumptions if c.id in ids]
