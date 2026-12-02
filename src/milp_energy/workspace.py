"""Guided workflow of a project (ADR 0008): project settings, scenarios, consumptions,
constraints and variability cases, with their files.

Reached through ``milp_energy.api`` (the UI and the CLI never import it directly). Layout of a
project folder (docs/ARCHITECTURE.md §4)::

    project.yaml                         name, description, lifetime, reference scenario,
                                         scenario titles (schema_version 2)
    scenarios/<id>.yaml                  solver input (Scenario, schema v1)
    scenarios/consumptions/<id>.yaml     entities, groupings and consumptions
    scenarios/diagrams/<id>.yaml         diagram layout, vector groups, generated demands
    scenarios/variability/<id>.yaml      variability cases (one parameter each)
    scenarios/variability/<id>/<case>.yaml   resolved case scenarios (written when run)
    timeseries/<id>.parquet              series of the scenario (supply + generated demands)
    timeseries/profiles.parquet          normalised profiles shared by the project
"""

from __future__ import annotations

import copy
import logging
import shutil
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from milp_energy import defaults
from milp_energy.domain import ColumnMeta, TimeSeriesMeta, TimeSeriesTable
from milp_energy.domain.quantities import Years
from milp_energy.errors import MilpEnergyError
from milp_energy.io import load_timeseries, save_timeseries
from milp_energy.io.scenario_files import PROJECT_FILE, PROJECT_LIFETIME_KEY, read_project_file
from milp_energy.jobs import RunRecord, RunRegistry
from milp_energy.scenarios import cells
from milp_energy.scenarios import consumptions as cs
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios import subtypes as sub
from milp_energy.scenarios import variability as vb
from milp_energy.scenarios.overrides import SWEEPS_DIR, VARIANTS_DIR
from milp_energy.scenarios.templates import (
    default_profile_sources,
    default_profiles,
    synthetic_timeseries,
)
from milp_energy.scenarios.templates import template_scenario as _template_scenario

log = logging.getLogger(__name__)

PROJECT_SCHEMA = 2
SCENARIOS_DIR = "scenarios"
TIMESERIES_DIR = "timeseries"
DIAGRAMS_DIR = "diagrams"
REFERENCE_ID = "actual"
REFERENCE_TITLE = "Escenario actual"
#: Series of a new scenario: the supply side of the default template (no demand columns).
SUPPLY_COLUMNS = ("price_import", "price_export", "ef_grid", "pv_cf", "t_ambient")
DEMAND_SOURCE = "Consumos: consumo anual x unidades x perfil normalizado"
VALID_STATUSES = frozenset({"succeeded", "succeeded_suboptimal"})


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise MilpEnergyError(f"{path.name}: invalid YAML: {exc}") from exc
    return data if isinstance(data, dict) else {}


# --- project settings ------------------------------------------------------------------------


class ScenarioMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = ""
    description: str = ""
    #: The user chose «Sin restricciones» for this scenario (Restricciones step, ADR 0009).
    unconstrained: bool = False
    #: Constraints the scenario had before «Sin restricciones», restored when undone.
    saved_constraints: dict[str, Any] = Field(default_factory=dict)


class ProjectSettings(BaseModel):
    """``project.yaml`` (schema 2). Unknown keys of older files are ignored and dropped."""

    model_config = ConfigDict(extra="ignore")

    schema_version: int = PROJECT_SCHEMA
    name: str = Field(min_length=1)
    description: str = ""
    #: Economic life of the project N in years (P-ANN-PRJ); shared by every scenario.
    lifetime: Years | None = None
    catalog: str = defaults.PROJECT_CATALOG
    #: Id of the current-state scenario, the reference of the comparisons.
    reference_scenario: str | None = None
    #: Scenario id -> title and description, in display order.
    scenarios: dict[str, ScenarioMeta] = Field(default_factory=dict)


def read_settings(root: Path) -> ProjectSettings:
    data = read_project_file(root)
    if not data and not (root / PROJECT_FILE).is_file():
        raise MilpEnergyError(f"{root} is not a project (no {PROJECT_FILE})")
    data.setdefault("name", root.name)
    if not str(data.get("name") or "").strip():
        data["name"] = root.name
    try:
        return ProjectSettings.model_validate(data)
    except ValidationError as exc:
        raise MilpEnergyError(f"{root / PROJECT_FILE}: {exc}") from exc


def save_settings(root: Path, settings: ProjectSettings) -> None:
    data = settings.model_dump(mode="json", exclude_none=False)
    if data.get(PROJECT_LIFETIME_KEY) is None:
        data.pop(PROJECT_LIFETIME_KEY, None)
    if data.get("reference_scenario") is None:
        data.pop("reference_scenario", None)
    _write_yaml(root / PROJECT_FILE, data)


def settings_problems(settings: ProjectSettings) -> list[str]:
    problems = []
    if not settings.name.strip():
        problems.append("falta el nombre del proyecto")
    if settings.lifetime is None:
        problems.append("falta la duración del proyecto (años)")
    return problems


def update_settings(
    root: Path, *, name: str, description: str, lifetime_years: float | None
) -> ProjectSettings:
    settings = read_settings(root)
    settings = settings.model_copy(
        update={
            "name": name.strip(),
            "description": description.strip(),
            "lifetime": lifetime_years,
        }
    )
    save_settings(root, settings)
    return settings


# --- projects ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ProjectSummary:
    root: Path
    name: str
    description: str
    lifetime: float | None
    scenarios: int
    modified: float


def project_summaries(base: Path) -> list[ProjectSummary]:
    """Projects under ``base`` (folders with ``project.yaml``), most recently changed first."""
    out: list[ProjectSummary] = []
    if not base.is_dir():
        return out
    for folder in base.iterdir():
        if not (folder / PROJECT_FILE).is_file():
            continue
        try:
            settings = read_settings(folder)
        except MilpEnergyError:
            continue
        files = [folder / PROJECT_FILE, *(folder / SCENARIOS_DIR).rglob("*.yaml")]
        out.append(
            ProjectSummary(
                root=folder,
                name=settings.name,
                description=settings.description,
                lifetime=settings.lifetime,
                scenarios=len(list_scenario_ids(folder)),
                modified=max(f.stat().st_mtime for f in files if f.exists()),
            )
        )
    return sorted(out, key=lambda s: -s.modified)


def folder_for(base: Path, name: str) -> Path:
    """A new, free folder under ``base`` for a project called ``name``."""
    taken = {p.name for p in base.iterdir()} if base.is_dir() else set()
    return base / cs.unique_slug(name, taken, fallback="proyecto")


def create_blank_project(
    base: Path, *, name: str, description: str = "", lifetime_years: float | None = None
) -> Path:
    """A new project with its mandatory «Escenario actual» (no consumptions or design yet)."""
    root = folder_for(base, name)
    for folder in (SCENARIOS_DIR, TIMESERIES_DIR, "results"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    settings = ProjectSettings(name=name.strip() or root.name, description=description)
    if lifetime_years is not None:
        settings = settings.model_copy(update={"lifetime": lifetime_years})
    save_settings(root, settings)
    create_scenario(root, REFERENCE_TITLE, "Estado energético de partida del proyecto")
    ensure_profile_library(root)
    return root


#: Reference projects: (key, title, description). Built from the synthetic templates.
REFERENCE_PROJECTS: list[tuple[str, str, str]] = [
    (
        "community",
        "Comunidad energética",
        "Viviendas y servicios con FV individual y comunal, batería, bomba de calor y caldera.",
    ),
    (
        "building",
        "Edificio terciario",
        "Un edificio con FV, bomba de calor, batería y caldera de gas.",
    ),
    (
        "district",
        "Distrito",
        "Distrito con FV, bomba de calor, enfriadora, baterías y depósito térmico.",
    ),
]
#: Sector and building type given to the entities of each reference project (v0.3).
REFERENCE_SECTORS: dict[str, tuple[str, str]] = {
    "community": ("domestico", "multifamiliar"),
    "building": ("servicios", "oficina"),
    "district": ("servicios", "otro"),
}


def create_from_reference(
    base: Path, reference: str, *, name: str, lifetime_years: float | None = None
) -> Path:
    """An independent copy of a reference project (a template, or an existing project folder).

    ``reference`` is a template key of :data:`REFERENCE_PROJECTS` or the path of a project.
    The original is never modified; results and run history are not copied.
    """
    keys = {k for k, _, _ in REFERENCE_PROJECTS}
    if reference in keys:
        return _from_template(base, reference, name=name, lifetime_years=lifetime_years)
    source = Path(reference)
    if not (source / PROJECT_FILE).is_file():
        raise MilpEnergyError(f"'{reference}' is neither a reference project nor a project folder")
    root = folder_for(base, name)
    shutil.copytree(
        source,
        root,
        ignore=shutil.ignore_patterns("results", "runs.sqlite*", ".steps.json", "__pycache__"),
    )
    (root / "results").mkdir(exist_ok=True)
    settings = read_settings(root)
    update: dict[str, Any] = {"name": name.strip() or settings.name}
    if lifetime_years is not None:
        update["lifetime"] = lifetime_years
    save_settings(root, settings.model_copy(update=update))
    migrate_project(root)
    return root


def _from_template(base: Path, template: str, *, name: str, lifetime_years: float | None) -> Path:
    title = next(t for k, t, _ in REFERENCE_PROJECTS if k == template)
    root = folder_for(base, name)
    for folder in (SCENARIOS_DIR, TIMESERIES_DIR, "results"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    settings = ProjectSettings(
        name=name.strip() or title,
        description=f"Copia del proyecto de referencia «{title}»",
        lifetime=lifetime_years if lifetime_years is not None else defaults.PROJECT_LIFETIME,
        reference_scenario=REFERENCE_ID,
        scenarios={REFERENCE_ID: ScenarioMeta(title=REFERENCE_TITLE)},
    )
    save_settings(root, settings)
    raw = _template_scenario(template, name=REFERENCE_ID)  # type: ignore[arg-type]
    raw["timeseries"] = f"{TIMESERIES_DIR}/{REFERENCE_ID}.parquet"
    _write_yaml(scenario_file(root, REFERENCE_ID), raw)
    save_timeseries(synthetic_timeseries(template), root / raw["timeseries"])  # type: ignore[arg-type]
    ensure_profile_library(root)
    return root


def migrate_project(root: Path) -> ProjectSettings:
    """Bring a project made before ADR 0008 to schema 2 (idempotent, non-destructive).

    Registers every scenario file, picks a reference scenario if there is none and creates
    the profile library. Consumptions are imported when a scenario is opened.
    """
    settings = read_settings(root)
    scenarios = dict(settings.scenarios)
    for path in sorted((root / SCENARIOS_DIR).glob("*.yaml")):
        scenarios.setdefault(path.stem, ScenarioMeta(title=path.stem))
    scenarios = {k: v for k, v in scenarios.items() if scenario_file(root, k).is_file()}
    reference = settings.reference_scenario
    if reference not in scenarios:
        reference = next(iter(scenarios), None)
    updated = settings.model_copy(
        update={
            "schema_version": PROJECT_SCHEMA,
            "scenarios": scenarios,
            "reference_scenario": reference,
        }
    )
    if updated != settings or read_project_file(root).get("schema_version") != PROJECT_SCHEMA:
        save_settings(root, updated)
    ensure_profile_library(root)
    return updated


# --- scenarios ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ScenarioEntry:
    id: str
    path: Path
    title: str
    description: str
    is_reference: bool


def scenario_file(root: Path, scenario_id: str) -> Path:
    return root / SCENARIOS_DIR / f"{scenario_id}.yaml"


def list_scenario_ids(root: Path) -> list[str]:
    """Scenario ids in display order (project.yaml first, then other files)."""
    try:
        listed = list(read_settings(root).scenarios)
    except MilpEnergyError:
        listed = []
    files = sorted(p.stem for p in (root / SCENARIOS_DIR).glob("*.yaml"))
    return [i for i in listed if i in files] + [i for i in files if i not in listed]


def list_scenario_entries(root: Path) -> list[ScenarioEntry]:
    settings = read_settings(root)
    out = []
    for sid in list_scenario_ids(root):
        meta = settings.scenarios.get(sid, ScenarioMeta())
        out.append(
            ScenarioEntry(
                id=sid,
                path=scenario_file(root, sid),
                title=meta.title or sid,
                description=meta.description,
                is_reference=sid == settings.reference_scenario,
            )
        )
    return out


def _blank_scenario(scenario_id: str, description: str) -> dict[str, Any]:
    """Scenario skeleton: general settings only; buses and components come from the
    Consumos and Diseño steps (the file passes the schema once a consumption exists)."""
    return {
        "schema_version": 1,
        "name": scenario_id,
        "description": description,
        "catalog": defaults.PROJECT_CATALOG,
        "time": dict(defaults.TIME),
        "economics": dict(defaults.ECONOMICS),
        "constraints": dict(defaults.CONSTRAINTS),
        "solver": dict(defaults.SOLVER),
        "timeseries": f"{TIMESERIES_DIR}/{scenario_id}.parquet",
        "buses": [],
        "components": [],
    }


def _supply_series() -> TimeSeriesTable:
    table = synthetic_timeseries("community")
    keep = [c for c in SUPPLY_COLUMNS if c in table.data.columns]
    meta = TimeSeriesMeta(
        columns={c: table.meta.columns[c] for c in keep}, notes=list(table.meta.notes)
    )
    return TimeSeriesTable(data=table.data[keep].copy(), meta=meta)


def create_scenario(
    root: Path, title: str, description: str = "", *, copy_from: str | None = None
) -> str:
    """Add a scenario (blank, or an independent copy of ``copy_from``); returns its id.

    The first scenario of a project becomes the reference («Escenario actual»).
    """
    settings = read_settings(root)
    taken = set(list_scenario_ids(root)) | {p.stem for p in (root / TIMESERIES_DIR).glob("*")}
    first = not list_scenario_ids(root)
    scenario_id = REFERENCE_ID if first and REFERENCE_ID not in taken else None
    scenario_id = scenario_id or cs.unique_slug(title, taken, fallback="escenario")
    target = scenario_file(root, scenario_id)
    if copy_from is None:
        _write_yaml(target, _blank_scenario(scenario_id, description))
        save_timeseries(_supply_series(), root / TIMESERIES_DIR / f"{scenario_id}.parquet")
    else:
        _copy_scenario_files(root, copy_from, scenario_id, description)
    scenarios = dict(settings.scenarios)
    source = settings.scenarios.get(copy_from) if copy_from else None
    scenarios[scenario_id] = ScenarioMeta(
        title=title.strip() or scenario_id,
        description=description,
        unconstrained=source.unconstrained if source else False,
        saved_constraints=dict(source.saved_constraints) if source else {},
    )
    update: dict[str, Any] = {"scenarios": scenarios}
    if settings.reference_scenario is None or first:
        update["reference_scenario"] = scenario_id
    save_settings(root, settings.model_copy(update=update))
    return scenario_id


def _copy_scenario_files(root: Path, source_id: str, new_id: str, description: str) -> None:
    source = scenario_file(root, source_id)
    if not source.is_file():
        raise MilpEnergyError(f"scenario '{source_id}' does not exist")
    raw = _read_yaml(source)
    raw["name"] = new_id
    if description:
        raw["description"] = description
    series = raw.get("timeseries")
    if series and (root / str(series)).is_file():
        new_series = f"{TIMESERIES_DIR}/{new_id}.parquet"
        shutil.copyfile(root / str(series), root / new_series)
        meta = (root / str(series)).with_suffix(".meta.yaml")
        if meta.is_file():
            shutil.copyfile(meta, (root / new_series).with_suffix(".meta.yaml"))
        raw["timeseries"] = new_series
    _write_yaml(scenario_file(root, new_id), raw)
    for folder in (cs.CONSUMPTIONS_DIR, DIAGRAMS_DIR, vb.VARIABILITY_DIR):
        src = root / SCENARIOS_DIR / folder / f"{source_id}.yaml"
        if src.is_file():
            dst = root / SCENARIOS_DIR / folder / f"{new_id}.yaml"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)


def update_scenario_meta(root: Path, scenario_id: str, *, title: str, description: str) -> None:
    settings = read_settings(root)
    scenarios = dict(settings.scenarios)
    old = scenarios.get(scenario_id) or ScenarioMeta()
    scenarios[scenario_id] = old.model_copy(
        update={"title": title.strip() or scenario_id, "description": description}
    )
    save_settings(root, settings.model_copy(update={"scenarios": scenarios}))


#: Constraint keys a scenario may set (C-CO2, C-CO2-RED, C-BUDGET, C-SS).
CONSTRAINT_KEYS = (
    "co2_cap",
    "co2_reduction",
    "co2_reference",
    "max_investment",
    "min_self_sufficiency",
)


def has_constraints(raw: dict[str, Any]) -> bool:
    """True if the raw scenario limits the solution with at least one constraint."""
    constraints = raw.get("constraints") or {}
    return any(
        constraints.get(k) not in (None, 0, 0.0, "")
        for k in CONSTRAINT_KEYS
        if k != "co2_reference"
    )


def is_unconstrained(root: Path, scenario_id: str) -> bool:
    meta = read_settings(root).scenarios.get(scenario_id)
    return bool(meta and meta.unconstrained)


def set_unconstrained(root: Path, scenario_id: str, *, on: bool) -> None:
    """«Sin restricciones»: clear the scenario's constraints (kept to restore them) or undo it.

    The scenario YAML stays the single source of what is optimised: with the choice on it has
    no constraint at all; undoing it brings back the constraints it had.
    """
    path = scenario_file(root, scenario_id)
    raw = _read_yaml(path)
    settings = read_settings(root)
    scenarios = dict(settings.scenarios)
    meta = scenarios.get(scenario_id) or ScenarioMeta(title=scenario_id)
    constraints = dict(raw.get("constraints") or {})
    if on:
        kept = {k: v for k, v in constraints.items() if k in CONSTRAINT_KEYS and v is not None}
        raw["constraints"] = {
            **{k: v for k, v in constraints.items() if k not in CONSTRAINT_KEYS},
            "co2_cap": None,
        }
        meta = meta.model_copy(update={"unconstrained": True, "saved_constraints": kept})
    else:
        raw["constraints"] = {**constraints, **meta.saved_constraints}
        meta = meta.model_copy(update={"unconstrained": False, "saved_constraints": {}})
    _write_yaml(path, raw)
    scenarios[scenario_id] = meta
    save_settings(root, settings.model_copy(update={"scenarios": scenarios}))


def set_reference_scenario(root: Path, scenario_id: str) -> None:
    if not scenario_file(root, scenario_id).is_file():
        raise MilpEnergyError(f"scenario '{scenario_id}' does not exist")
    settings = read_settings(root)
    save_settings(root, settings.model_copy(update={"reference_scenario": scenario_id}))


def delete_scenario(root: Path, scenario_id: str) -> None:
    """Delete a scenario and its own files (its runs stay in the history).

    The reference scenario cannot be deleted while other scenarios depend on it.
    """
    settings = read_settings(root)
    ids = list_scenario_ids(root)
    if scenario_id == settings.reference_scenario and len(ids) > 1:
        raise MilpEnergyError(
            "el escenario actual es la referencia de los demás: elimina antes los otros "
            "escenarios o marca otro como actual"
        )
    path = scenario_file(root, scenario_id)
    raw = _read_yaml(path) if path.is_file() else {}
    series = raw.get("timeseries")
    path.unlink(missing_ok=True)
    for folder in (cs.CONSUMPTIONS_DIR, DIAGRAMS_DIR, vb.VARIABILITY_DIR):
        (root / SCENARIOS_DIR / folder / f"{scenario_id}.yaml").unlink(missing_ok=True)
    shutil.rmtree(root / SCENARIOS_DIR / vb.VARIABILITY_DIR / scenario_id, ignore_errors=True)
    own = f"{TIMESERIES_DIR}/{scenario_id}.parquet"
    used = {str(_read_yaml(p).get("timeseries")) for p in (root / SCENARIOS_DIR).glob("*.yaml")}
    if series == own and own not in used:
        (root / own).unlink(missing_ok=True)
        (root / own).with_suffix(".meta.yaml").unlink(missing_ok=True)
    scenarios = {k: v for k, v in settings.scenarios.items() if k != scenario_id}
    reference = settings.reference_scenario
    if reference == scenario_id:
        reference = next(iter(scenarios), None)
    save_settings(
        root, settings.model_copy(update={"scenarios": scenarios, "reference_scenario": reference})
    )


# --- profiles ----------------------------------------------------------------------------------


def profiles_path(root: Path) -> Path:
    return root / TIMESERIES_DIR / cs.PROFILES_FILE


def load_profiles(root: Path) -> pd.DataFrame:
    """The profile library (8760 rows, one column per profile); empty if there is none."""
    path = profiles_path(root)
    if not path.is_file():
        return pd.DataFrame(index=pd.RangeIndex(cs.PROFILE_LENGTH))
    return load_timeseries(path).data


def _save_profiles(root: Path, data: pd.DataFrame, sources: dict[str, str]) -> None:
    path = profiles_path(root)
    old = load_timeseries(path).meta.columns if path.is_file() else {}
    meta = TimeSeriesMeta(
        columns={
            c: old.get(c)
            or ColumnMeta(unit_internal="-", unit_source="-", source=sources.get(c, "usuario"))
            for c in data.columns
        },
        notes=["normalised hourly profiles: each column sums to 1 over 8760 h"],
    )
    for c, source in sources.items():
        meta.columns[c] = ColumnMeta(unit_internal="-", unit_source="-", source=source)
    save_timeseries(TimeSeriesTable(data=data.reset_index(drop=True), meta=meta), path)


def ensure_profile_library(root: Path) -> None:
    """Create the profile library with the default consumption curves if missing."""
    if profiles_path(root).is_file():
        return
    profiles = default_profiles()
    data = pd.DataFrame(profiles)
    _save_profiles(root, data, default_profile_sources())


def save_profile(
    root: Path, name: str, values: Any, *, normalise: bool = False, source: str = "usuario"
) -> list[str]:
    """Add or replace a profile; returns the problems (nothing saved if any)."""
    clean = cs.slug(name, fallback="perfil")
    arr = np.asarray(values, dtype=np.float64)
    if normalise:
        try:
            arr = cs.normalise(arr)
        except ValueError as exc:
            return [f"perfil «{clean}»: {exc}"]
    problems = cs.profile_problems(arr, name=f"perfil «{clean}»")
    if problems:
        return problems
    data = load_profiles(root).copy()
    data[clean] = arr
    _save_profiles(root, data, {clean: source})
    return []


def profile_usage(root: Path) -> dict[str, list[str]]:
    """Profile name -> consumptions that use it (``scenario: entity · consumption``)."""
    usage: dict[str, list[str]] = {}
    for sid in list_scenario_ids(root):
        spec, _ = cs.parse_spec(_read_yaml(consumptions_path(scenario_file(root, sid))))
        for e, c in spec.items() if spec else []:
            usage.setdefault(c.profile, []).append(f"{sid}: {cs.label(e, c)}")
    return usage


def delete_profile(root: Path, name: str) -> None:
    used = profile_usage(root).get(name)
    if used:
        raise MilpEnergyError(f"el perfil «{name}» se usa en: {', '.join(used)}")
    data = load_profiles(root)
    if name in data.columns:
        _save_profiles(root, data.drop(columns=[name]), {})


# --- consumptions ------------------------------------------------------------------------------


def consumptions_path(scenario_path: Path) -> Path:
    return scenario_path.parent / cs.CONSUMPTIONS_DIR / f"{scenario_path.stem}.yaml"


def diagram_layout_path(scenario_path: Path) -> Path:
    return scenario_path.parent / DIAGRAMS_DIR / f"{scenario_path.stem}.yaml"


def _project_root(scenario_path: Path) -> Path:
    return scenario_path.parent.parent


def scenario_profiles(scenario_path: Path) -> pd.DataFrame:
    """The profile library of the project of a scenario (:func:`load_profiles`)."""
    return load_profiles(_project_root(scenario_path))


def scenario_series(scenario_path: Path) -> TimeSeriesTable | None:
    raw = _read_yaml(scenario_path)
    value = raw.get("timeseries")
    path = _project_root(scenario_path) / str(value) if value else None
    return load_timeseries(path) if path is not None and path.is_file() else None


def load_consumptions(scenario_path: Path) -> cs.ConsumptionSpec:
    """The consumptions of a scenario (empty spec if none). Raises MilpEnergyError if broken."""
    spec, problems = cs.parse_spec(_read_yaml(consumptions_path(scenario_path)))
    if spec is None:
        raise MilpEnergyError(f"{consumptions_path(scenario_path).name}: " + "; ".join(problems))
    return spec


def load_effective_consumptions(scenario_path: Path) -> cs.ConsumptionSpec:
    """The consumptions as the scenario uses them: :func:`load_consumptions` flattened
    (:func:`milp_energy.scenarios.consumptions.flatten`, one heat consumption per building
    subtype). What builds demands, series, buses and cells reads this view; the stored spec
    (with subtypes) is what Consumos edits. Raises MilpEnergyError if broken."""
    return cs.flatten(load_consumptions(scenario_path))


def ensure_consumptions(scenario_path: Path) -> bool:
    """Import the demands of a scenario made before ADR 0008 as consumptions (first visit).

    Returns True if something was imported. The scenario YAML is not changed until the
    consumptions are saved again (same demand ids and the same hourly values).
    """
    if consumptions_path(scenario_path).is_file():
        return False
    raw = _read_yaml(scenario_path)
    table = scenario_series(scenario_path)
    spec, profiles = cs.import_from_scenario(raw, table.data if table is not None else None)
    root = _project_root(scenario_path)
    ensure_profile_library(root)
    if not spec.entities:
        return False  # nothing to import: the step stays «pendiente» until the user adds data
    if profiles:
        data = load_profiles(root).copy()
        for name, values in profiles.items():
            data[name] = values
        _save_profiles(root, data, dict.fromkeys(profiles, f"importado de {scenario_path.name}"))
    _write_yaml(consumptions_path(scenario_path), cs.dump_spec(spec))
    layout_path = diagram_layout_path(scenario_path)
    layout = _read_yaml(layout_path)
    layout["consumptions"] = [cs.demand_id(e, c) for e, c in spec.items()]
    _write_yaml(layout_path, layout)
    return bool(spec.entities)


def consumption_problems(scenario_path: Path) -> list[str]:
    try:
        spec = load_consumptions(scenario_path)
    except MilpEnergyError as exc:
        return [str(exc)]
    problems = cs.spec_problems(spec, load_profiles(_project_root(scenario_path)))
    if not problems and not _demands_in_sync(scenario_path, cs.flatten(spec)):
        problems.append("los consumos no se han aplicado al escenario: guárdalos de nuevo")
    return problems


def _demands_in_sync(scenario_path: Path, spec: cs.ConsumptionSpec) -> bool:
    """Whether every demand of ``spec`` (the flattened view) is in the scenario and its series."""
    raw = _read_yaml(scenario_path)
    demands = {
        str(c.get("id")): c
        for c in raw.get("components") or []
        if isinstance(c, dict) and c.get("type") == "demand"
    }
    table = scenario_series(scenario_path)
    columns = set(table.data.columns) if table is not None else set()
    for e, c in spec.items():
        block = cs.demand_id(e, c)
        if block not in demands or block not in columns:
            return False
        if demands[block].get("profile") != f"ts:{block}":
            return False
    return True


def save_consumptions(
    scenario_path: Path, raw_spec: dict[str, Any], diagram: dg.Diagram
) -> tuple[list[str], dg.Diagram | None]:
    """Save the consumptions and, if they are complete, apply them to the scenario.

    Returns (problems, diagram to save). Ids follow the names (``cs.assign_ids``); a rename
    is carried at once to the diagram (equipment tags included), the series columns and the
    variability cases, even if the spec is incomplete, so nothing points to an old id. The
    equipment and the demands of a deleted entity are removed first. The spec is written whenever it
    passes its schema so that no data is lost; the hourly demand columns are generated and the
    diagram synced only when :func:`milp_energy.scenarios.consumptions.spec_problems` finds
    nothing. The caller saves the returned diagram with ``api.save_diagram`` (``None`` =
    nothing to save).

    The stored spec keeps its building subtypes; the demands, series, buses and dropped
    variability cases of components follow the flattened view (one heat demand per subtype).
    A subtype with ``heating`` gets its managed existing boiler
    (:func:`milp_energy.scenarios.subtypes.sync_existing_equipment`).
    """
    parsed, problems = cs.parse_spec(raw_spec)
    if parsed is None:
        return problems, None
    try:
        previous: cs.ConsumptionSpec | None = load_consumptions(scenario_path)
    except MilpEnergyError:
        previous = None
    spec, renames = cs.assign_ids(parsed, previous)
    _write_yaml(consumptions_path(scenario_path), cs.dump_spec(spec))
    # ids before assign_ids: the UI keeps the old id of each entity it still has
    kept = {e.id for e in parsed.entities}
    gone = [e for e in previous.entities if e.id not in kept] if previous else []
    removed = {e.id for e in gone}
    # demands: the flattened views (a removed subtype loses its split demands)
    flat_previous = cs.flatten(previous) if previous else None
    flat_gone = [e for e in flat_previous.entities if e.id not in kept] if flat_previous else []
    removed_demands = {cs.demand_id(e, c) for e in flat_gone for c in e.consumptions}
    flat_still = {(e.id, c.id) for e, c in cs.flatten(parsed).items()}
    lost_demands = (
        {
            cs.demand_id(e, c)
            for e, c in flat_previous.items()
            if e.id in kept and (e.id, c.id) not in flat_still
        }
        if flat_previous
        else set()
    )
    # variability keys of consumptions: the stored (raw) ones the user chose
    still = {(e.id, c.id) for e, c in parsed.items()}
    lost = (
        [(e, c) for e, c in previous.items() if e.id in kept and (e.id, c.id) not in still]
        if previous
        else []
    )
    _drop_variability(
        scenario_path,
        entities=removed,
        consumptions=[(e.id, c.id) for e, c in lost]
        + [(e.id, c.id) for e in gone for c in e.consumptions],
        components=sorted(
            removed_demands
            | lost_demands
            | {i for e in removed for i in cells.entity_blocks(diagram, e)}
        ),
    )
    changed: dg.Diagram | None = None
    if renames.entities or renames.subtypes or removed:
        changed = cells.retag_blocks(diagram, renames.entities, removed, renames.subtypes)
        changed = cs.remove_demands(changed, sorted(removed_demands))
    if renames:
        changed = dg.rename_ids(changed or diagram, renames.demands, renames.buses)
        # a column of a deleted entity must not win over the one renamed to its id
        _drop_series_columns(scenario_path, removed_demands & set(renames.demands.values()))
        _rename_series_columns(scenario_path, renames.demands)
        _rename_variability(scenario_path, renames)
    root = _project_root(scenario_path)
    profiles = load_profiles(root)
    problems = cs.spec_problems(spec, profiles)
    if problems:
        if renames.moved:  # the spec is written: keep the moves for the next complete save
            changed = (changed or diagram).copy()
            changed.pending_moves = sorted(set(changed.pending_moves) | renames.moved)
        return problems, changed
    flat = cs.flatten(spec)
    write_demand_series(scenario_path, flat)
    synced = cs.sync_diagram(changed or diagram, flat, moved=renames.moved)
    # the existing heating of the building subtypes, once their heat buses exist
    final = sub.sync_existing_equipment(synced, spec, profiles)
    removed_boilers = set(synced.managed_equipment) - set(final.managed_equipment)
    if removed_boilers:
        _drop_variability(
            scenario_path, entities=(), consumptions=(), components=sorted(removed_boilers)
        )
    return [], final


def origin_scenario(scenario_path: Path) -> Path:
    """The scenario whose consumptions describe ``scenario_path``: itself, the origin of a
    variability case (``scenarios/variability/<id>/<case>.yaml``) or the base of a variant
    or sweep (its ``base:``, followed through chained variants)."""
    current = scenario_path
    for _ in range(8):
        folder = current.parent
        if folder.parent.name == vb.VARIABILITY_DIR and folder.parent.parent.name == SCENARIOS_DIR:
            return folder.parent.parent / f"{folder.name}.yaml"
        if folder.name not in (VARIANTS_DIR, SWEEPS_DIR) or folder.parent.name != SCENARIOS_DIR:
            return current
        try:
            base = _read_yaml(current).get("base")
        except MilpEnergyError:
            return current
        if not base:
            return current
        current = (folder / str(base)).resolve()
    return current


def entity_snapshot(scenario_path: Path) -> list[dict[str, Any]]:
    """The entities of a scenario as a run keeps them (``entities.json``), with the annual
    energy of all their units per vector (MWh/a) and their building subtypes. Empty without
    readable consumptions (a variant or sweep keeps those of its base).

    Read from the stored spec (it has the subtypes); the annual energy per vector is the same
    as that of the flattened view."""
    try:
        spec = load_consumptions(origin_scenario(scenario_path))
    except MilpEnergyError as exc:
        log.warning("no entity snapshot: %s", exc)
        return []
    return [cells.EntityInfo.from_entity(e).to_snapshot() for e in spec.entities]


@dataclass
class EntityState:
    """Save state of one entity in Consumos: ``applied`` (green), else what is missing."""

    applied: bool
    problems: list[str]


def entity_states(scenario_path: Path) -> dict[str, EntityState]:
    """Entity id -> whether its consumptions are saved, complete and applied to the scenario.

    Read from the files (not from the session), so it survives a reload.
    """
    try:
        spec = load_consumptions(scenario_path)
    except MilpEnergyError:
        return {}
    profiles = load_profiles(_project_root(scenario_path))
    in_sync = _demands_in_sync(scenario_path, cs.flatten(spec))
    out: dict[str, EntityState] = {}
    for e in spec.entities:
        problems = cs.spec_problems(cs.ConsumptionSpec(entities=[e]), profiles)
        if not problems and not in_sync:
            problems = ["guardado, pero sin aplicar al escenario: falta completar otra entidad"]
        out[e.id] = EntityState(applied=not problems, problems=problems)
    return out


def set_profile_hidden(scenario_path: Path, name: str, *, hidden: bool) -> None:
    """Hide a library profile in this scenario (and in its later copies), or show it again.

    A profile used by a consumption of the scenario cannot be hidden.
    """
    spec = load_consumptions(scenario_path)
    used = [cs.label(e, c) for e, c in spec.items() if c.profile == name]
    if hidden and used:
        raise MilpEnergyError(f"el perfil «{name}» se usa en: {', '.join(used)}")
    names = [n for n in spec.hidden_profiles if n != name] + ([name] if hidden else [])
    new = spec.model_copy(update={"hidden_profiles": names})
    _write_yaml(consumptions_path(scenario_path), cs.dump_spec(new))


def _drop_series_columns(scenario_path: Path, columns: set[str]) -> None:
    table = scenario_series(scenario_path)
    if table is None or not columns & set(table.data.columns):
        return
    data = table.data.drop(columns=[c for c in table.data.columns if c in columns])
    meta = {k: m for k, m in table.meta.columns.items() if k in data.columns}
    relative = str(_read_yaml(scenario_path).get("timeseries"))
    save_timeseries(
        TimeSeriesTable(data=data, meta=table.meta.model_copy(update={"columns": meta})),
        _project_root(scenario_path) / relative,
    )


def _rename_series_columns(scenario_path: Path, mapping: dict[str, str]) -> None:
    """Rename demand columns of the scenario's series (and the layout's managed demands and
    pending moves)."""
    table = scenario_series(scenario_path)
    if table is not None and set(mapping) & set(table.data.columns):
        data = table.data.rename(columns=mapping)
        data = data.loc[:, ~data.columns.duplicated()]
        columns = {
            str(mapping.get(c, c)): m
            for c, m in table.meta.columns.items()
            if str(mapping.get(c, c)) in data.columns
        }
        relative = str(_read_yaml(scenario_path).get("timeseries"))
        save_timeseries(
            TimeSeriesTable(data=data, meta=table.meta.model_copy(update={"columns": columns})),
            _project_root(scenario_path) / relative,
        )
    layout_path = diagram_layout_path(scenario_path)
    layout = _read_yaml(layout_path)
    keys = [k for k in ("consumptions", "pending_moves") if layout.get(k)]
    for key in keys:
        layout[key] = [mapping.get(str(c), str(c)) for c in layout[key]]
    if keys:
        _write_yaml(layout_path, layout)


def _drop_variability(
    scenario_path: Path,
    *,
    entities: Collection[str],
    consumptions: Collection[tuple[str, str]],
    components: Collection[str],
) -> None:
    """Drop the variability cases that target a removed entity, consumption or component.

    Called with the old ids, before :func:`_rename_variability`, so an entity that takes the
    id of a removed one does not inherit its cases.
    """
    if not variability_path(scenario_path).is_file():
        return
    spec = load_variability(scenario_path)
    dead = {f"{vb.ENTITY_PREFIX}{e}" for e in entities}
    dead |= {f"{vb.CONSUMPTION_PREFIX}{e}/{c}" for e, c in consumptions}
    prefixes = tuple(f"components[{c}]" for c in components)
    cases = [
        case
        for case in spec.cases
        if case.parameter not in dead
        and not any(case.parameter == p or case.parameter.startswith(p + ".") for p in prefixes)
    ]
    if len(cases) != len(spec.cases):
        save_variability(scenario_path, spec.model_copy(update={"cases": cases}))


def _rename_variability(scenario_path: Path, renames: cs.Renames) -> None:
    """Point the variability cases of renamed entities and consumptions to the new ids."""
    path = variability_path(scenario_path)
    if not path.is_file():
        return
    spec = load_variability(scenario_path)
    keys: dict[str, str] = {
        f"{vb.ENTITY_PREFIX}{old}": f"{vb.ENTITY_PREFIX}{new}"
        for old, new in renames.entities.items()
    }
    keys |= {
        f"{vb.CONSUMPTION_PREFIX}{oe}/{oc}": f"{vb.CONSUMPTION_PREFIX}{ne}/{nc}"
        for (oe, oc), (ne, nc) in renames.consumptions.items()
    }
    keys |= {f"components[{old}].": f"components[{new}]." for old, new in renames.demands.items()}
    cases = []
    for case in spec.cases:
        parameter = keys.get(case.parameter, case.parameter)
        for old, new in keys.items():
            if old.endswith(".") and parameter.startswith(old):
                parameter = new + parameter[len(old) :]
        cases.append(case.model_copy(update={"parameter": parameter}))
    if cases != spec.cases:
        save_variability(scenario_path, spec.model_copy(update={"cases": cases}))


def write_demand_series(scenario_path: Path, spec: cs.ConsumptionSpec) -> Path:
    """(Re)write the generated demand columns in the scenario's series table.

    One column per demand of the flattened ``spec`` (one per building subtype for heat)."""
    spec = cs.flatten(spec)
    root = _project_root(scenario_path)
    raw = _read_yaml(scenario_path)
    time = raw.get("time") if isinstance(raw.get("time"), dict) else {}
    periods = int((time or {}).get("periods", defaults.TIME["periods"]))
    relative = raw.get("timeseries") or f"{TIMESERIES_DIR}/{scenario_path.stem}.parquet"
    path = root / str(relative)
    table = load_timeseries(path) if path.is_file() else _supply_series()
    layout = _read_yaml(diagram_layout_path(scenario_path))
    stale = [str(c) for c in layout.get("consumptions") or []]
    data = table.data.drop(columns=[c for c in stale if c in table.data.columns])
    data = data.iloc[:periods].reset_index(drop=True)
    demand = cs.demand_series(spec, load_profiles(root), periods=periods, dt_h=1.0)
    data = pd.concat([data.drop(columns=list(demand.columns), errors="ignore"), demand], axis=1)
    generated = ColumnMeta(unit_internal="MW", unit_source="MW", source=DEMAND_SOURCE)
    columns = {
        str(c): generated if c in demand.columns else table.meta.columns[str(c)]
        for c in data.columns
    }
    save_timeseries(TimeSeriesTable(data=data, meta=TimeSeriesMeta(columns=columns)), path)
    if raw.get("timeseries") != str(relative):
        raw["timeseries"] = str(relative)
        _write_yaml(scenario_path, raw)
    return path


# --- variability -------------------------------------------------------------------------------


def variability_path(scenario_path: Path) -> Path:
    return scenario_path.parent / vb.VARIABILITY_DIR / f"{scenario_path.stem}.yaml"


def load_variability(scenario_path: Path) -> vb.VariabilitySpec:
    try:
        return vb.VariabilitySpec.model_validate(_read_yaml(variability_path(scenario_path)))
    except ValidationError as exc:
        raise MilpEnergyError(f"{variability_path(scenario_path).name}: {exc}") from exc


def save_variability(scenario_path: Path, spec: vb.VariabilitySpec) -> None:
    _write_yaml(variability_path(scenario_path), spec.model_dump(mode="json"))


def case_file(scenario_path: Path, name: str) -> Path:
    return scenario_path.parent / vb.VARIABILITY_DIR / scenario_path.stem / f"{name}.yaml"


def materialise_case(
    scenario_path: Path,
    case: vb.VariabilityCase,
    *,
    label: str,
    technologies: dict[str, dict[str, Any]],
) -> Path:
    """Write the complete scenario of a variability case; returns its file.

    Always rebuilt from the current scenario, so a case follows later edits of its origin.
    """
    root = _project_root(scenario_path)
    raw = _read_yaml(scenario_path)
    name = vb.case_name(case, label)
    resolved = vb.apply_case(
        raw, case, consumptions=load_consumptions(scenario_path), technologies=technologies
    )
    out = copy.deepcopy(resolved.raw)
    out["name"] = vb.case_scenario_name(scenario_path.stem, case, label)
    out["description"] = f"{vb.case_title(case, label)} sobre «{scenario_path.stem}»"
    if resolved.scaled_columns:
        table = scenario_series(scenario_path)
        if table is None:
            raise MilpEnergyError(f"scenario '{scenario_path.stem}' has no series to scale")
        data = table.data.copy()
        columns = dict(table.meta.columns)
        for column, (new_column, factor) in resolved.scaled_columns.items():
            if column not in data.columns:
                raise MilpEnergyError(f"series column '{column}' not found")
            data[new_column] = data[column] * factor
            base = columns[column]
            columns[new_column] = base.model_copy(
                update={"source": f"{base.source} x {factor:g} ({name})"}
            )
        relative = f"{TIMESERIES_DIR}/{vb.VARIABILITY_DIR}/{scenario_path.stem}/{name}.parquet"
        save_timeseries(
            TimeSeriesTable(data=data, meta=TimeSeriesMeta(columns=columns)), root / relative
        )
        out["timeseries"] = relative
    target = case_file(scenario_path, name)
    _write_yaml(target, out)
    return target


# --- runs of a scenario ------------------------------------------------------------------------


def _same(a: str | Path, b: Path) -> bool:
    try:
        return Path(a).resolve() == b.resolve()
    except OSError:
        return False


def scenario_runs(root: Path, scenario_id: str, *, limit: int = 500) -> list[RunRecord]:
    """Runs of the scenario itself (not its variability cases), newest first."""
    path = scenario_file(root, scenario_id)
    return [r for r in RunRegistry.for_project(root).list(limit=limit) if _same(r.scenario, path)]


def variability_runs(root: Path, scenario_id: str, *, limit: int = 500) -> list[RunRecord]:
    """Runs of the variability cases of a scenario, newest first (``variant`` = case name)."""
    folder = (root / SCENARIOS_DIR / vb.VARIABILITY_DIR / scenario_id).resolve()
    out = []
    for r in RunRegistry.for_project(root).list(limit=limit):
        try:
            if Path(r.scenario).resolve().parent == folder:
                out.append(r)
        except OSError:
            continue
    return out


def latest_valid(runs: list[RunRecord]) -> RunRecord | None:
    """Newest run with a valid solution (optimal, or within time with a valid incumbent)."""
    return next((r for r in runs if str(r.status) in VALID_STATUSES), None)
