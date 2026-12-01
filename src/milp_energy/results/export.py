"""Persist a run in ``results/<run_id>/`` (docs/DATA_SCHEMA.md §6) and export to Excel."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from milp_energy.catalog import resolve_technology
from milp_energy.domain import Catalog, Scenario
from milp_energy.results.checks import REL_TOL, CheckResult, bus_net_flows, flow_capacities
from milp_energy.results.kpis import cost_table
from milp_energy.solve import RawResults

log = logging.getLogger(__name__)

MANIFEST = "manifest.json"
RESOLVED_SCENARIO = "scenario.resolved.yaml"
FLOWS = "flows.parquet"
STORAGE = "storage.parquet"
STATUS = "status.parquet"
CAPACITIES = "capacities.parquet"
COSTS = "costs.parquet"
KPIS = "kpis.json"
BALANCE_CHECK = "balance_check.json"
ENTITIES = "entities.json"
EXCEL = "results.xlsx"


def _split(flow_id: str) -> tuple[str, str]:
    source, _, target = flow_id.partition("->")
    return source, target


def flows_long(raw: RawResults, scenario: Scenario) -> pd.DataFrame:
    """``t, flow_id, source, target, carrier, value_MW``."""
    carriers = {b.id: str(b.carrier) for b in scenario.buses}
    long = (
        raw.flows.rename_axis("t")
        .reset_index()
        .melt(id_vars="t", var_name="flow_id", value_name="value_MW")
    )
    meta = pd.DataFrame(
        {
            "flow_id": raw.flows.columns,
            "source": [_split(f)[0] for f in raw.flows.columns],
            "target": [_split(f)[1] for f in raw.flows.columns],
            "carrier": [
                carriers.get(str(raw.flow_table.loc[f, "bus_id"]), "") for f in raw.flows.columns
            ],
        }
    )
    long = long.merge(meta, on="flow_id", how="left")
    return long[["t", "flow_id", "source", "target", "carrier", "value_MW"]]


def storage_long(raw: RawResults) -> pd.DataFrame:
    """``t, storage_id, energy_MWh, charge_MW, discharge_MW``; energy at the end of step t."""
    frames = []
    for sid, row in raw.storages.iterrows():
        frames.append(
            pd.DataFrame(
                {
                    "t": np.arange(raw.periods),
                    "storage_id": str(sid),
                    "energy_MWh": raw.storage_content[sid].to_numpy()[1:],
                    "charge_MW": raw.flows[row["charge_flow"]].to_numpy(),
                    "discharge_MW": raw.flows[row["discharge_flow"]].to_numpy(),
                }
            )
        )
    columns = ["t", "storage_id", "energy_MWh", "charge_MW", "discharge_MW"]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=columns)


def status_long(raw: RawResults) -> pd.DataFrame:
    """``t, flow_id, on`` for flows with on/off operation."""
    if raw.status_on.empty:
        return pd.DataFrame(columns=["t", "flow_id", "on"])
    long = (
        raw.status_on.rename_axis("t")
        .reset_index()
        .melt(id_vars="t", var_name="flow_id", value_name="on")
    )
    long["on"] = long["on"].astype(int)
    return long


def capacities_table(raw: RawResults) -> pd.DataFrame:
    """``component_id, flow_id, unit, existing, new, total, installed`` (MW or MWh)."""
    caps = {str(k): float(v) for k, v in flow_capacities(raw).items()}
    rows: list[dict[str, Any]] = []
    table = raw.flow_table
    inv = raw.investments
    inv_rows = {str(k): v for k, v in inv.to_dict(orient="index").items()}
    for fid, row in table.iterrows():
        if row["kind"] in ("demand", "slack_shortage", "slack_excess", "converter_input"):
            continue
        total = caps[str(fid)]
        if not np.isfinite(total):
            continue
        inv_id = row["investment_id"]
        if isinstance(inv_id, str):
            record = inv_rows[inv_id]
            existing, new = float(record["existing"]), float(record["new"])
            installed = bool(record["installed"])
        else:
            existing, new, installed = total, 0.0, total > 0
        rows.append(
            {
                "component_id": row["component_id"],
                "flow_id": str(fid),
                "unit": "MW",
                "existing": existing,
                "new": new,
                "total": total,
                "installed": installed,
            }
        )
    for sid, row in raw.storages.iterrows():
        inv_id = None
        if not inv.empty:
            match = inv[(inv["component_id"] == sid) & (inv["target"] == "storage")]
            inv_id = match.index[0] if len(match) else None
        if inv_id is not None:
            record = inv_rows[str(inv_id)]
            existing, new = float(record["existing"]), float(record["new"])
            installed = bool(record["installed"])
        else:
            existing, new, installed = float(row["capacity"]), 0.0, float(row["capacity"]) > 0
        rows.append(
            {
                "component_id": str(sid),
                "flow_id": None,
                "unit": "MWh",
                "existing": existing,
                "new": new,
                "total": float(row["capacity"]),
                "installed": installed,
            }
        )
    columns = ["component_id", "flow_id", "unit", "existing", "new", "total", "installed"]
    return pd.DataFrame(rows, columns=columns)


def balance_report(raw: RawResults, checks: list[CheckResult]) -> dict[str, Any]:
    """Per-bus balance errors plus the result of every V-* check."""
    net = bus_net_flows(raw)
    buses: dict[str, Any] = {}
    for bus in net.columns:
        cols = raw.flow_table.index[raw.flow_table["bus_id"] == bus]
        peak = float(raw.flows[list(cols)].abs().max().max()) if len(cols) else 0.0
        err = float(net[bus].abs().max())
        buses[str(bus)] = {
            "max_abs_error_MW": err,
            "max_rel_error": err / max(1.0, peak),
            "ok": err <= REL_TOL * max(1.0, peak),
        }
    return {
        "ok": all(b["ok"] for b in buses.values()),
        "buses": buses,
        "checks": [
            {
                "id": c.check_id,
                "ok": c.ok,
                "max_error": c.max_error,
                "tolerance": c.tolerance,
                "detail": c.detail,
            }
            for c in checks
        ],
    }


def resolved_scenario(scenario: Scenario, catalog: Catalog) -> dict[str, Any]:
    """Scenario plus the technology parameters actually used (catalogue + overrides)."""
    technologies: dict[str, Any] = {}
    for comp in scenario.components:
        if getattr(comp, "technology", None) is not None:
            tech = resolve_technology(catalog, comp)  # type: ignore[arg-type]
            technologies[comp.id] = tech.model_dump(mode="json", exclude_none=True)
    return {
        "scenario": scenario.model_dump(mode="json", exclude_none=True),
        "resolved_technologies": technologies,
    }


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8", newline="\n"
    )


def write_results(
    run_dir: Path,
    raw: RawResults,
    *,
    scenario: Scenario,
    catalog: Catalog,
    kpis: dict[str, Any],
    checks: list[CheckResult],
) -> None:
    """Write every result file of DATA_SCHEMA §6 except the manifest (written by the caller)."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / RESOLVED_SCENARIO).write_text(
        yaml.safe_dump(resolved_scenario(scenario, catalog), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )
    flows_long(raw, scenario).to_parquet(run_dir / FLOWS, index=False)
    storage_long(raw).to_parquet(run_dir / STORAGE, index=False)
    status_long(raw).to_parquet(run_dir / STATUS, index=False)
    capacities = capacities_table(raw)
    capacities.to_parquet(run_dir / CAPACITIES, index=False)
    costs = cost_table(raw)
    costs.to_parquet(run_dir / COSTS, index=False)
    write_json(run_dir / KPIS, kpis)
    write_json(run_dir / BALANCE_CHECK, balance_report(raw, checks))
    write_excel(run_dir / EXCEL, kpis, capacities, costs, raw.flows)
    log.info("results written to %s", run_dir)


def _flatten(data: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    rows: list[tuple[str, Any]] = []
    for key, value in data.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            rows.extend(_flatten(value, f"{name}."))
        else:
            rows.append((name, value))
    return rows


def write_excel(
    path: Path,
    kpis: dict[str, Any],
    capacities: pd.DataFrame,
    costs: pd.DataFrame,
    flows: pd.DataFrame,
) -> None:
    """Sheets: KPIs, Capacidades, Costes, Flujos horarios (wide, MW)."""
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(_flatten(kpis), columns=["kpi", "valor"]).to_excel(
            writer, sheet_name="KPIs", index=False
        )
        capacities.to_excel(writer, sheet_name="Capacidades", index=False)
        costs.to_excel(writer, sheet_name="Costes", index=False)
        flows.rename_axis("t").to_excel(writer, sheet_name="Flujos horarios")


def read_run_tables(run_dir: Path) -> dict[str, pd.DataFrame]:
    """Load the Parquet tables of a persisted run."""
    names = {"flows": FLOWS, "storage": STORAGE, "status": STATUS}
    names |= {"capacities": CAPACITIES, "costs": COSTS}
    return {key: pd.read_parquet(run_dir / name) for key, name in names.items()}


def read_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def export_run(run_dir: Path, destination: Path, *, fmt: str) -> list[Path]:
    """Export a persisted run as ``xlsx`` (one workbook) or ``csv`` (one file per table)."""
    destination.mkdir(parents=True, exist_ok=True)
    tables = read_run_tables(run_dir)
    kpis = read_json(run_dir / KPIS)
    if fmt == "xlsx":
        flows = tables["flows"].pivot(index="t", columns="flow_id", values="value_MW")
        target = destination / f"{run_dir.name}.xlsx"
        write_excel(target, kpis, tables["capacities"], tables["costs"], flows)
        return [target]
    if fmt == "csv":
        written = []
        for key, df in tables.items():
            target = destination / f"{key}.csv"
            df.to_csv(target, index=False, encoding="utf-8")
            written.append(target)
        kpi_path = destination / "kpis.csv"
        pd.DataFrame(_flatten(kpis), columns=["kpi", "valor"]).to_csv(
            kpi_path, index=False, encoding="utf-8"
        )
        return [*written, kpi_path]
    raise ValueError(f"unknown export format '{fmt}' (use 'xlsx' or 'csv')")
