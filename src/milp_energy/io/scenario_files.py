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

PROJECT_FILE = "project.yaml"
STRICT = {"strict_units": True}


@dataclass(frozen=True)
class ScenarioBundle:
    """A scenario together with everything it references, ready for validation."""

    scenario: Scenario
    catalog: Catalog
    timeseries: TimeSeriesTable | None
    scenario_path: Path
    project_root: Path


def find_project_root(scenario_path: Path) -> Path:
    """Nearest ancestor containing ``project.yaml``; else the scenario's directory."""
    scenario_path = scenario_path.resolve()
    for parent in scenario_path.parents:
        if (parent / PROJECT_FILE).is_file():
            return parent
    return scenario_path.parent


def load_scenario(path: Path) -> Scenario:
    """Load a scenario YAML in strict-unit mode. Raises ScenarioValidationError."""
    if not path.is_file():
        raise ScenarioValidationError([f"scenario file not found: {path}"])
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ScenarioValidationError([f"{path.name}: invalid YAML: {exc}"]) from exc
    if not isinstance(raw, dict):
        raise ScenarioValidationError([f"{path.name}: the top level must be a mapping"])
    try:
        return Scenario.model_validate(raw, context=STRICT)
    except ValidationError as exc:
        raise ScenarioValidationError(format_validation_errors(exc, raw)) from exc


def dump_scenario(scenario: Scenario, path: Path) -> None:
    """Write a scenario as YAML with explicit units (re-loadable in strict mode)."""
    data = scenario.model_dump(mode="json", exclude_none=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )


def load_bundle(scenario_path: Path) -> ScenarioBundle:
    """Load scenario, catalogue and time series referenced by ``scenario_path``."""
    scenario = load_scenario(scenario_path)
    root = find_project_root(scenario_path)
    catalog_path = None if scenario.catalog == DEFAULT_CATALOG else root / scenario.catalog
    catalog = load_catalog(catalog_path)
    timeseries = None
    if scenario.timeseries is not None:
        ts_path = root / scenario.timeseries
        if not ts_path.is_file():
            raise ScenarioValidationError([f"timeseries: file not found: {ts_path}"])
        timeseries = load_timeseries(ts_path)
    return ScenarioBundle(scenario, catalog, timeseries, scenario_path.resolve(), root)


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
