"""Service facade used by the CLI and the Streamlit UI (docs/ARCHITECTURE.md §1)."""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, get_args

import numpy as np
import pandas as pd
import yaml
from pydantic import ValidationError as PydanticValidationError

from milp_energy import __version__, defaults
from milp_energy.catalog import annualised_cost, default_catalog_path, load_catalog
from milp_energy.compiler import SLACK_EXCESS_PREFIX, SLACK_SHORTAGE_PREFIX
from milp_energy.domain import (
    DEFAULT_CATALOG,
    Carrier,
    Catalog,
    Component,
    Scenario,
    TechnologyCategory,
    TimeSeriesTable,
)
from milp_energy.errors import (
    InfeasibleModelError,
    MilpEnergyError,
    NoSolutionError,
    ScenarioValidationError,
    UnboundedModelError,
)
from milp_energy.io import (
    ScenarioBundle,
    find_project_root,
    import_timeseries,
    load_bundle,
    load_timeseries,
    save_timeseries,
)
from milp_energy.io.scenario_files import PROJECT_FILE, STRICT, format_validation_errors
from milp_energy.io.timeseries import FillMethod
from milp_energy.jobs import JobManager, RunRecord, RunRegistry, RunStatus
from milp_energy.jobs.manager import PROCESS_LOG
from milp_energy.jobs.registry import now
from milp_energy.results import compute_kpis, cost_table, failed_fatal, run_checks
from milp_energy.results.export import (
    KPIS,
    MANIFEST,
    RESOLVED_SCENARIO,
    export_run,
    read_json,
    read_run_tables,
    write_json,
    write_results,
)
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios.overrides import (
    SWEEPS_DIR,
    VARIANTS_DIR,
    SweepSpec,
    VariantSpec,
    point_label,
    run_label,
    scenario_kind,
    sweep_spec,
)
from milp_energy.scenarios.templates import TIMESERIES_FILE, Template, synthetic_timeseries
from milp_energy.scenarios.templates import template_scenario as _template_scenario
from milp_energy.solve import LOG_FILE, RawResults, SolveStatus, solve_scenario
from milp_energy.solve.warm_start import RELAXATION_LOG_FILE
from milp_energy.validation import ValidationReport, validate_bundle

log = logging.getLogger(__name__)

RESULTS_DIR = "results"
_VERSIONED_PACKAGES = ("oemof.solph", "pyomo", "highspy", "pandas")


# --- validation and time series ------------------------------------------------------------


def validate_scenario_file(scenario_path: Path, point: int | None = None) -> ValidationReport:
    """Load a scenario with its catalogue and series and run all pre-solve checks.

    Loading errors (schema, units, missing files) are returned as report errors too. A sweep
    file without ``point`` is checked at every point (messages prefixed with the point).
    """
    if point is None and _is_sweep(scenario_path):
        try:
            spec = sweep_spec(scenario_path)
        except ScenarioValidationError as exc:
            return ValidationReport(errors=list(exc.problems))
        report = ValidationReport()
        for i in range(len(spec.values)):
            sub = validate_scenario_file(scenario_path, i)
            prefix = f"[{point_label(spec, i)}] "
            report.errors += [prefix + e for e in sub.errors]
            report.warnings += [prefix + w for w in sub.warnings]
        return report
    try:
        bundle = load_bundle(scenario_path, point)
    except ScenarioValidationError as exc:
        return ValidationReport(errors=list(exc.problems))
    return validate_bundle(bundle)


def _is_sweep(path: Path) -> bool:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return False
    return isinstance(raw, dict) and scenario_kind(raw) == "sweep"


def import_timeseries_file(
    source: Path,
    destination: Path,
    *,
    timezone: str | None = None,
    sep: str = ",",
    decimal: str = ".",
    sheet: str | int | None = None,
    fill: FillMethod = "none",
    periods: int = 8760,
    source_label: str = "",
) -> tuple[Path, TimeSeriesTable]:
    """Import CSV/Excel into ``destination`` (.parquet + .meta.yaml) in internal units."""
    table = import_timeseries(
        source,
        timezone=timezone,
        sep=sep,
        decimal=decimal,
        sheet=sheet,
        fill=fill,
        periods=periods,
        source_label=source_label,
    )
    return save_timeseries(table, destination), table


# --- projects --------------------------------------------------------------------------------


def create_project(root: Path, *, template: Template | None = None, name: str = "") -> list[Path]:
    """Create the project folders; with a template, also ``scenarios/base.yaml`` and series.

    Refuses to overwrite an existing ``project.yaml``.
    """
    if (root / PROJECT_FILE).exists():
        raise MilpEnergyError(f"{root / PROJECT_FILE} already exists; choose another folder")
    for sub in ("scenarios", "timeseries", RESULTS_DIR):
        (root / sub).mkdir(parents=True, exist_ok=True)
    project = {
        "name": name or root.name,
        "description": f"Proyecto creado con la plantilla '{template}'" if template else "",
        "scale": "building" if template == "building" else defaults.PROJECT_SCALE,
        "catalog": "default",
    }
    created = [root / PROJECT_FILE]
    created[0].write_text(
        yaml.safe_dump(project, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )
    if template is not None:
        scenario_path = root / "scenarios" / "base.yaml"
        scenario_path.write_text(
            yaml.safe_dump(_template_scenario(template), sort_keys=False, allow_unicode=True),
            encoding="utf-8",
            newline="\n",
        )
        created.append(scenario_path)
        created.append(save_timeseries(synthetic_timeseries(template), root / TIMESERIES_FILE))
    return created


# --- runs ----------------------------------------------------------------------------------


@dataclass
class RunSummary:
    run_id: str
    status: RunStatus
    run_dir: Path
    objective: float | None = None
    gap: float | None = None
    message: str = ""
    kpis: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _sha256(*parts: bytes) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(hashlib.sha256(part).digest())
    return digest.hexdigest()


def input_hash(bundle: ScenarioBundle) -> str:
    """SHA-256 of (resolved scenario + time series + catalogue)."""
    series = b""
    if bundle.timeseries is not None:
        series = bundle.timeseries.data.to_csv(index=False).encode("utf-8")
        series += bundle.timeseries.meta.model_dump_json().encode("utf-8")
    return _sha256(
        bundle.scenario.model_dump_json().encode("utf-8"),
        series,
        bundle.catalog.model_dump_json().encode("utf-8"),
    )


def make_run_id(digest: str, results_dir: Path) -> str:
    """``YYYYMMDD-HHMMSS-<hash8>``, with a numeric suffix if that folder already exists."""
    base = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{digest[:8]}"
    run_id, n = base, 2
    while (results_dir / run_id).exists():
        run_id, n = f"{base}-{n}", n + 1
    return run_id


def _versions(solver: str) -> dict[str, str]:
    out = {"milp_energy": __version__}
    for pkg in _VERSIONED_PACKAGES:
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:  # pragma: no cover
            out[pkg] = "not installed"
    if solver == "gurobi":
        try:
            out["gurobipy"] = version("gurobipy")
        except PackageNotFoundError:  # pragma: no cover
            out["gurobipy"] = "not installed"
    return out


def _load_valid(
    scenario_path: Path, point: int | None = None
) -> tuple[ScenarioBundle, ValidationReport]:
    bundle = load_bundle(scenario_path, point)
    report = validate_bundle(bundle)
    report.raise_for_errors()
    return bundle, report


def run_scenario(
    scenario_path: Path,
    *,
    run_id: str | None = None,
    variant: str | None = None,
    point: int | None = None,
) -> RunSummary:
    """Validate, solve, check and persist a scenario in ``results/<run_id>/``.

    The run is recorded in ``runs.sqlite`` (created as ``running`` unless ``run_id`` was already
    registered by :func:`submit_run`). Validation errors raise ScenarioValidationError before
    any run is recorded; solver outcomes (infeasible, failed...) are returned in the summary.
    Variants and sweep points (``point``) are resolved first; ``variant`` defaults to their
    label (see :func:`milp_energy.scenarios.overrides.run_label`).
    """
    bundle, report = _load_valid(scenario_path, point)
    variant = variant or run_label(scenario_path, point)
    scenario = bundle.scenario
    results_dir = bundle.project_root / RESULTS_DIR
    digest = input_hash(bundle)
    run_id = run_id or make_run_id(digest, results_dir)
    run_dir = results_dir / run_id
    registry = RunRegistry.for_project(bundle.project_root)
    if registry.get(run_id) is None:
        registry.create(run_id, str(scenario_path), status=RunStatus.RUNNING, variant=variant)
    registry.update(run_id, status=RunStatus.RUNNING, started_at=now())

    summary = RunSummary(run_id, RunStatus.FAILED, run_dir, warnings=list(report.warnings))
    manifest: dict[str, Any] = {
        "run_id": run_id,
        "scenario": scenario.name,
        "scenario_file": str(scenario_path),
        "variant": variant,
        "sweep_point": point,
        "input_sha256": digest,
        "versions": _versions(scenario.solver.name),
        "solver": scenario.solver.model_dump(mode="json"),
        "started_at": now(),
    }
    raw: RawResults | None = None
    try:
        raw = solve_scenario(scenario, bundle.catalog, bundle.timeseries, output_dir=run_dir)
        _postprocess(raw, bundle, summary, manifest)
    except InfeasibleModelError as exc:
        summary.status, summary.message = RunStatus.INFEASIBLE, str(exc)
    except (UnboundedModelError, NoSolutionError, MilpEnergyError) as exc:
        summary.status, summary.message = RunStatus.FAILED, str(exc)
    except Exception as exc:
        summary.status, summary.message = RunStatus.FAILED, f"{type(exc).__name__}: {exc}"
        log.exception("run %s failed", run_id)
    finally:
        if raw is not None:
            summary.objective, summary.gap = raw.objective, raw.gap
            manifest.update(_raw_manifest(raw))
        manifest |= {"status": str(summary.status), "message": summary.message}
        manifest["finished_at"] = now()
        run_dir.mkdir(parents=True, exist_ok=True)
        write_json(run_dir / MANIFEST, manifest)
        registry.update(
            run_id,
            status=summary.status,
            finished_at=now(),
            objective=summary.objective,
            mip_gap=summary.gap,
            message=summary.message or None,
        )
    return summary


def _postprocess(
    raw: RawResults, bundle: ScenarioBundle, summary: RunSummary, manifest: dict[str, Any]
) -> None:
    """KPIs, V-* checks and result files; sets the final status of a solved run."""
    started = time.perf_counter()
    kpis = compute_kpis(raw, bundle.scenario, cost_table(raw))
    checks = run_checks(raw)
    write_results(
        summary.run_dir,
        raw,
        scenario=bundle.scenario,
        catalog=bundle.catalog,
        kpis=kpis,
        checks=checks,
    )
    manifest["postprocess_seconds"] = time.perf_counter() - started
    manifest["checks_ok"] = {c.check_id: c.ok for c in checks}
    fatal = failed_fatal(checks)
    summary.kpis = kpis
    if fatal:
        summary.status = RunStatus.FAILED
        summary.message = "post-solve checks failed: " + ", ".join(
            sorted({c.check_id for c in fatal})
        )
    elif raw.slack_used:
        summary.status = RunStatus.SUCCEEDED_WITH_SLACK
        summary.message = "solution uses slack (not physical); see K-SLACK by bus"
    elif not gap_target_met(raw, bundle.scenario.solver.mip_gap):
        summary.status = RunStatus.SUCCEEDED_SUBOPTIMAL
        gap = "unknown" if raw.gap is None else f"{raw.gap:.2%}"
        summary.message = (
            f"solver stopped ({raw.termination_condition}) with gap {gap} above the target "
            f"{bundle.scenario.solver.mip_gap:.2%}; increase solver.time_limit or solver.mip_gap"
        )
    else:
        summary.status = RunStatus.SUCCEEDED


def gap_target_met(raw: RawResults, target: float) -> bool:
    """True if the solution is optimal or its relative gap is within ``target``."""
    if raw.status is SolveStatus.OPTIMAL:
        return True
    return raw.gap is not None and raw.gap <= target + 1e-9


def _raw_manifest(raw: RawResults) -> dict[str, Any]:
    return {
        "termination_condition": raw.termination_condition,
        "solve_status": str(raw.status),
        "objective": raw.objective,
        "best_bound": raw.best_bound,
        "gap": raw.gap,
        "compile_seconds": raw.compile_seconds,
        "solve_seconds": raw.solve_seconds,
        "n_variables": raw.n_variables,
        "n_binary_variables": raw.n_binary_variables,
        "n_continuous_variables": raw.n_variables - raw.n_binary_variables,
        "n_constraints": raw.n_constraints,
        "slack_enabled": raw.slack_enabled,
        "retried_with_slack": raw.retried_with_slack,
        "slack_total_MWh": float(raw.slack_energy().sum()) if raw.has_solution else None,
        "messages": raw.messages,
        "solver_details": raw.solver_details,
    }


def submit_run(
    scenario_path: Path,
    manager: JobManager,
    *,
    variant: str | None = None,
    point: int | None = None,
) -> str:
    """Validate, register as ``queued`` and hand the run to a background JobManager."""
    bundle, _ = _load_valid(scenario_path, point)
    results_dir = bundle.project_root / RESULTS_DIR
    base_id = run_id = make_run_id(input_hash(bundle), results_dir)
    n = 2
    while manager.registry.get(run_id) is not None:  # queued runs have no folder yet
        run_id, n = f"{base_id}-{n}", n + 1
    manager.registry.create(
        run_id,
        str(scenario_path),
        status=RunStatus.QUEUED,
        variant=variant or run_label(scenario_path, point),
    )
    manager.submit(run_id, scenario_path.resolve(), results_dir / run_id, point=point)
    return run_id


def submit_sweep(sweep_path: Path, manager: JobManager) -> list[str]:
    """Queue every point of a sweep (validated all together first); returns the run ids."""
    validate_scenario_file(sweep_path).raise_for_errors()
    return [
        submit_run(sweep_path, manager, point=i) for i in range(len(sweep_spec(sweep_path).values))
    ]


def run_sweep(sweep_path: Path) -> list[RunSummary]:
    """Solve every point of a sweep in this process, one after another (CLI)."""
    validate_scenario_file(sweep_path).raise_for_errors()
    return [run_scenario(sweep_path, point=i) for i in range(len(sweep_spec(sweep_path).values))]


def job_manager(project_root: Path, *, timeout_s: float | None = None) -> JobManager:
    return JobManager(RunRegistry.for_project(project_root), timeout_s=timeout_s)


def list_runs(project_root: Path, *, limit: int = 100) -> list[RunRecord]:
    return RunRegistry.for_project(project_root).list(limit=limit)


def run_directory(project_root: Path, run_id: str) -> Path:
    path = project_root / RESULTS_DIR / run_id
    if not (path / MANIFEST).is_file():
        raise MilpEnergyError(f"run '{run_id}' not found in {project_root / RESULTS_DIR}")
    return path


def export_run_files(
    project_root: Path, run_id: str, destination: Path, *, fmt: str = "xlsx"
) -> list[Path]:
    """Export a finished run as one Excel workbook or a set of CSV files."""
    run_dir = run_directory(project_root, run_id)
    if not (run_dir / "kpis.json").is_file():
        raise MilpEnergyError(f"run '{run_id}' has no results to export (see its manifest.json)")
    return export_run(run_dir, destination, fmt=fmt)


# --- UI support (read-only views of projects and runs) ---------------------------------------


def discover_projects(base: Path) -> list[Path]:
    """Project folders (containing project.yaml) directly under ``base``, sorted by name."""
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if (p / PROJECT_FILE).is_file())


def list_scenarios(project_root: Path) -> list[Path]:
    """Scenario YAML files of a project (``scenarios/*.yaml``)."""
    folder = project_root / "scenarios"
    return sorted(folder.glob("*.yaml")) if folder.is_dir() else []


@dataclass
class RunData:
    """Everything the UI shows for one run (read from ``results/<run_id>/``)."""

    run_id: str
    run_dir: Path
    manifest: dict[str, Any]
    kpis: dict[str, Any] | None
    tables: dict[str, pd.DataFrame]
    #: component id -> type ("grid_import", "heat_pump"...), from scenario.resolved.yaml.
    component_types: dict[str, str] = field(default_factory=dict)
    #: bus id -> carrier, from scenario.resolved.yaml.
    buses: dict[str, str] = field(default_factory=dict)

    @property
    def has_results(self) -> bool:
        return self.kpis is not None

    def file(self, name: str) -> Path | None:
        path = self.run_dir / name
        return path if path.is_file() else None


def load_run(project_root: Path, run_id: str) -> RunData:
    """Manifest, KPIs and result tables of a run (tables empty if the run has no solution)."""
    run_dir = run_directory(project_root, run_id)
    manifest = read_json(run_dir / MANIFEST)
    kpi_path = run_dir / KPIS
    if not kpi_path.is_file():
        return RunData(run_id, run_dir, manifest, None, {})
    types: dict[str, str] = {}
    buses: dict[str, str] = {}
    resolved = run_dir / RESOLVED_SCENARIO
    if resolved.is_file():
        data = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
        for comp in data.get("scenario", {}).get("components", []):
            types[str(comp["id"])] = str(comp["type"])
        for bus in data.get("scenario", {}).get("buses", []):
            buses[str(bus["id"])] = str(bus["carrier"])
    return RunData(
        run_id, run_dir, manifest, read_json(kpi_path), read_run_tables(run_dir), types, buses
    )


def read_run_log(project_root: Path, run_id: str, *, max_chars: int = 20_000) -> str:
    """Tail of the run's logs (child process, LP relaxation and solver), for live display."""
    run_dir = project_root / RESULTS_DIR / run_id
    parts = []
    for name in (PROCESS_LOG, RELAXATION_LOG_FILE, LOG_FILE):
        path = run_dir / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            parts.append(f"===== {name} =====\n{text}")
    text = "\n".join(parts)
    return text[-max_chars:]


def slack_by_hour(run: RunData) -> pd.DataFrame:
    """UC-8: hours with slack, ``t, bus, kind (shortage|excess), value_MW`` (empty if none)."""
    flows = run.tables.get("flows")
    columns = ["t", "bus", "kind", "value_MW"]
    if flows is None or flows.empty:
        return pd.DataFrame(columns=columns)
    shortage = flows["source"].str.startswith(SLACK_SHORTAGE_PREFIX)
    excess = flows["target"].str.startswith(SLACK_EXCESS_PREFIX)
    rows = flows[(shortage | excess) & (flows["value_MW"] > 1e-6)].copy()
    rows["kind"] = np.where(
        rows["source"].str.startswith(SLACK_SHORTAGE_PREFIX), "shortage", "excess"
    )
    rows["bus"] = np.where(rows["kind"] == "shortage", rows["target"], rows["source"])
    return rows[columns].reset_index(drop=True)


def cancel_run(manager: JobManager, run_id: str) -> bool:
    return manager.cancel(run_id)


# --- UI support: project page (UC-1) and series page (UC-2) ---------------------------------


@dataclass
class ProjectInfo:
    root: Path
    name: str
    description: str
    scale: str
    scenarios: list[Path]
    timeseries: list[Path]
    #: scenario file name -> referenced time-series file (relative), or None.
    scenario_series: dict[str, str | None]


def project_info(root: Path) -> ProjectInfo:
    """Summary of a project folder for the UI (tolerant of hand-edited YAML)."""
    if not (root / PROJECT_FILE).is_file():
        raise MilpEnergyError(f"{root} is not a project (no {PROJECT_FILE})")
    data = yaml.safe_load((root / PROJECT_FILE).read_text(encoding="utf-8")) or {}
    scenarios = list_scenarios(root)
    series: dict[str, str | None] = {}
    for path in scenarios:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            raw = {}
        value = raw.get("timeseries") if isinstance(raw, dict) else None
        series[path.name] = str(value) if value else None
    return ProjectInfo(
        root=root,
        name=str(data.get("name", root.name)),
        description=str(data.get("description", "")),
        scale=str(data.get("scale", "")),
        scenarios=scenarios,
        timeseries=list_timeseries(root),
        scenario_series=series,
    )


def add_template_scenario(root: Path, template: Template, name: str) -> Path:
    """Add ``scenarios/<name>.yaml`` from a template; creates its synthetic series if missing."""
    if not name.isidentifier():
        raise MilpEnergyError(
            f"invalid scenario name '{name}': use letters, digits and '_' (no spaces)"
        )
    path = root / "scenarios" / f"{name}.yaml"
    if path.exists():
        raise MilpEnergyError(f"{path.name} already exists in {root / 'scenarios'}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            _template_scenario(template, name=name), sort_keys=False, allow_unicode=True
        ),
        encoding="utf-8",
        newline="\n",
    )
    if not (root / TIMESERIES_FILE).is_file():
        save_timeseries(synthetic_timeseries(template), root / TIMESERIES_FILE)
    return path


def list_timeseries(root: Path) -> list[Path]:
    """Time-series tables of a project (``timeseries/*.parquet``)."""
    folder = root / "timeseries"
    return sorted(folder.glob("*.parquet")) if folder.is_dir() else []


def load_timeseries_file(path: Path) -> TimeSeriesTable:
    return load_timeseries(path)


def import_timeseries_upload(
    content: bytes,
    filename: str,
    *,
    destination: Path | None = None,
    timezone: str | None = None,
    sep: str = ",",
    decimal: str = ".",
    sheet: str | int | None = None,
    fill: FillMethod = "none",
    periods: int = 8760,
    source_label: str = "",
) -> tuple[TimeSeriesTable, Path | None]:
    """Import uploaded CSV/Excel bytes (same rules as ``import-ts``); save if ``destination``.

    Raises ScenarioValidationError with every problem found.
    """
    suffix = Path(filename).suffix.lower()
    if suffix not in (".csv", ".txt", ".xlsx", ".xls"):
        raise ScenarioValidationError([f"{filename}: use a .csv or .xlsx file"])
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / Path(filename).name
        source.write_bytes(content)
        table = import_timeseries(
            source,
            timezone=timezone,
            sep=sep,
            decimal=decimal,
            sheet=sheet,
            fill=fill,
            periods=periods,
            source_label=source_label or filename,
        )
    saved = save_timeseries(table, destination) if destination is not None else None
    return table, saved


def set_scenario_timeseries(scenario_path: Path, timeseries: Path) -> None:
    """Point a scenario's ``timeseries`` field to a file of its project (relative path)."""
    root = find_project_root(scenario_path)
    try:
        relative = timeseries.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise MilpEnergyError(f"{timeseries} is not inside the project {root}") from exc
    raw = yaml.safe_load(scenario_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise MilpEnergyError(f"{scenario_path.name}: the top level must be a mapping")
    raw["timeseries"] = relative.as_posix()
    scenario_path.write_text(
        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )


# --- UI support: scenario editor (UC-3, UC-4) ------------------------------------------------


def _component_models() -> dict[str, Any]:
    """component ``type`` -> pydantic model, from the discriminated union in domain."""
    members = get_args(get_args(Component)[0])
    return {m.model_fields["type"].default: m for m in members}


#: Editable fields of each component type, in schema order (``type`` excluded).
COMPONENT_FIELDS: dict[str, list[str]] = {
    kind: [name for name in model.model_fields if name != "type"]
    for kind, model in _component_models().items()
}
#: Catalogue category required by each technology-based component type.
COMPONENT_CATEGORY: dict[str, str] = {
    kind: str(model.technology_category)
    for kind, model in _component_models().items()
    if hasattr(model, "technology_category")
}
CARRIERS: list[str] = [str(c) for c in Carrier]


def load_scenario_raw(path: Path) -> dict[str, Any]:
    """The scenario YAML as written (values keep their unit strings)."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise MilpEnergyError(f"{path.name}: the top level must be a mapping")
    return raw


def save_scenario_raw(path: Path, raw: dict[str, Any]) -> tuple[bool, ValidationReport]:
    """Save ``raw`` if it passes the schema (strict units); then run the full validation.

    Returns ``(saved, report)``. Schema errors block saving; cross-reference and physical
    problems (unknown bus, missing series...) are reported but the file is still saved, so a
    scenario can be edited step by step.
    """
    try:
        Scenario.model_validate(raw, context=STRICT)
    except PydanticValidationError as exc:
        return False, ValidationReport(errors=format_validation_errors(exc, raw))
    path.write_text(
        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )
    return True, validate_scenario_file(path)


def catalog_for_scenario(scenario_path: Path) -> dict[str, dict[str, str]]:
    """Technologies available to a scenario: id -> {category, name, source}."""
    raw = load_scenario_raw(scenario_path)
    name = str(raw.get("catalog", DEFAULT_CATALOG))
    root = find_project_root(scenario_path)
    catalog = load_catalog(None if name == DEFAULT_CATALOG else root / name)
    return {
        tech_id: {"category": str(t.category), "name": t.name, "source": t.source}
        for tech_id, t in catalog.technologies.items()
    }


#: Initial values (unit strings, as a user would write them) for new components.
_NEW_VALUES: dict[str, Any] = dict(defaults.NEW_COMPONENT_VALUES)


def default_component(
    kind: str, component_id: str, buses: list[str], technologies: dict[str, dict[str, str]]
) -> dict[str, Any]:
    """A new component of type ``kind`` that passes the schema; the user then edits it.

    Bus fields take the first bus; ``technology`` the first catalogue entry of the right
    category; demands start at 0 MW.
    """
    if kind not in COMPONENT_FIELDS:
        raise MilpEnergyError(f"unknown component type '{kind}'")
    if not buses:
        raise MilpEnergyError("add a bus before adding components")
    component: dict[str, Any] = {"id": component_id, "type": kind}
    for name in COMPONENT_FIELDS[kind]:
        if name in ("bus", "input", "output", "output_el", "output_heat"):
            component[name] = buses[0]
        elif name == "technology":
            category = COMPONENT_CATEGORY[kind]
            matches = [t for t, info in technologies.items() if info["category"] == category]
            if not matches:
                raise MilpEnergyError(f"the catalogue has no technology of category '{category}'")
            component[name] = matches[0]
        elif name in _NEW_VALUES:
            component[name] = "0 MW" if kind == "demand" else _NEW_VALUES[name]
    return component


# --- UI support: catalogue page ----------------------------------------------------------------

#: File name of a project's own catalogue (a copy of the packaged one the user can edit).
PROJECT_CATALOG = "catalog.yaml"
TECH_CATEGORIES: list[str] = [str(c) for c in TechnologyCategory]
_CATEGORY_TECH_FIELDS: dict[str, tuple[str, ...]] = {
    "renewable": (),
    "heat_pump": ("carnot_efficiency", "sink_temperature", "cop_max"),
    "boiler": ("efficiency",),
    "electric_heater": ("efficiency",),
    "chiller": ("eer",),
    "chp": ("efficiency_el", "efficiency_th"),
    "storage": (
        "efficiency_charge",
        "efficiency_discharge",
        "self_discharge",
        "c_rate_charge",
        "c_rate_discharge",
        "min_soc",
    ),
}
#: Editable fields of a catalogue technology, per category (``category`` excluded).
TECH_FIELDS: dict[str, list[str]] = {
    category: [
        "name",
        "lifetime",
        *(("capex_energy", "capex_power") if category == "storage" else ("capex",)),
        "fom",
        "vom",
        "fixed_cost",
        "min_size",
        *_CATEGORY_TECH_FIELDS[category],
        "source",
    ]
    for category in TECH_CATEGORIES
}


def project_catalogs(root: Path) -> list[str]:
    """Catalogues a project can use: ``default`` plus the files its scenarios reference."""
    names: set[str] = set()
    for scenario in list_scenarios(root):
        try:
            names.add(str(load_scenario_raw(scenario).get("catalog", DEFAULT_CATALOG)))
        except (yaml.YAMLError, MilpEnergyError):
            continue
    if (root / PROJECT_CATALOG).is_file():
        names.add(PROJECT_CATALOG)
    names.discard(DEFAULT_CATALOG)
    return [DEFAULT_CATALOG, *sorted(names)]


def catalog_file(root: Path, name: str) -> Path:
    """Path of catalogue ``name`` (``default`` is the read-only one shipped with the package)."""
    return default_catalog_path() if name == DEFAULT_CATALOG else root / name


def load_catalog_raw(root: Path, name: str) -> dict[str, Any]:
    """The catalogue YAML as written (values keep their unit strings)."""
    path = catalog_file(root, name)
    if not path.is_file():
        raise MilpEnergyError(f"catalog file not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise MilpEnergyError(f"{path.name}: the top level must be a mapping")
    return raw


def validate_catalog_raw(raw: dict[str, Any]) -> list[str]:
    """Schema errors of a raw catalogue (strict units); empty if valid."""
    try:
        Catalog.model_validate(raw, context=STRICT)
    except PydanticValidationError as exc:
        return [
            f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}" for e in exc.errors()
        ]
    return []


def save_catalog_raw(root: Path, name: str, raw: dict[str, Any]) -> list[str]:
    """Write a project catalogue if it passes the schema; returns the errors (nothing saved)."""
    if name == DEFAULT_CATALOG:
        raise MilpEnergyError("the packaged catalogue is read-only: copy it into the project")
    errors = validate_catalog_raw(raw)
    if not errors:
        catalog_file(root, name).write_text(
            yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
            newline="\n",
        )
    return errors


def catalog_usage(root: Path, name: str) -> dict[str, list[str]]:
    """technology id -> scenario files of the project that use it from catalogue ``name``."""
    usage: dict[str, list[str]] = {}
    for scenario in list_scenarios(root):
        try:
            raw = load_scenario_raw(scenario)
        except (yaml.YAMLError, MilpEnergyError):
            continue
        if str(raw.get("catalog", DEFAULT_CATALOG)) != name:
            continue
        for comp in raw.get("components") or []:
            if isinstance(comp, dict) and comp.get("technology"):
                usage.setdefault(str(comp["technology"]), []).append(scenario.name)
    return usage


def copy_default_catalog(root: Path, scenarios: list[Path]) -> Path:
    """Copy the packaged catalogue to ``<root>/catalog.yaml`` and point ``scenarios`` at it."""
    target = root / PROJECT_CATALOG
    if target.exists():
        raise MilpEnergyError(f"{target.name} already exists in the project")
    target.write_text(
        default_catalog_path().read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
    )
    for scenario in scenarios:
        raw = load_scenario_raw(scenario)
        raw["catalog"] = PROJECT_CATALOG
        save_scenario_raw(scenario, raw)
    return target


def catalog_overview(raw: dict[str, Any], *, discount_rate: float) -> pd.DataFrame:
    """One row per technology with its annualised capacity cost (P-ANN, O-CAPEX).

    The annual cost is ``a(r, n)·capex + fom·capex`` per kW (per kWh of energy capacity for
    storage). Raises :class:`ScenarioValidationError` if the catalogue fails the schema.
    """
    errors = validate_catalog_raw(raw)
    if errors:
        raise ScenarioValidationError(errors)
    catalog = Catalog.model_validate(raw, context=STRICT)
    rows = []
    for tech_id, tech in catalog.technologies.items():
        storage = tech.category is TechnologyCategory.STORAGE
        capex = (tech.capex_energy if storage else tech.capex) or 0.0  # EUR/MWh or EUR/MW
        rows.append(
            {
                "id": tech_id,
                "category": str(tech.category),
                "name": tech.name,
                "capex": capex / 1000,
                "annual_cost": annualised_cost(capex, tech.fom, discount_rate, tech.lifetime)
                / 1000,
                "unit": "EUR/(kWh·a)" if storage else "EUR/(kW·a)",
                "lifetime_a": tech.lifetime,
                "source": tech.source,
                "provisional": "PROVISIONAL" in tech.source.upper(),
            }
        )
    return pd.DataFrame(rows)


def new_technology(category: str) -> dict[str, Any]:
    """A new technology of ``category`` that passes the schema: a copy of the first packaged
    entry of that category, with a placeholder source the user has to replace."""
    raw = load_catalog_raw(Path(), DEFAULT_CATALOG)
    for tech in (raw.get("technologies") or {}).values():
        if tech.get("category") == category:
            return {**tech, "name": "", "source": "VALOR PROVISIONAL - indicar la fuente"}
    raise MilpEnergyError(f"unknown technology category '{category}'")


# --- UI support: comparison page (UC-7) --------------------------------------------------------

#: KPI columns of :attr:`RunComparison.kpis` (besides scenario, variant and status).
COMPARISON_KPIS: tuple[str, ...] = (
    "cost_EUR_per_a",
    "cost_ex_co2_EUR_per_a",
    "co2_t_per_a",
    "lcoe_EUR_per_MWh",
    "lcoh_EUR_per_MWh",
    "self_consumption",
    "self_sufficiency",
    "curtailment_MWh",
    "slack_MWh",
    "gap",
    "solve_s",
)
_GRID_TYPES = {"grid_import", "grid_export"}
_CAP_COLUMNS = ["run_id", "component_id", "unit", "total"]
_COST_COLUMNS = ["run_id", "cost_type", "value_EUR_per_a"]


@dataclass
class RunComparison:
    """Side-by-side view of several finished runs (only those with results)."""

    #: index ``run_id``; columns scenario, variant, status and :data:`COMPARISON_KPIS`.
    kpis: pd.DataFrame
    #: run_id, component_id, unit (MW | MWh), total: installed capacity, grid links excluded.
    capacities: pd.DataFrame
    #: run_id, cost_type, value_EUR_per_a: annualised costs by type.
    costs: pd.DataFrame
    #: Requested runs left out because they have no results.
    skipped: list[str] = field(default_factory=list)


def _kpi_row(run: RunData) -> dict[str, Any]:
    kpis = run.kpis or {}
    weight = float(kpis.get("annual_weight") or 1.0)
    cost, co2 = kpis.get("K-COST", {}), kpis.get("K-CO2", {})
    return {
        "run_id": run.run_id,
        "scenario": run.manifest.get("scenario"),
        "variant": run.manifest.get("variant"),
        "status": run.manifest.get("status"),
        "cost_EUR_per_a": cost.get("annualised_EUR_per_a"),
        "cost_ex_co2_EUR_per_a": (
            float(cost.get("annualised_EUR_per_a") or 0.0)
            - float(cost.get("by_type_EUR", {}).get("co2", 0.0)) / weight
        ),
        "co2_t_per_a": co2.get("annualised_t_per_a"),
        "lcoe_EUR_per_MWh": kpis.get("K-LCOE"),
        "lcoh_EUR_per_MWh": kpis.get("K-LCOH"),
        "self_consumption": kpis.get("K-SC"),
        "self_sufficiency": kpis.get("K-SS"),
        "curtailment_MWh": float(kpis.get("K-CURT", {}).get("total_MWh", 0.0)) / weight,
        "slack_MWh": float(kpis.get("K-SLACK", {}).get("total_MWh", 0.0)) / weight,
        "gap": run.manifest.get("gap"),
        "solve_s": run.manifest.get("solve_seconds"),
    }


def compare_runs(project_root: Path, run_ids: list[str]) -> RunComparison:
    """KPIs, capacities and annualised costs of ``run_ids`` (in that order)."""
    kpi_rows: list[dict[str, Any]] = []
    caps: list[pd.DataFrame] = []
    costs: list[pd.DataFrame] = []
    skipped: list[str] = []
    for run_id in run_ids:
        run = load_run(project_root, run_id)
        if not run.has_results:
            skipped.append(run_id)
            continue
        kpi_rows.append(_kpi_row(run))
        weight = float((run.kpis or {}).get("annual_weight") or 1.0)
        cap = run.tables["capacities"]
        cap = cap[~cap["component_id"].map(run.component_types).isin(_GRID_TYPES)]
        # a storage has one row per direction: its power capacity is the larger one
        cap_max = cap.groupby(["component_id", "unit"], sort=False)["total"].max().reset_index()
        caps.append(cap_max.assign(run_id=run_id))
        cost = run.tables["costs"].groupby("cost_type", sort=False, as_index=False)["value_EUR"]
        cost_sum = cost.sum()
        costs.append(
            pd.DataFrame(
                {
                    "run_id": run_id,
                    "cost_type": cost_sum["cost_type"],
                    "value_EUR_per_a": cost_sum["value_EUR"] / weight,
                }
            )
        )
    columns = ["run_id", "scenario", "variant", "status", *COMPARISON_KPIS]
    return RunComparison(
        kpis=pd.DataFrame(kpi_rows, columns=columns).set_index("run_id"),
        capacities=(
            pd.concat(caps, ignore_index=True)[_CAP_COLUMNS]
            if caps
            else pd.DataFrame(columns=_CAP_COLUMNS)
        ),
        costs=(
            pd.concat(costs, ignore_index=True)[_COST_COLUMNS]
            if costs
            else pd.DataFrame(columns=_COST_COLUMNS)
        ),
        skipped=skipped,
    )


def abatement_costs(kpis: pd.DataFrame, reference: str, *, min_t: float = 1e-6) -> pd.Series:
    """K-ABAT (EUR/tCO2eq) of each run against ``reference``: extra annual cost per tonne
    avoided, ``(C - C_ref) / (E_ref - E)``, with ``C`` the annualised cost without the CO2
    charge (so runs with different CO2 prices compare resource costs). NaN for the reference
    itself and for runs that avoid less than ``min_t`` tonnes in absolute value."""
    if reference not in kpis.index:
        raise MilpEnergyError(f"reference run '{reference}' is not in the comparison")
    cost = kpis["cost_ex_co2_EUR_per_a"].astype(float)
    co2 = kpis["co2_t_per_a"].astype(float)
    avoided = co2[reference] - co2
    value = (cost - cost[reference]) / avoided.where(avoided.abs() > min_t)
    return value.rename("abatement_EUR_per_t")


# --- variants and sweeps (UC-7, docs/DATA_SCHEMA.md §3) -------------------------------------


def list_variants(project_root: Path) -> list[Path]:
    """Variant files of a project (``scenarios/variants/*.yaml``)."""
    folder = project_root / "scenarios" / VARIANTS_DIR
    return sorted(folder.glob("*.yaml")) if folder.is_dir() else []


def list_sweeps(project_root: Path) -> list[Path]:
    """Sweep files of a project (``scenarios/sweeps/*.yaml``)."""
    folder = project_root / "scenarios" / SWEEPS_DIR
    return sorted(folder.glob("*.yaml")) if folder.is_dir() else []


def derived_base(path: Path) -> Path | None:
    """Absolute path of the base scenario a variant or sweep file points to (None if unreadable)."""
    try:
        raw = load_scenario_raw(path)
    except (yaml.YAMLError, MilpEnergyError):
        return None
    base = raw.get("base")
    return (path.parent / str(base)).resolve() if base else None


def _write_spec(path: Path, spec: VariantSpec | SweepSpec, *, overwrite: bool) -> None:
    if path.exists() and not overwrite:
        raise MilpEnergyError(f"{path.name} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = spec.model_dump(exclude_defaults=True)
    data = {"base": spec.base, "name": spec.name, **data}  # keep the keys first
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )


def _spec_or_error[T: (VariantSpec, SweepSpec)](model: type[T], data: dict[str, Any]) -> T:
    try:
        return model.model_validate(data)
    except PydanticValidationError as exc:
        raise ScenarioValidationError(
            [f"{'.'.join(map(str, e['loc'])) or '<root>'}: {e['msg']}" for e in exc.errors()]
        ) from exc


def _relative_base(base: Path, folder: Path) -> str:
    return base.resolve().relative_to(folder.resolve(), walk_up=True).as_posix()


def save_variant(
    project_root: Path,
    base: Path,
    name: str,
    overrides: dict[str, Any],
    *,
    description: str = "",
    overwrite: bool = False,
) -> tuple[Path, ValidationReport]:
    """Write ``scenarios/variants/<name>.yaml`` and validate the scenario it resolves to.

    Raises ScenarioValidationError if the variant itself is malformed (name, empty base);
    problems of the resolved scenario (bad path, wrong unit...) come back in the report.
    """
    folder = project_root / "scenarios" / VARIANTS_DIR
    spec = _spec_or_error(
        VariantSpec,
        {
            "base": _relative_base(base, folder),
            "name": name,
            "description": description,
            "overrides": overrides,
        },
    )
    path = folder / f"{spec.name}.yaml"
    _write_spec(path, spec, overwrite=overwrite)
    return path, validate_scenario_file(path)


def save_sweep(
    project_root: Path,
    base: Path,
    name: str,
    parameter: str,
    values: list[Any],
    *,
    overrides: dict[str, Any] | None = None,
    description: str = "",
    overwrite: bool = False,
) -> tuple[Path, ValidationReport]:
    """Write ``scenarios/sweeps/<name>.yaml`` and validate every point (see save_variant)."""
    folder = project_root / "scenarios" / SWEEPS_DIR
    spec = _spec_or_error(
        SweepSpec,
        {
            "base": _relative_base(base, folder),
            "name": name,
            "description": description,
            "parameter": parameter,
            "values": values,
            "overrides": overrides or {},
        },
    )
    path = folder / f"{spec.name}.yaml"
    _write_spec(path, spec, overwrite=overwrite)
    return path, validate_scenario_file(path)


def delete_derived_scenario(project_root: Path, path: Path) -> None:
    """Delete a variant or sweep file of the project (never a base scenario or anything else)."""
    allowed = {(project_root / "scenarios" / d).resolve() for d in (VARIANTS_DIR, SWEEPS_DIR)}
    if path.resolve().parent not in allowed or path.suffix != ".yaml":
        raise MilpEnergyError(f"{path} is not a variant or sweep file of this project")
    path.unlink()


_NOT_OVERRIDABLE = {"id", "type", "technology", "description", "bus", "input", "output"}


def override_paths(raw: dict[str, Any]) -> list[str]:
    """Override paths suggested for a base scenario: economics, constraints and the scalar
    fields of each component (``components[<id>].<field>``, capacity and operation included)."""
    paths = ["economics.co2_price", "constraints.co2_cap", "economics.discount_rate"]
    for section in ("economics", "constraints"):
        paths += [f"{section}.{key}" for key in raw.get(section) or {}]
    for comp in raw.get("components") or []:
        if not isinstance(comp, dict) or "id" not in comp:
            continue
        prefix = f"components[{comp['id']}]"
        for key, value in comp.items():
            if key in _NOT_OVERRIDABLE or key.startswith("output_"):
                continue
            if isinstance(value, dict):
                paths += [f"{prefix}.{key}.{sub}" for sub in value]
            else:
                paths.append(f"{prefix}.{key}")
        if "capacity" in COMPONENT_FIELDS.get(str(comp.get("type")), []):
            paths.append(f"{prefix}.capacity.max")
    return list(dict.fromkeys(paths))


def sweep_points(path: Path) -> list[str]:
    """Labels ``<parameter>=<value>`` of the points of a sweep file."""
    spec = sweep_spec(path)
    return [point_label(spec, i) for i in range(len(spec.values))]


def sweep_run_labels(path: Path) -> list[str]:
    """The ``variant`` label each point's runs get (``<sweep name>: <parameter>=<value>``)."""
    spec = sweep_spec(path)
    return [f"{spec.name}: {point_label(spec, i)}" for i in range(len(spec.values))]


# --- UI support: energy-flow diagram (Escenario > Diagrama) ----------------------------------

Diagram = dg.Diagram
DiagramReport = dg.DiagramReport
DiagramError = dg.DiagramError
DIAGRAMS_DIR = "diagrams"


def diagram_layout_path(scenario_path: Path) -> Path:
    """Layout of a scenario's diagram: ``scenarios/diagrams/<name>.yaml`` (DATA_SCHEMA §2.1)."""
    return scenario_path.parent / DIAGRAMS_DIR / f"{scenario_path.stem}.yaml"


def load_diagram(scenario_path: Path) -> dg.Diagram:
    """Diagram of a scenario file plus its layout (missing or broken layout = default order)."""
    raw = load_scenario_raw(scenario_path)
    layout_path = diagram_layout_path(scenario_path)
    layout: dict[str, Any] = {}
    if layout_path.is_file():
        try:
            data = yaml.safe_load(layout_path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            log.warning("ignoring unreadable diagram layout %s", layout_path)
        else:
            layout = data if isinstance(data, dict) else {}
    return dg.from_scenario(raw, layout)


def save_diagram(scenario_path: Path, diagram: dg.Diagram) -> tuple[bool, ValidationReport]:
    """Write the scenario derived from ``diagram`` and its layout (``save_scenario_raw`` rules)."""
    raw, layout = dg.to_scenario(load_scenario_raw(scenario_path), diagram)
    saved, report = save_scenario_raw(scenario_path, raw)
    if saved:
        layout_path = diagram_layout_path(scenario_path)
        layout_path.parent.mkdir(parents=True, exist_ok=True)
        layout_path.write_text(
            yaml.safe_dump(layout, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
            newline="\n",
        )
    return saved, report


def scenario_series_columns(scenario_path: Path) -> set[str] | None:
    """Columns of the series table a scenario uses; None if it has none or it can't be read."""
    try:
        raw = load_scenario_raw(scenario_path)
        value = raw.get("timeseries")
        if not value:
            return None
        table = load_timeseries(find_project_root(scenario_path) / str(value))
    except (MilpEnergyError, OSError, ValueError, yaml.YAMLError):
        return None
    return {str(c) for c in table.data.columns}


def diagram_report(scenario_path: Path, diagram: dg.Diagram) -> dg.DiagramReport:
    """Live checks of the diagram, including catalogue and series references."""
    techs: dict[str, str] | None
    try:
        techs = {t: info["category"] for t, info in catalog_for_scenario(scenario_path).items()}
    except (MilpEnergyError, OSError, ValueError, yaml.YAMLError, PydanticValidationError):
        techs = None
    return dg.validate(
        diagram, technologies=techs, series_columns=scenario_series_columns(scenario_path)
    )


# --- UI support: default values ("Restaurar valores por defecto") ----------------------------

_DEFAULT_TEMPLATE: Template = "community"


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )


def restore_default_project(root: Path) -> None:
    """Reset ``project.yaml`` to the defaults (keeps the project name)."""
    data = yaml.safe_load((root / PROJECT_FILE).read_text(encoding="utf-8")) or {}
    name = str(data.get("name") or root.name) if isinstance(data, dict) else root.name
    _write_yaml(
        root / PROJECT_FILE,
        {
            "name": name,
            "description": "",
            "scale": defaults.PROJECT_SCALE,
            "catalog": defaults.PROJECT_CATALOG,
        },
    )


def restore_default_series(root: Path) -> Path:
    """Overwrite ``timeseries/base.parquet`` with the default synthetic series."""
    return save_timeseries(synthetic_timeseries(_DEFAULT_TEMPLATE), root / TIMESERIES_FILE)


def restore_default_catalog(root: Path) -> Path | None:
    """Overwrite the project's ``catalog.yaml`` (if any) with the packaged catalogue."""
    target = root / PROJECT_CATALOG
    if not target.is_file():
        return None
    target.write_text(
        default_catalog_path().read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
    )
    return target


def restore_default_scenario(scenario_path: Path) -> None:
    """Overwrite a scenario with the default one (same name) and drop its diagram layout."""
    root = find_project_root(scenario_path)
    _write_yaml(scenario_path, _template_scenario(_DEFAULT_TEMPLATE, name=scenario_path.stem))
    diagram_layout_path(scenario_path).unlink(missing_ok=True)
    if not (root / TIMESERIES_FILE).is_file():
        restore_default_series(root)


# --- UI support: step gating ------------------------------------------------------------------

PENDING, INCOMPLETE, COMPLETE = "pendiente", "incompleto", "completo"
#: (key, label) of the UI steps, in order.
STEPS: list[tuple[str, str]] = [
    ("proyecto", "Proyecto"),
    ("entradas", "Entradas"),
    ("escenario", "Escenario"),
    ("ejecutar", "Ejecutar"),
    ("resultados", "Resultados"),
    ("comparar", "Comparar"),
]
#: Step that must be complete to unlock each step.
STEP_REQUIRES: dict[str, str | None] = {
    "proyecto": None,
    "entradas": "proyecto",
    "escenario": "entradas",
    "ejecutar": "escenario",
    "resultados": "ejecutar",
    "comparar": "ejecutar",
}
STEPS_FILE = ".steps.json"
_FINISHED = {
    RunStatus.SUCCEEDED,
    RunStatus.SUCCEEDED_WITH_SLACK,
    RunStatus.SUCCEEDED_SUBOPTIMAL,
    RunStatus.INFEASIBLE,
}
_StepResult = tuple[str, list[str], list[Path]]


@dataclass
class StepState:
    key: str
    label: str
    #: ``pendiente`` (nothing done), ``incompleto`` (started, something missing) or ``completo``.
    status: str
    #: What is missing for the step to be complete (shown in the UI).
    missing: list[str] = field(default_factory=list)
    #: Input files changed since the step was last complete (when it is no longer complete).
    changed: list[str] = field(default_factory=list)
    unlocked: bool = False
    #: Label of the step to complete first, when locked.
    blocked_by: str | None = None


def _series_roles(columns: set[str]) -> list[str]:
    """Labels of the required series roles not covered by ``columns``."""
    return [
        label
        for label, prefix, suffix in defaults.REQUIRED_SERIES.values()
        if not any(c.startswith(prefix) and c.endswith(suffix) for c in columns)
    ]


def _project_step(root: Path | None) -> _StepResult:
    if root is None or not (root / PROJECT_FILE).is_file():
        return PENDING, ["crea o elige un proyecto"], []
    try:
        data = yaml.safe_load((root / PROJECT_FILE).read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        data = {}
    missing = []
    if not isinstance(data, dict) or not str(data.get("name") or "").strip():
        missing.append("el proyecto no tiene nombre (project.yaml)")
    elif data.get("scale", "district") not in ("building", "district"):
        missing.append("la escala del proyecto debe ser «building» o «district»")
    return (INCOMPLETE if missing else COMPLETE), missing, [root / PROJECT_FILE]


def _series_missing(files: list[Path]) -> tuple[list[str], list[Path]]:
    """Missing series roles of the best table in ``files``, and that table."""
    if not files:
        return ["importa una tabla de series temporales"], []
    best: tuple[list[str], list[Path]] | None = None
    for path in files:
        try:
            columns = {str(c) for c in load_timeseries(path).data.columns}
        except (MilpEnergyError, OSError, ValueError):
            continue
        lacking = [f"falta una serie con {label}" for label in _series_roles(columns)]
        if best is None or len(lacking) < len(best[0]):
            best = (lacking, [path])
    return best if best is not None else (["no se puede leer ninguna tabla de series"], [])


def _catalog_missing(root: Path, name: str) -> list[str]:
    try:
        raw = load_catalog_raw(root, name)
        errors = validate_catalog_raw(raw)
    except (MilpEnergyError, yaml.YAMLError):
        return [f"no se puede leer el catálogo «{name}»"]
    if errors:
        return [f"el catálogo «{name}» no es válido"]
    if not raw.get("technologies"):
        return ["el catálogo no tiene ninguna tecnología"]
    return []


def _inputs_step(root: Path, scenario: Path | None) -> _StepResult:
    """Series with the required roles (those of ``scenario`` if it has one) and a catalogue."""
    files = list_timeseries(root)
    catalog_name = DEFAULT_CATALOG
    if scenario is not None and scenario.is_file():
        try:
            raw = load_scenario_raw(scenario)
        except (MilpEnergyError, yaml.YAMLError):
            raw = {}
        if raw.get("timeseries") and (root / str(raw["timeseries"])).is_file():
            files = [root / str(raw["timeseries"])]
        catalog_name = str(raw.get("catalog", DEFAULT_CATALOG))
    missing, inputs = _series_missing(files)
    missing += _catalog_missing(root, catalog_name)
    if catalog_name != DEFAULT_CATALOG:
        inputs.append(catalog_file(root, catalog_name))
    if not files:
        return PENDING, missing, inputs
    return (INCOMPLETE if missing else COMPLETE), missing, inputs


def _scenario_step(scenario: Path | None) -> _StepResult:
    if scenario is None or not scenario.is_file():
        return PENDING, ["crea o elige un escenario"], []
    inputs = [scenario, diagram_layout_path(scenario)]
    try:
        diagram = load_diagram(scenario)
    except (MilpEnergyError, yaml.YAMLError) as exc:
        return INCOMPLETE, [f"no se puede leer el escenario: {exc}"], inputs
    missing = [f"diagrama: {m}" for m in diagram_report(scenario, diagram).messages()]
    missing += validate_scenario_file(scenario).errors
    return (INCOMPLETE if missing else COMPLETE), missing, inputs


def _file_digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()[:12] if path.is_file() else ""


def step_states(
    root: Path | None, scenario: Path | None = None, *, record: bool = True
) -> dict[str, StepState]:
    """Status of every UI step, computed from the project files (docs/ARCHITECTURE.md §5).

    A step is unlocked when the step it requires (``STEP_REQUIRES``) is complete. With
    ``record``, the input digests of complete steps are kept in ``<project>/.steps.json``, so a
    step that stops being complete can say which input file changed.
    """
    computed: dict[str, _StepResult] = {"proyecto": _project_step(root)}
    if root is not None and computed["proyecto"][0] == COMPLETE:
        computed["entradas"] = _inputs_step(root, scenario)
        computed["escenario"] = _scenario_step(scenario)
        has_registry = (root / "runs.sqlite").is_file()
        finished = has_registry and any(r.status in _FINISHED for r in list_runs(root))
        run_missing = [] if finished else ["lanza una ejecución y espera a que termine"]
        for key in ("ejecutar", "resultados", "comparar"):
            computed[key] = (COMPLETE if finished else PENDING, list(run_missing), [])
    else:
        for key in ("entradas", "escenario", "ejecutar", "resultados", "comparar"):
            computed[key] = (PENDING, [], [])

    record_path = root / STEPS_FILE if root is not None else None
    history: dict[str, dict[str, str]] = {}
    if record_path is not None and record_path.is_file():
        try:
            history = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            history = {}
    labels = dict(STEPS)
    states: dict[str, StepState] = {}
    upstream: list[Path] = []
    new_history = dict(history)
    for key, label in STEPS:
        status, missing, inputs = computed[key]
        upstream = [*upstream, *inputs]
        digests = {
            (p.relative_to(root).as_posix() if root is not None else p.name): _file_digest(p)
            for p in upstream
        }
        changed: list[str] = []
        if status == COMPLETE:
            new_history[key] = digests
        elif key in history:
            old = history[key]
            changed = sorted(f for f in set(old) | set(digests) if old.get(f) != digests.get(f))
        required = STEP_REQUIRES[key]
        unlocked = required is None or states[required].status == COMPLETE
        states[key] = StepState(
            key=key,
            label=label,
            status=status,
            missing=missing,
            changed=changed,
            unlocked=unlocked,
            blocked_by=None if unlocked or required is None else labels[required],
        )
    if record and record_path is not None and new_history != history:
        record_path.write_text(json.dumps(new_history, indent=1), encoding="utf-8")
    return states
