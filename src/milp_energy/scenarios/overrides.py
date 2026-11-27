"""Scenario variants (path overrides) and parameter sweeps (docs/DATA_SCHEMA.md §3).

A *derived* scenario file has a ``base`` key: it names a base scenario (relative to the file)
and either a set of ``overrides`` (a variant) or a ``parameter`` with a list of ``values`` (a
sweep, one scenario per value). Both resolve to a plain raw scenario dict, which the rest of
the pipeline validates and solves as usual. Pure functions on dicts: no solver, no I/O except
reading the YAML files involved.

Override paths use dots, and ``name[<id>]`` to pick the item with that id from a list, e.g.
``constraints.co2_cap`` or ``components[pv].capacity.max``.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from milp_energy.errors import ScenarioValidationError

VARIANTS_DIR = "variants"
SWEEPS_DIR = "sweeps"
_MAX_DEPTH = 5
_SEGMENT = re.compile(r"^(?P<key>[A-Za-z_][A-Za-z0-9_]*)(\[(?P<id>[^\]]+)\])?$")
_NAME = r"^[A-Za-z][A-Za-z0-9_\-]*$"


class VariantSpec(BaseModel):
    """``scenarios/variants/<name>.yaml``: a base scenario plus path overrides."""

    model_config = ConfigDict(extra="forbid")

    base: str = Field(min_length=1)
    name: str = Field(pattern=_NAME, max_length=64)
    description: str = ""
    overrides: dict[str, Any] = Field(default_factory=dict)


class SweepSpec(BaseModel):
    """``scenarios/sweeps/<name>.yaml``: one scenario per value of ``parameter``."""

    model_config = ConfigDict(extra="forbid")

    base: str = Field(min_length=1)
    name: str = Field(pattern=_NAME, max_length=60)
    description: str = ""
    parameter: str = Field(min_length=1)
    values: list[Any] = Field(min_length=1)
    #: Overrides applied to every point before the swept parameter.
    overrides: dict[str, Any] = Field(default_factory=dict)


def parse_path(path: str) -> list[tuple[str, str | None]]:
    """``"components[pv].capacity.max"`` -> ``[("components", "pv"), ("capacity", None), ...]``."""
    segments = []
    for part in path.split("."):
        match = _SEGMENT.match(part.strip())
        if match is None:
            raise ValueError(f"invalid override path '{path}' (segment '{part}')")
        segments.append((match["key"], match["id"]))
    return segments


def set_path(raw: dict[str, Any], path: str, value: Any) -> None:
    """Set ``value`` at ``path`` in place; missing mappings are created, list ids must exist."""
    segments = parse_path(path)
    node: Any = raw
    for i, (key, item_id) in enumerate(segments):
        last = i == len(segments) - 1
        if not isinstance(node, dict):
            raise ValueError(f"'{path}': '{key}' is not inside a mapping")
        if item_id is None:
            if last:
                node[key] = value
                return
            if node.get(key) is None:  # missing or explicit null: start an empty mapping
                node[key] = {}
            node = node[key]
            continue
        items = node.get(key)
        if not isinstance(items, list):
            raise ValueError(f"'{path}': '{key}' is not a list")
        match = [x for x in items if isinstance(x, dict) and str(x.get("id")) == item_id]
        if not match:
            raise ValueError(f"'{path}': no item with id '{item_id}' in '{key}'")
        if last:
            raise ValueError(f"'{path}': must name a field of '{key}[{item_id}]'")
        node = match[0]


def apply_overrides(raw: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """A deep copy of ``raw`` with ``overrides`` applied; all bad paths reported together."""
    out = copy.deepcopy(raw)
    problems = []
    for path, value in overrides.items():
        try:
            set_path(out, path, value)
        except ValueError as exc:
            problems.append(f"overrides: {exc}")
    if problems:
        raise ScenarioValidationError(problems)
    return out


def _read(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ScenarioValidationError([f"scenario file not found: {path}"])
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ScenarioValidationError([f"{path.name}: invalid YAML: {exc}"]) from exc
    if not isinstance(raw, dict):
        raise ScenarioValidationError([f"{path.name}: the top level must be a mapping"])
    return raw


def _spec[T: BaseModel](model: type[T], raw: dict[str, Any], path: Path) -> T:
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise ScenarioValidationError(
            [
                f"{path.name}: {'.'.join(map(str, e['loc'])) or '<root>'}: {e['msg']}"
                for e in exc.errors()
            ]
        ) from exc


def scenario_kind(raw: dict[str, Any]) -> str:
    """``"base"``, ``"variant"`` or ``"sweep"`` for a raw scenario file."""
    if "base" not in raw:
        return "base"
    return "sweep" if "parameter" in raw else "variant"


def sweep_spec(path: Path) -> SweepSpec:
    raw = _read(path)
    if scenario_kind(raw) != "sweep":
        raise ScenarioValidationError([f"{path.name}: not a sweep (needs base and parameter)"])
    return _spec(SweepSpec, raw, path)


def sweep_size(path: Path) -> int:
    return len(sweep_spec(path).values)


def point_label(spec: SweepSpec, point: int) -> str:
    return f"{spec.parameter}={spec.values[point]}"


def resolve_raw(path: Path, point: int | None = None, *, _depth: int = 0) -> dict[str, Any]:
    """The plain raw scenario a file stands for (a base file is returned as read).

    A variant applies its overrides to its (resolved) base and takes the variant's name. A
    sweep needs ``point`` (0-based): it applies its common overrides and then sets
    ``parameter`` to ``values[point]``; the name becomes ``<sweep>_<point+1>``.
    """
    if _depth > _MAX_DEPTH:
        raise ScenarioValidationError([f"{path.name}: too many nested bases (cycle?)"])
    raw = _read(path)
    kind = scenario_kind(raw)
    if kind == "base":
        if point is not None:
            raise ScenarioValidationError([f"{path.name}: only a sweep has points"])
        return raw
    if kind == "variant":
        if point is not None:
            raise ScenarioValidationError([f"{path.name}: only a sweep has points"])
        variant = _spec(VariantSpec, raw, path)
        base = resolve_raw((path.parent / variant.base).resolve(), _depth=_depth + 1)
        out = apply_overrides(base, variant.overrides)
        out["name"] = variant.name
        return out
    sweep = _spec(SweepSpec, raw, path)
    if point is None or not 0 <= point < len(sweep.values):
        raise ScenarioValidationError(
            [f"{path.name}: choose a sweep point between 0 and {len(sweep.values) - 1}"]
        )
    base = resolve_raw((path.parent / sweep.base).resolve(), _depth=_depth + 1)
    out = apply_overrides(base, {**sweep.overrides, sweep.parameter: sweep.values[point]})
    out["name"] = f"{sweep.name}_{point + 1}"
    return out


def run_label(path: Path, point: int | None = None) -> str | None:
    """Label stored as the run's ``variant``: the variant name, ``<sweep>: <param>=<value>``,
    or ``None`` for a base scenario."""
    raw = _read(path)
    kind = scenario_kind(raw)
    if kind == "base":
        return None
    if kind == "variant":
        return str(_spec(VariantSpec, raw, path).name)
    spec = _spec(SweepSpec, raw, path)
    return f"{spec.name}: {point_label(spec, point or 0)}"
