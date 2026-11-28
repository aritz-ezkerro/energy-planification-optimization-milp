"""Run the solver on a compiled model and extract RawResults (docs/ARCHITECTURE.md §1, step 5)."""

from __future__ import annotations

import logging
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyomo.environ as po

from milp_energy.compiler import CompiledModel, compile_scenario
from milp_energy.domain import Catalog, Scenario, SolverConfig, TimeSeriesTable
from milp_energy.errors import (
    InfeasibleModelError,
    NoSolutionError,
    SolverNotAvailableError,
    UnboundedModelError,
)
from milp_energy.solve.raw import RawResults, SolveStatus
from milp_energy.solve.warm_start import OnOffFlow, solve_highs

log = logging.getLogger(__name__)

LP_FILE = "model.lp"
LOG_FILE = "solver.log"

_INFEASIBLE = {"infeasible", "infeasibleorunbounded", "infeasible_or_unbounded"}
#: Pyomo appsi TerminationCondition names (lower case) that may still carry an incumbent.
_STOPPED = {"maxtimelimit", "maxiterations", "interrupted", "objectivelimit", "unknown"}


def solve_scenario(
    scenario: Scenario,
    catalog: Catalog,
    timeseries: TimeSeriesTable | None,
    *,
    output_dir: Path | None = None,
) -> RawResults:
    """Compile and solve; retry with slack if infeasible (VALIDATION_PLAN §5, ADR 0006).

    Raises InfeasibleModelError, UnboundedModelError or NoSolutionError if no usable solution
    exists after the optional retry.
    The scenario must have passed ``milp_energy.validation``.
    """
    started = time.perf_counter()
    compiled = compile_scenario(scenario, catalog, timeseries)
    compile_seconds = time.perf_counter() - started
    raw = solve_compiled(compiled, scenario.solver, output_dir=output_dir)
    slack = scenario.solver.slack
    if raw.status is SolveStatus.INFEASIBLE and not compiled.slack_enabled and slack.auto_retry:
        log.warning("model infeasible without slack; re-solving with slack to diagnose it")
        started = time.perf_counter()
        compiled = compile_scenario(scenario, catalog, timeseries, slack=True)
        compile_seconds += time.perf_counter() - started
        raw = solve_compiled(compiled, scenario.solver, output_dir=output_dir)
        raw.retried_with_slack = True
    raw.compile_seconds = compile_seconds
    _raise_without_solution(scenario.name, raw, slack_enabled=compiled.slack_enabled)
    return raw


def _raise_without_solution(name: str, raw: RawResults, *, slack_enabled: bool) -> None:
    """Translate statuses without a usable solution into actionable exceptions."""
    if raw.status is SolveStatus.INFEASIBLE:
        if slack_enabled:
            hint = (
                "it stays infeasible even with slack on every bus, so the cause is not the "
                "energy balance (check co2_cap, minimum sizes, minimum loads or start-up limits)"
            )
        else:
            hint = (
                "enable solver.slack (or solver.slack.auto_retry) to see which buses and hours "
                "lack or have too much energy"
            )
        if "unbounded" in raw.termination_condition.lower():
            hint += (
                "; the solver could not distinguish infeasible from unbounded, so also check "
                "for exports paid above the import cost without max_power"
            )
        raise InfeasibleModelError(f"scenario '{name}' is infeasible: {hint}")
    if raw.status is SolveStatus.UNBOUNDED:
        raise UnboundedModelError(
            f"scenario '{name}' is unbounded: some flow earns money without limit; set "
            "max_power on grid_import/grid_export or make export prices lower than import costs"
        )
    if raw.status is SolveStatus.NO_SOLUTION:
        raise NoSolutionError(
            f"scenario '{name}': the solver stopped without a feasible solution "
            f"(termination '{raw.termination_condition}'); increase solver.time_limit or "
            "solver.mip_gap"
        )


def solve_compiled(
    compiled: CompiledModel,
    config: SolverConfig,
    *,
    output_dir: Path | None = None,
) -> RawResults:
    model = compiled.model
    options, solver_name = _solver_options(config, output_dir)
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        if config.write_lp:
            model.write(str(output_dir / LP_FILE), io_options={"symbolic_solver_labels": True})

    started = time.perf_counter()
    pyomo_log = _CollectingHandler()
    pyomo_logger = logging.getLogger("pyomo")
    pyomo_logger.addHandler(pyomo_log)
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                if solver_name == "highs":
                    info = solve_highs(
                        model,
                        options,
                        flows=_on_off_flows(compiled),
                        warm_start=config.warm_start,
                        output_dir=output_dir,
                    )
                else:
                    info = dict(
                        model.solve(
                            solver=solver_name, allow_nonoptimal=True, cmdline_options=options
                        ).solver
                    )
            except (ValueError, RuntimeError) as exc:
                raise SolverNotAvailableError(f"solver '{config.name}' failed: {exc}") from exc
    finally:
        pyomo_logger.removeHandler(pyomo_log)
    elapsed = time.perf_counter() - started
    messages = [str(w.message) for w in caught]
    for msg in messages:
        log.warning("solver: %s", msg)
    messages += pyomo_log.messages

    tc = str(info.get("termination_condition", "unknown"))
    best = _float_or_none(info.get("best_feasible_objective"))
    status = _status(tc, best, bool(info.get("optimal", False)))
    raw = RawResults(
        status=status,
        termination_condition=tc,
        solver=config.name,
        objective=_float_or_none(info.get("objective")) if status in _WITH_SOLUTION else None,
        best_bound=_float_or_none(info.get("best_objective_bound")),
        gap=_float_or_none(info.get("gap")),
        solve_seconds=elapsed,
        periods=compiled.periods,
        dt_h=compiled.dt_h,
        annual_weight=compiled.annual_weight,
        slack_enabled=compiled.slack_enabled,
        co2_cap=compiled.co2_cap,
        max_investment=compiled.max_investment,
        min_self_sufficiency=compiled.min_self_sufficiency,
        electricity_buses=list(compiled.electricity_buses),
        co2_price=compiled.co2_price,
        messages=messages,
        fixed_om_existing=dict(compiled.fixed_om_existing),
        solver_details={
            k: info[k]
            for k in ("warm_start", "relaxation_bound", "relaxation_seconds", "start_binaries")
            if k in info
        },
    )
    _model_size(model, raw)
    raw.flow_table = _flow_table(compiled)
    raw.variable_costs = _per_flow(compiled, "variable_cost")
    raw.emission_factors = _per_flow(compiled, "emission_factor")
    raw.profiles = _per_flow(compiled, "profile", keep_zero=True)
    raw.conversions = [
        (c.component_id, c.input_flow, {f: [float(x) for x in eta] for f, eta in c.outputs.items()})
        for c in compiled.conversions
    ]
    if raw.has_solution:
        _extract(compiled, raw)
    log.info(
        "solve finished: status=%s objective=%s gap=%s in %.2f s",
        raw.status,
        raw.objective,
        raw.gap,
        elapsed,
    )
    return raw


_WITH_SOLUTION = (SolveStatus.OPTIMAL, SolveStatus.FEASIBLE)


class _CollectingHandler(logging.Handler):
    """Collect Pyomo warnings (sent through logging, not ``warnings``) into RawResults."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(f"pyomo: {record.getMessage()}")


def _on_off_flows(compiled: CompiledModel) -> list[OnOffFlow]:
    return [
        OnOffFlow(*compiled.flow_nodes[fid], spec.min_load, spec.nominal_capacity)
        for fid, spec in compiled.flows.items()
        if spec.nonconvex
    ]


def _model_size(model: Any, raw: RawResults) -> None:
    variables = list(model.component_data_objects(po.Var, active=True))
    raw.n_variables = len(variables)
    raw.n_binary_variables = sum(1 for v in variables if v.is_binary())
    raw.n_constraints = sum(1 for _ in model.component_data_objects(po.Constraint, active=True))


def _status(termination: str, best_feasible: float | None, optimal: bool) -> SolveStatus:
    tc = termination.lower()
    if optimal or tc == "optimal":
        return SolveStatus.OPTIMAL
    if tc in _INFEASIBLE:
        return SolveStatus.INFEASIBLE
    if tc == "unbounded":
        return SolveStatus.UNBOUNDED
    if tc in _STOPPED and best_feasible is not None:
        return SolveStatus.FEASIBLE
    return SolveStatus.NO_SOLUTION


def _solver_options(config: SolverConfig, output_dir: Path | None) -> tuple[dict[str, Any], str]:
    if config.name == "highs":
        options: dict[str, Any] = {
            "mip_rel_gap": config.mip_gap,
            "time_limit": config.time_limit,
        }
        if config.threads:
            options["threads"] = config.threads
        if output_dir is not None:
            options["log_file"] = str(output_dir / LOG_FILE)
        return options, "highs"
    if config.name == "gurobi":
        if not po.SolverFactory("gurobi").available(exception_flag=False):
            raise SolverNotAvailableError(
                "solver 'gurobi' is not installed or not licensed; use solver.name: highs"
            )
        options = {"MIPGap": config.mip_gap, "TimeLimit": config.time_limit}
        if config.threads:
            options["Threads"] = config.threads
        if output_dir is not None:
            options["LogFile"] = str(output_dir / LOG_FILE)
        return options, "gurobi"
    raise SolverNotAvailableError(f"unknown solver '{config.name}'")  # pragma: no cover


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _flow_table(compiled: CompiledModel) -> pd.DataFrame:
    rows = [
        {
            "flow_id": s.flow_id,
            "component_id": s.component_id,
            "bus_id": s.bus_id,
            "sign": s.sign,
            "kind": str(s.kind),
            "nominal_capacity": s.nominal_capacity,
            "investment_id": s.investment_id,
            "nonconvex": s.nonconvex,
            "startup_cost": s.startup_cost,
            "profile_fixed": s.profile_fixed,
            "profile_absolute": s.profile_absolute,
        }
        for s in compiled.flows.values()
    ]
    columns = [
        "flow_id",
        "component_id",
        "bus_id",
        "sign",
        "kind",
        "nominal_capacity",
        "investment_id",
        "nonconvex",
        "startup_cost",
        "profile_fixed",
        "profile_absolute",
    ]
    return pd.DataFrame(rows, columns=columns).set_index("flow_id")


def _per_flow(compiled: CompiledModel, attribute: str, *, keep_zero: bool = False) -> pd.DataFrame:
    columns: dict[str, Any] = {}
    for fid, spec in compiled.flows.items():
        values = getattr(spec, attribute)
        if values is not None and (keep_zero or np.any(values)):
            columns[fid] = values
    return pd.DataFrame(columns, index=pd.RangeIndex(compiled.periods))


def _value(var: Any) -> float:
    value = var.value
    return 0.0 if value is None else float(value)


def _extract(compiled: CompiledModel, raw: RawResults) -> None:
    m = compiled.model
    steps = list(m.TIMESTEPS)
    raw.flows = pd.DataFrame(
        {
            fid: [_value(m.flow[s, t, k]) for k in steps]
            for fid, (s, t) in compiled.flow_nodes.items()
        },
        index=pd.RangeIndex(compiled.periods),
    )
    _extract_binaries(compiled, raw)
    _extract_investments(compiled, raw)
    _extract_storages(compiled, raw)


def _block(m: Any, name: str) -> Any:
    return getattr(m, name, None)


def _extract_binaries(compiled: CompiledModel, raw: RawResults) -> None:
    m = compiled.model
    steps = list(m.TIMESTEPS)
    status: dict[str, list[float]] = {}
    startups: dict[str, list[float]] = {}
    for fid, spec in compiled.flows.items():
        if not spec.nonconvex:
            continue
        s, t = compiled.flow_nodes[fid]
        for name in ("NonConvexFlowBlock", "InvestNonConvexFlowBlock"):
            blk = _block(m, name)
            status_var = _block(blk, "status") if blk is not None else None
            if status_var is None or (s, t, steps[0]) not in status_var:
                continue
            status[fid] = [round(_value(status_var[s, t, k])) for k in steps]
            startup_var = _block(blk, "startup")
            if startup_var is not None and (s, t, steps[0]) in startup_var:
                startups[fid] = [round(_value(startup_var[s, t, k])) for k in steps]
    index = pd.RangeIndex(compiled.periods)
    raw.status_on = pd.DataFrame(status, index=index)
    raw.startups = pd.DataFrame(startups, index=index)


def _flow_invest_value(compiled: CompiledModel, inv_id: str) -> tuple[float, float, bool | None]:
    """(new capacity, total capacity, installed) of a flow investment."""
    m = compiled.model
    spec = compiled.investments[inv_id]
    fid = next(f for f, s in compiled.flows.items() if s.investment_id == inv_id)
    s, t = compiled.flow_nodes[fid]
    inc = _block(m, "InvestNonConvexFlowBlock")
    inc_invest = _block(inc, "invest") if inc is not None else None
    if inc_invest is not None and (s, t, 0) in inc_invest:
        total = _value(inc_invest[s, t, 0])  # this block's invest is the total capacity
        return total - spec.existing, total, _binary(_block(inc, "invest_status"), (s, t, 0))
    blk = m.InvestmentFlowBlock
    new = _value(blk.invest[s, t, 0])
    return new, new + spec.existing, _binary(_block(blk, "invest_status"), (s, t, 0))


def _binary(var: Any, key: Any) -> bool | None:
    if var is None or key not in var:
        return None
    return bool(round(_value(var[key])))


def _extract_investments(compiled: CompiledModel, raw: RawResults) -> None:
    m = compiled.model
    rows = []
    for inv_id, spec in compiled.investments.items():
        if spec.target == "storage":
            blk = m.GenericInvestmentStorageBlock
            node = compiled.storage_nodes[spec.component_id]
            new = _value(blk.invest[node, 0])
            installed: bool | None = _binary(_block(blk, "invest_status"), (node, 0))
            total = new + spec.existing
        else:
            new, total, installed = _flow_invest_value(compiled, inv_id)
        if installed is None:
            installed = new > 1e-9
        rows.append(
            {
                "investment_id": inv_id,
                "component_id": spec.component_id,
                "target": spec.target,
                "existing": spec.existing,
                "new": new,
                "total": total,
                "maximum": spec.maximum,
                "minimum": spec.minimum,
                "ep_costs": spec.ep_costs,
                "capex_cost": spec.capex_cost,
                "fom_cost": spec.fom_cost,
                "offset": spec.offset,
                "nonconvex": spec.nonconvex,
                "installed": installed,
                "overnight": spec.overnight,
                "overnight_fixed": spec.overnight_fixed,
            }
        )
    columns = [
        "investment_id",
        "component_id",
        "target",
        "existing",
        "new",
        "total",
        "maximum",
        "minimum",
        "ep_costs",
        "capex_cost",
        "fom_cost",
        "offset",
        "nonconvex",
        "installed",
        "overnight",
        "overnight_fixed",
    ]
    raw.investments = pd.DataFrame(rows, columns=columns).set_index("investment_id")


def _extract_storages(compiled: CompiledModel, raw: RawResults) -> None:
    m = compiled.model
    points = list(m.TIMEPOINTS)
    content: dict[str, list[float]] = {}
    rows = []
    for sid, spec in compiled.storages.items():
        node = compiled.storage_nodes[sid]
        if spec.investment_id is not None:
            blk = m.GenericInvestmentStorageBlock
            capacity = float(raw.investments["total"][spec.investment_id])
        else:
            blk = m.GenericStorageBlock
            capacity = spec.existing_energy
        content[sid] = [_value(blk.storage_content[node, k]) for k in points]
        rows.append(
            {
                "storage_id": sid,
                "bus_id": spec.bus_id,
                "charge_flow": spec.charge_flow,
                "discharge_flow": spec.discharge_flow,
                "efficiency_charge": spec.efficiency_charge,
                "efficiency_discharge": spec.efficiency_discharge,
                "loss_rate": spec.loss_rate,
                "min_soc": spec.min_soc,
                "capacity": capacity,
            }
        )
    raw.storage_content = pd.DataFrame(content, index=pd.RangeIndex(len(points)))
    raw.storages = pd.DataFrame(rows).set_index("storage_id") if rows else pd.DataFrame()
