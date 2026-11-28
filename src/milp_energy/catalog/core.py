"""Catalogue loading and economic helpers."""

from __future__ import annotations

import math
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


def project_annuity_factor(
    discount_rate: float, lifetime: float, project_lifetime: float | None = None
) -> float:
    """P-ANN-PRJ: equivalent annual capital cost per EUR invested over a project of N years.

    The unit is bought at t = 0 and replaced at n, 2n, ... while k·n < N; the unused share of
    the last unit at N is credited as a straight-line residual value. The present value
    PV = sum_k (1+r)^(-k n) - ((K+1)n - N)/n · (1+r)^(-N) is spread over N years with P-ANN:
    a_prj = PV · a(r, N). With ``project_lifetime`` = ``None`` (or N = n) it is P-ANN.
    """
    if project_lifetime is None:
        return annuity_factor(discount_rate, lifetime)
    if lifetime <= 0 or project_lifetime <= 0:
        raise ValueError("lifetime and project_lifetime must be positive")
    big_n, n, r = project_lifetime, lifetime, discount_rate
    purchases = max(1, math.ceil(big_n / n - 1e-12))  # K + 1 purchases at 0, n, ..., K n
    present = sum(float((1.0 + r) ** (-k * n)) for k in range(purchases))
    residual = (purchases * n - big_n) / n
    present -= residual * float((1.0 + r) ** (-big_n))
    return present * annuity_factor(r, big_n)


def annualised_cost(
    capex: float,
    fom: float,
    discount_rate: float,
    lifetime: float,
    project_lifetime: float | None = None,
) -> float:
    """Annual cost per unit of capacity: a·capex + fom·capex (solph ``ep_costs``, O-CAPEX).

    ``a`` is P-ANN, or P-ANN-PRJ when the project lifetime is given.
    """
    return capex * (project_annuity_factor(discount_rate, lifetime, project_lifetime) + fom)


def _loc(loc: tuple[Any, ...]) -> str:
    return ".".join(str(p) for p in loc) or "<root>"
