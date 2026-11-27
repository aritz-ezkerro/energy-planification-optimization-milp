"""Post-solve physical checks V-* (docs/VALIDATION_PLAN.md §2).

They recompute the physics from RawResults, independently of oemof, so that a compiler bug
(wrong sign, lost energy, missing cost term) is detected instead of silently reported. They do
not re-check conversion factors (C-CONV) or fixed profiles (C-FIX) yet: V-CONV is planned.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from milp_energy.errors import EnergyBalanceError
from milp_energy.solve import RawResults

REL_TOL = 1e-6


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    ok: bool
    max_error: float
    tolerance: float
    detail: str = ""


def bus_net_flows(raw: RawResults) -> pd.DataFrame:
    """Net injection per bus and step (MW): sum(in) - sum(out), slack included."""
    signs = raw.flow_table["sign"]
    buses = raw.flow_table["bus_id"]
    signed = raw.flows * signs.reindex(raw.flows.columns).to_numpy()
    return signed.T.groupby(buses.reindex(raw.flows.columns).to_numpy()).sum().T


def check_energy_balance(raw: RawResults) -> CheckResult:
    """V-BAL: |sum in - sum out| <= 1e-6 * max(1, bus peak) for every bus and step."""
    net = bus_net_flows(raw)
    worst_bus, worst_err, worst_tol, worst_margin, ok = "", 0.0, 0.0, -np.inf, True
    for bus in net.columns:
        cols = raw.flow_table.index[raw.flow_table["bus_id"] == bus]
        peak = float(raw.flows[list(cols)].abs().max().max()) if len(cols) else 0.0
        tol = REL_TOL * max(1.0, peak)
        err = float(net[bus].abs().max())
        if err > tol:
            ok = False
        if err - tol > worst_margin:
            worst_bus, worst_err, worst_tol, worst_margin = str(bus), err, tol, err - tol
    return CheckResult("V-BAL", ok, worst_err, worst_tol, f"worst bus '{worst_bus}'")


def check_storages(raw: RawResults) -> list[CheckResult]:
    """V-STO (C-STO-1, C-STO-2) and V-CYC (C-STO-3) per storage."""
    out: list[CheckResult] = []
    dt = raw.dt_h
    for sid, row in raw.storages.iterrows():
        content = raw.storage_content[sid].to_numpy()
        charge = raw.flows[row["charge_flow"]].to_numpy()
        discharge = raw.flows[row["discharge_flow"]].to_numpy()
        expected = (
            content[:-1] * (1.0 - row["loss_rate"]) ** dt
            + row["efficiency_charge"] * charge * dt
            - discharge / row["efficiency_discharge"] * dt
        )
        capacity = float(row["capacity"])
        tol = REL_TOL * max(1.0, capacity)
        err = float(np.abs(content[1:] - expected).max()) if len(expected) else 0.0
        low = row["min_soc"] * capacity - content
        high = content - capacity
        bound_err = float(max(low.max(), high.max(), 0.0))
        out.append(
            CheckResult(
                "V-STO", err <= tol and bound_err <= tol, max(err, bound_err), tol, str(sid)
            )
        )
        cyc = abs(float(content[-1] - content[0]))
        out.append(CheckResult("V-CYC", cyc <= tol, cyc, tol, str(sid)))
    return out


def flow_capacities(raw: RawResults) -> pd.Series:
    """Total capacity per flow (MW); NaN where the flow is unbounded."""
    caps = raw.flow_table["nominal_capacity"].astype(float).copy()
    if not raw.investments.empty:
        inv = raw.flow_table["investment_id"].dropna()
        caps.loc[inv.index] = raw.investments.loc[inv.to_numpy(), "total"].to_numpy()
    return caps


def check_capacities(raw: RawResults) -> CheckResult:
    """V-CAP: P_{f,t} <= capacity_f (1 + 1e-6)."""
    caps = flow_capacities(raw).dropna()
    worst, worst_flow = 0.0, ""
    for fid, cap in caps.items():
        excess = float((raw.flows[fid] - cap * (1 + REL_TOL) - REL_TOL).max())
        if excess > worst:
            worst, worst_flow = excess, str(fid)
    return CheckResult("V-CAP", worst <= 0.0, worst, 0.0, worst_flow)


def objective_terms(raw: RawResults) -> dict[str, float]:
    """Recompute the objective (MATH §4) from the solution, by term."""
    dt = raw.dt_h
    cols = list(raw.variable_costs.columns)
    variable = float((raw.variable_costs[cols] * raw.flows[cols]).to_numpy().sum() * dt)
    slack_ids = raw.flow_table.index[
        raw.flow_table["kind"].isin(["slack_shortage", "slack_excess"])
    ]
    slack_cols = [c for c in cols if c in set(slack_ids)]
    slack = float((raw.variable_costs[slack_cols] * raw.flows[slack_cols]).to_numpy().sum() * dt)
    capex = 0.0
    if not raw.investments.empty:
        inv = raw.investments
        capex = float((inv["ep_costs"] * inv["new"]).sum())
        capex += float((inv["offset"] * inv["installed"].astype(float) * inv["nonconvex"]).sum())
    startup = 0.0
    if not raw.startups.empty:
        costs = raw.flow_table.loc[raw.startups.columns, "startup_cost"].to_numpy()
        startup = float((raw.startups.to_numpy() * costs).sum())
    return {
        "variable": variable - slack,
        "slack": slack,
        "capex": capex,
        "startup": startup,
        "total": variable + capex + startup,
    }


def check_objective(raw: RawResults) -> CheckResult:
    """V-OBJ: recomputed objective equals the solver objective (1e-6 relative)."""
    recomputed = objective_terms(raw)["total"]
    solver = raw.objective if raw.objective is not None else float("nan")
    tol = REL_TOL * max(1.0, abs(solver))
    err = abs(recomputed - solver)
    return CheckResult("V-OBJ", bool(err <= tol), err, tol, f"recomputed {recomputed:.6g}")


def emissions(raw: RawResults) -> float:
    """Total emissions in tCO2eq over the horizon."""
    cols = list(raw.emission_factors.columns)
    if not cols:
        return 0.0
    return float((raw.emission_factors[cols] * raw.flows[cols]).to_numpy().sum() * raw.dt_h)


def check_co2(raw: RawResults) -> CheckResult:
    """V-CO2: recomputed emissions <= cap (prorated to the horizon)."""
    if raw.co2_cap is None:
        return CheckResult("V-CO2", True, 0.0, 0.0, "no cap")
    total = emissions(raw)
    tol = REL_TOL * max(1.0, raw.co2_cap)
    excess = max(0.0, total - raw.co2_cap)
    return CheckResult("V-CO2", excess <= tol, excess, tol, f"emissions {total:.6g} t")


def run_checks(raw: RawResults) -> list[CheckResult]:
    if not raw.has_solution:
        raise ValueError("no solution to check")
    return [
        check_energy_balance(raw),
        *check_storages(raw),
        check_capacities(raw),
        check_objective(raw),
        check_co2(raw),
    ]


def assert_energy_balance(raw: RawResults) -> list[CheckResult]:
    """Run all V-* checks and raise EnergyBalanceError if any fails (used after every solve)."""
    results = run_checks(raw)
    failed = [r for r in results if not r.ok]
    if failed:
        lines = [
            f"{r.check_id} {r.detail}: error {r.max_error:.3g} > tolerance {r.tolerance:.3g}"
            for r in failed
        ]
        raise EnergyBalanceError(
            "post-solve checks failed (likely a compiler bug):\n" + "\n".join(lines)
        )
    return results
