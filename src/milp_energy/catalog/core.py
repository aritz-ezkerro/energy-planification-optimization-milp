"""Catalogue loading and economic helpers."""

from __future__ import annotations

from importlib.resources import as_file, files
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from milp_energy.domain import Catalog, Technology, TechnologyComponent
from milp_energy.errors import ScenarioValidationError

STRICT = {"strict_units": True}


def default_catalog_path() -> Path:
    """Path of the catalogue shipped with the package."""
    resource = files("milp_energy.catalog") / "data" / "technologies.yaml"
    with as_file(resource) as path:
        return Path(path)


def load_catalog(path: Path | None = None) -> Catalog:
    """Load and validate a catalogue YAML (units mandatory). ``None`` loads the default one."""
    path = path or default_catalog_path()
    if not path.is_file():
        raise ScenarioValidationError([f"catalog: file not found: {path}"])
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        return Catalog.model_validate(raw, context=STRICT)
    except ValidationError as exc:
        raise ScenarioValidationError(
            [f"catalog {path.name}: {_loc(e['loc'])}: {e['msg']}" for e in exc.errors()]
        ) from exc


def resolve_technology(catalog: Catalog, component: TechnologyComponent) -> Technology:
    """Return the catalogue technology of ``component`` with its ``overrides`` applied."""
    tech = catalog.technologies.get(component.technology)
    if tech is None:
        raise ScenarioValidationError(
            [
                f"component '{component.id}': technology '{component.technology}' "
                f"not found in catalog"
            ]
        )
    if tech.category is not component.technology_category:
        raise ScenarioValidationError(
            [
                f"component '{component.id}' (type '{component.type}') needs a technology of "
                f"category '{component.technology_category}', but '{component.technology}' is "
                f"'{tech.category}'"
            ]
        )
    if not component.overrides:
        return tech
    merged: dict[str, Any] = tech.model_dump(mode="json", exclude_none=True)
    merged.update(component.overrides)
    try:
        return Technology.model_validate(merged, context=STRICT)
    except ValidationError as exc:
        raise ScenarioValidationError(
            [
                f"component '{component.id}': overrides: {_loc(e['loc'])}: {e['msg']}"
                for e in exc.errors()
            ]
        ) from exc


def annuity_factor(discount_rate: float, lifetime: float) -> float:
    """P-ANN: r(1+r)^n / ((1+r)^n - 1), or 1/n when r = 0."""
    if lifetime <= 0:
        raise ValueError("lifetime must be positive")
    if discount_rate < 0:
        raise ValueError("discount_rate must be non-negative")
    if discount_rate == 0:
        return 1.0 / lifetime
    growth = float((1.0 + discount_rate) ** lifetime)
    return discount_rate * growth / (growth - 1.0)


def annualised_cost(capex: float, fom: float, discount_rate: float, lifetime: float) -> float:
    """Annual cost per unit of capacity: a·capex + fom·capex (solph ``ep_costs``, O-CAPEX)."""
    return capex * (annuity_factor(discount_rate, lifetime) + fom)


def _loc(loc: tuple[Any, ...]) -> str:
    return ".".join(str(p) for p in loc) or "<root>"
