"""HiGHS through Pyomo appsi, with an LP-rounding MIP start (docs/MATH_FORMULATION.md S-WARM).

On/off binaries (C-OP-NC) make the LP relaxation ignore minimum loads, and HiGHS' own
heuristics may find a poor first incumbent on large horizons. When the model has on/off
binaries, this module:

1. solves the LP relaxation (binaries relaxed to [0, 1]);
2. rounds the binaries from the relaxed flows: u_t = 1 if P_t > 0 and
   P_t >= min_load * capacity / 2; start-ups follow from u (u_{-1} = 0) and investment binaries
   are 1 if the relaxed investment is > 0;
3. passes only those integer values to HiGHS as a MIP start; HiGHS completes the continuous
   variables by an LP and keeps it as incumbent if feasible, then solves the MILP.

The relaxation does not change the optimum: it only provides a starting incumbent. If the
rounded start is infeasible, HiGHS ignores it.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyomo.environ as po
from pyomo.contrib import appsi

log = logging.getLogger(__name__)

RELAXATION_LOG_FILE = "solver_relaxation.log"
#: Share of the time limit the LP relaxation may use.
RELAXATION_TIME_SHARE = 0.5


@dataclass(frozen=True)
class OnOffFlow:
    """A flow with C-OP-NC binaries: (source, target) oemof nodes and its operating data."""

    source: Any
    target: Any
    min_load: float
    #: Fixed capacity in MW, or ``None`` if it is an investment (read from the relaxation).
    capacity: float | None


def _block(model: Any, name: str) -> Any:
    return getattr(model, name, None)


def _var(block: Any, name: str) -> Any:
    return getattr(block, name, None) if block is not None else None


def _value(var: Any) -> float:
    value = var.value
    return 0.0 if value is None else float(value)


def _run(model: Any, options: dict[str, Any], *, load: bool, warmstart: bool) -> Any:
    opt = appsi.solvers.Highs()
    opt.config.load_solution = False
    opt.config.warmstart = warmstart
    opt.highs_options = options
    result = opt.solve(model)
    if load and result.best_feasible_objective is not None:
        result.solution_loader.load_vars()
    return result


def _info(result: Any, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    tc = result.termination_condition
    bfo = result.best_feasible_objective
    bob = result.best_objective_bound
    gap = abs(bfo - bob) / abs(bfo) if bfo not in (None, 0) and bob is not None else None
    info = {
        "termination_condition": tc.name,
        "optimal": tc == appsi.base.TerminationCondition.optimal,
        "objective": bfo,
        "best_feasible_objective": bfo,
        "best_objective_bound": bob,
        "gap": gap,
    }
    info.update(extra or {})
    return info


def _round_on_off(model: Any, flows: list[OnOffFlow], rounded: dict[int, float]) -> None:
    """u_t from the relaxed flows; start-ups and shut-downs follow from u (u_{-1} = 0)."""
    steps = list(model.TIMESTEPS)
    for name in ("NonConvexFlowBlock", "InvestNonConvexFlowBlock"):
        blk = _block(model, name)
        status = _var(blk, "status")
        if status is None:
            continue
        invest = _var(blk, "invest")
        for f in flows:
            if (f.source, f.target, steps[0]) not in status:
                continue
            capacity = f.capacity
            if capacity is None:
                capacity = _value(invest[f.source, f.target, 0]) if invest is not None else 0.0
            threshold = 0.5 * f.min_load * capacity
            previous = 0.0
            startup, shutdown = _var(blk, "startup"), _var(blk, "shutdown")
            for t in steps:
                p = _value(model.flow[f.source, f.target, t])
                on = 1.0 if p > 1e-6 and p >= threshold - 1e-9 else 0.0
                rounded[id(status[f.source, f.target, t])] = on
                key = (f.source, f.target, t)
                if startup is not None and key in startup:
                    rounded[id(startup[key])] = max(0.0, on - previous)
                if shutdown is not None and key in shutdown:
                    rounded[id(shutdown[key])] = max(0.0, previous - on)
                previous = on


def _round_investments(model: Any, rounded: dict[int, float]) -> None:
    """Investment binaries y = 1 if the relaxed investment is positive."""
    for name in (
        "InvestNonConvexFlowBlock",
        "InvestmentFlowBlock",
        "GenericInvestmentStorageBlock",
    ):
        blk = _block(model, name)
        invest_status, invest = _var(blk, "invest_status"), _var(blk, "invest")
        if invest_status is None or invest is None:
            continue
        for key in invest_status:
            rounded[id(invest_status[key])] = 1.0 if _value(invest[key]) > 1e-6 else 0.0


def _round_start(model: Any, flows: list[OnOffFlow]) -> int:
    """Set rounded values on the binaries and clear all other variables. Returns #binaries set."""
    rounded: dict[int, float] = {}
    _round_on_off(model, flows, rounded)
    _round_investments(model, rounded)
    count = 0
    for var in model.component_data_objects(po.Var):
        if var.is_fixed():
            continue
        value = rounded.get(id(var))
        var.set_value(value, skip_validation=True)
        count += value is not None
    return count


def solve_highs(
    model: Any,
    options: dict[str, Any],
    *,
    flows: list[OnOffFlow],
    warm_start: bool,
    output_dir: Path | None,
) -> dict[str, Any]:
    """Solve with HiGHS; returns the same keys as ``solph.Results.solver``."""
    binaries = [v for v in model.component_data_objects(po.Var) if v.is_binary()]
    if not (warm_start and flows and binaries):
        return _info(_run(model, options, load=True, warmstart=False))

    time_limit = float(options.get("time_limit", 600.0))
    started = time.perf_counter()
    relax_options = {k: v for k, v in options.items() if k not in ("mip_rel_gap", "log_file")}
    relax_options["time_limit"] = RELAXATION_TIME_SHARE * time_limit
    if output_dir is not None:
        relax_options["log_file"] = str(output_dir / RELAXATION_LOG_FILE)
    for var in binaries:
        var.domain = po.UnitInterval
    try:
        relaxed = _run(model, relax_options, load=True, warmstart=False)
    finally:
        for var in binaries:
            var.domain = po.Binary
    relax_seconds = time.perf_counter() - started
    extra: dict[str, Any] = {
        "warm_start": True,
        "relaxation_bound": relaxed.best_objective_bound,
        "relaxation_seconds": relax_seconds,
    }
    if relaxed.termination_condition in (
        appsi.base.TerminationCondition.infeasible,
        appsi.base.TerminationCondition.unbounded,
        appsi.base.TerminationCondition.infeasibleOrUnbounded,
    ):
        return _info(relaxed, extra)  # the MILP cannot be better: same diagnosis, no second solve
    if relaxed.best_feasible_objective is None:
        log.warning(
            "LP relaxation gave no solution (%s); solving without MIP start",
            relaxed.termination_condition.name,
        )
        mip_options = dict(options)
        mip_options["time_limit"] = max(1.0, time_limit - relax_seconds)
        return _info(_run(model, mip_options, load=True, warmstart=False), extra)

    extra["start_binaries"] = _round_start(model, flows)
    mip_options = dict(options)
    mip_options["time_limit"] = max(1.0, time_limit - relax_seconds)
    log.info(
        "LP relaxation bound %.6g in %.1f s; MIP start with %d binaries",
        relaxed.best_objective_bound,
        relax_seconds,
        extra["start_binaries"],
    )
    return _info(_run(model, mip_options, load=True, warmstart=True), extra)
