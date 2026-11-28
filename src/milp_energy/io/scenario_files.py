"""Scenario YAML loading/saving and project path resolution (docs/ARCHITECTURE.md §4)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from milp_energy.catalog import load_catalog
from milp_energy.domain import DEFAULT_CATALOG, Catalog, Scenario, TimeSeriesTable
from milp_energy.errors import ScenarioValidationError
from milp_energy.io.timeseries import load_timeseries
from milp_energy.scenarios.overrides import resolve_raw

PROJECT_FILE = "project.yaml"
#: Key of the project economic life in ``project.yaml`` (years, P-ANN-PRJ).
PROJECT_LIFETIME_KEY = "lifetime"
STRICT = {"strict_units": True}


@dataclass(frozen=True)
class ScenarioBundle:
    """A scenario together with everything it references, ready for validation."""

    scenario: Scenario
    catalog: Catalog
    timeseries: TimeSeriesTable | None
    scenario_path: Path
    project_root: Path
    #: Sweep point (0-based) when ``scenario_path`` is a sweep file.
    point: int | None = None


def find_project_root(scenario_path: Path) -> Path:
    """Nearest ancestor containing ``project.yaml``; else the scenario's directory."""
    scenario_path = scenario_path.resolve()
    for parent in scenario_path.parents:
        if (parent / PROJECT_FILE).is_file():
            return parent
    return scenario_path.parent


def load_scenario(path: Path, point: int | None = None) -> Scenario:
    """Load a scenario YAML in strict-unit mode. Raises ScenarioValidationError.

    Variant and sweep files (with a ``base`` key) are resolved first; a sweep needs ``point``.
    """
    raw = inherit_project_settings(resolve_raw(path, point), find_project_root(path))
    try:
        return Scenario.model_validate(raw, context=STRICT)
    except ValidationError as exc:
        raise ScenarioValidationError(format_validation_errors(exc, raw)) from exc


def read_project_file(root: Path) -> dict[str, Any]:
    """``project.yaml`` of a project as a dict (empty if missing or not a mapping)."""
    path = root / PROJECT_FILE
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def inherit_project_settings(raw: dict[str, Any], root: Path) -> dict[str, Any]:
    """Copy the project-wide settings into a raw scenario that does not set them.

    Today only the economic life of the project (``project.yaml: lifetime`` ->
    ``economics.project_lifetime``, P-ANN-PRJ); a scenario value wins.
    """
    lifetime = read_project_file(root).get(PROJECT_LIFETIME_KEY)
    economics = raw.get("economics")
    if lifetime is None or (isinstance(economics, dict) and "project_lifetime" in economics):
        return raw
    out = dict(raw)
    out["economics"] = {
        **(economics if isinstance(economics, dict) else {}),
        "project_lifetime": lifetime,
    }
    return out


def dump_scenario(scenario: Scenario, path: Path) -> None:
    """Write a scenario as YAML with explicit units (re-loadable in strict mode)."""
    data = scenario.model_dump(mode="json", exclude_none=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )


def load_bundle(scenario_path: Path, point: int | None = None) -> ScenarioBundle:
    """Load scenario, catalogue and time series referenced by ``scenario_path``."""
    scenario = load_scenario(scenario_path, point)
    root = find_project_root(scenario_path)
    catalog_path = None if scenario.catalog == DEFAULT_CATALOG else root / scenario.catalog
    catalog = load_catalog(catalog_path)
    timeseries = None
    if scenario.timeseries is not None:
        ts_path = root / scenario.timeseries
        if not ts_path.is_file():
            raise ScenarioValidationError([f"timeseries: file not found: {ts_path}"])
        timeseries = load_timeseries(ts_path)
    return ScenarioBundle(scenario, catalog, timeseries, scenario_path.resolve(), root, point)


def format_validation_errors(exc: ValidationError, raw: dict[str, Any]) -> list[str]:
    """Turn pydantic errors into readable lines, naming components by id."""
    messages: list[str] = []
    for err in exc.errors():
        loc = list(err["loc"])
        label = _format_loc(loc, raw)
        messages.append(f"{label}: {err['msg']}")
    return messages


def _format_loc(loc: list[Any], raw: dict[str, Any]) -> str:
    if len(loc) >= 2 and loc[0] in ("components", "buses") and isinstance(loc[1], int):
        items = raw.get(loc[0]) or []
        item = items[loc[1]] if loc[1] < len(items) and isinstance(items[loc[1]], dict) else {}
        name = f"{loc[0]}[{item.get('id', loc[1])}]"
        rest = loc[2:]
        # Drop the discriminator tag pydantic inserts for tagged unions.
        if rest and rest[0] == item.get("type"):
            rest = rest[1:]
        return ".".join([name, *(str(p) for p in rest)])
    return ".".join(str(p) for p in loc) or "<root>"
