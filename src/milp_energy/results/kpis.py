"""Cost breakdown and KPIs K-* (docs/MATH_FORMULATION.md §7).

All energy and cost figures refer to the optimised horizon (``raw.periods`` steps). Annual
equivalents divide by the annual weight w (W-PRORATE); with 8760 steps w = 1.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from milp_energy.domain import Carrier, Scenario
from milp_energy.results.checks import emissions, flow_capacities, investment_spend
from milp_energy.results.supply import SOURCE_TYPES, renewable_share, source_family
from milp_energy.solve import RawResults

SLACK_KINDS = ("slack_shortage", "slack_excess")
#: Flow kinds that deliver energy produced by a component (supply side of a bus).
SUPPLY_KINDS = ("grid_import", "commodity", "renewable", "converter_output", "storage_discharge")
#: Local electricity generation for K-SC / K-SS.
LOCAL_GENERATION_KINDS = ("renewable", "converter_output")
COST_TYPES = ("capex", "fom", "var", "co2", "startup", "slack")


def flow_meta(raw: RawResults) -> dict[str, dict[str, Any]]:
    """``flow_table`` as plain dicts (flow_id -> column -> value)."""
    records: dict[str, dict[str, Any]] = {
        str(k): {str(c): x for c, x in v.items()}
        for k, v in raw.flow_table.to_dict(orient="index").items()
    }
    return records


def flow_energy(raw: RawResults) -> dict[str, float]:
    """MWh per flow over the horizon."""
    return {str(k): float(v) for k, v in (raw.flows.sum() * raw.dt_h).items()}


def _energy(raw: RawResults, flow_ids: Any) -> float:
    cols = list(flow_ids)
    if not cols:
        return 0.0
    return float(raw.flows[cols].to_numpy().sum() * raw.dt_h)


def cost_table(raw: RawResults) -> pd.DataFrame:
    """Costs by component and type (EUR over the horizon): capex, fom, var, co2, startup, slack.

    capex + fom (new capacity) + var + co2 + startup + slack equals the solver objective;
    ``fom`` also includes O-FOM-EX (existing capacity), which is outside the objective.
    Export revenue appears as negative ``var`` of the export component.
    """
    rows: list[tuple[str, str, float]] = []
    dt = raw.dt_h
    meta = flow_meta(raw)
    for fid in raw.variable_costs.columns:
        energy = raw.flows[fid].to_numpy() * dt
        total = float((raw.variable_costs[fid].to_numpy() * energy).sum())
        component = str(meta[fid]["component_id"])
        if meta[fid]["kind"] in SLACK_KINDS:
            rows.append((component, "slack", total))
            continue
        co2 = 0.0
        if fid in raw.emission_factors.columns and raw.co2_price:
            co2 = float((raw.co2_price * raw.emission_factors[fid].to_numpy() * energy).sum())
        rows.append((component, "var", total - co2))
        rows.append((component, "co2", co2))
    if not raw.startups.empty:
        for fid in raw.startups.columns:
            cost = float(raw.startups[fid].sum()) * float(meta[fid]["startup_cost"])
            rows.append((str(meta[fid]["component_id"]), "startup", cost))
    for _, inv in raw.investments.iterrows():
        fixed = float(inv["offset"]) if inv["nonconvex"] and inv["installed"] else 0.0
        rows.append((str(inv["component_id"]), "capex", inv["capex_cost"] * inv["new"] + fixed))
        rows.append((str(inv["component_id"]), "fom", inv["fom_cost"] * inv["new"]))
    for component, value in raw.fixed_om_existing.items():
        rows.append((component, "fom", value))
    totals: dict[tuple[str, str], float] = {}
    for component, cost_type, value in rows:
        key = (component, cost_type)
        totals[key] = totals.get(key, 0.0) + float(value)
    kept = [(c, t, v) for (c, t), v in sorted(totals.items()) if abs(v) > 1e-9]
    return pd.DataFrame(kept, columns=["component_id", "cost_type", "value_EUR"])


def costs_by_component(costs: pd.DataFrame, *, include_slack: bool = False) -> dict[str, float]:
    out: dict[str, float] = {}
    for component, cost_type, value in costs.itertuples(index=False):
        if include_slack or cost_type != "slack":
            out[str(component)] = out.get(str(component), 0.0) + float(value)
    return out


def costs_by_type(costs: pd.DataFrame) -> dict[str, float]:
    out = dict.fromkeys(COST_TYPES, 0.0)
    for _, cost_type, value in costs.itertuples(index=False):
        out[str(cost_type)] = out.get(str(cost_type), 0.0) + float(value)
    return out


def _capacities(raw: RawResults) -> dict[str, float]:
    return {str(k): float(v) for k, v in flow_capacities(raw).items()}


def total_cost(costs: pd.DataFrame) -> float:
    """K-COST over the horizon: Z - O-SLACK + O-FOM-EX."""
    return float(costs.loc[costs["cost_type"] != "slack", "value_EUR"].sum())


def levelised_costs(raw: RawResults, costs: pd.DataFrame) -> dict[str, float]:
    """K-LCOE / K-LCOH per bus (EUR/MWh), energy method (MATH_FORMULATION §7).

    lambda_b * U_b = C_b + sum_k s_{k,b} * sum_i lambda_i * E_{i->k}, where U_b is the energy
    withdrawn from bus b by demands and converter inputs, C_b the own costs of the components
    allocated to b (by share of energy supplied; export revenue as a credit), s_{k,b} the share
    of converter k's output delivered to b and E_{i->k} its input energy from bus i. Then
    sum_b lambda_b * demand_b = K-COST. Buses without withdrawals get NaN.
    """
    meta = flow_meta(raw)
    buses = sorted({str(m["bus_id"]) for m in meta.values()})
    index = {b: i for i, b in enumerate(buses)}
    energy = flow_energy(raw)
    withdrawn = np.zeros(len(buses))
    for fid, m in meta.items():
        if m["kind"] in ("demand", "converter_input"):
            withdrawn[index[str(m["bus_id"])]] += energy[fid]

    def supply_shares(component: str) -> dict[str, float]:
        own = [fid for fid, m in meta.items() if m["component_id"] == component]
        delivered = {fid: energy[fid] for fid in own if meta[fid]["kind"] in SUPPLY_KINDS}
        total = sum(delivered.values())
        if total <= 1e-12:
            # Idle component (e.g. fixed O&M of an unused boiler): split over its output buses,
            # or its own bus if it has no supply flow (exports).
            outputs = [f for f in own if meta[f]["kind"] in SUPPLY_KINDS] or own[:1]
            return {str(meta[f]["bus_id"]): 1.0 / len(outputs) for f in outputs}
        shares: dict[str, float] = {}
        for fid, value in delivered.items():
            bus = str(meta[fid]["bus_id"])
            shares[bus] = shares.get(bus, 0.0) + value / total
        return shares

    direct = np.zeros(len(buses))
    for component, value in costs_by_component(costs).items():
        for bus, share in supply_shares(component).items():
            direct[index[bus]] += share * value

    coupling = np.zeros((len(buses), len(buses)))
    for component, inflow, _ in raw.conversions:
        bus_in = index[str(meta[inflow]["bus_id"])]
        for bus, share in supply_shares(component).items():
            coupling[index[bus], bus_in] += share * energy[inflow]

    active = [i for i in range(len(buses)) if withdrawn[i] > 1e-9]
    result = dict.fromkeys(buses, math.nan)
    if active:
        sub = np.ix_(active, active)
        matrix = np.diag(withdrawn[active]) - coupling[sub]
        solution = np.linalg.lstsq(matrix, direct[active], rcond=None)[0]
        for pos, i in enumerate(active):
            result[buses[i]] = float(solution[pos])
    return result


def _carrier_buses(scenario: Scenario, carrier: Carrier) -> list[str]:
    return [b.id for b in scenario.buses if b.carrier == carrier]


def _flows_of(raw: RawResults, buses: list[str], kinds: tuple[str, ...]) -> list[str]:
    t = raw.flow_table
    return list(t.index[t["bus_id"].isin(buses) & t["kind"].isin(kinds)])


def electricity_shares(raw: RawResults, scenario: Scenario) -> tuple[float, float]:
    """(K-SC self-consumption, K-SS self-sufficiency) of the electricity buses.

    K-SC = sum_t max(0, generation_t - export_t) / sum_t generation_t, where generation is the
    local supply (renewables and converter outputs such as CHP) into electricity buses.
    K-SS = 1 - grid import / (electricity demand + converter inputs). NaN if undefined.
    """
    el = _carrier_buses(scenario, Carrier.ELECTRICITY)
    dt = raw.dt_h
    gen = raw.flows[_flows_of(raw, el, LOCAL_GENERATION_KINDS)].sum(axis=1).to_numpy()
    export = raw.flows[_flows_of(raw, el, ("grid_export",))].sum(axis=1).to_numpy()
    generated = float(gen.sum() * dt)
    sc = float(np.clip(gen - export, 0.0, None).sum() * dt) / generated if generated else math.nan
    consumption = _energy(raw, _flows_of(raw, el, ("demand", "converter_input")))
    imported = _energy(raw, _flows_of(raw, el, ("grid_import",)))
    ss = 1.0 - imported / consumption if consumption else math.nan
    return sc, ss


def supply_by_family(raw: RawResults, scenario: Scenario) -> dict[str, float]:
    """Primary energy supplied per source family (MWh over the horizon), the terms of K-REN."""
    energy = flow_energy(raw)
    meta = flow_meta(raw)
    out: dict[str, float] = {}
    for component in scenario.components:
        if component.type not in SOURCE_TYPES:
            continue
        family = source_family(
            component.type,
            component.id,
            component.description,
            getattr(component, "technology", ""),
        )
        assert family is not None
        # slack flows have their own component ids, so these are only real supply
        value = sum(energy[f] for f, m in meta.items() if m["component_id"] == component.id)
        out[family] = out.get(family, 0.0) + value
    return out


def curtailment(raw: RawResults) -> dict[str, float]:
    """K-CURT per curtailable renewable flow: sum_t (capacity * pi_t - P_t) * dt (MWh)."""
    caps = _capacities(raw)
    out: dict[str, float] = {}
    t = raw.flow_table
    for fid in t.index[(t["kind"] == "renewable") & ~t["profile_fixed"].astype(bool)]:
        available = raw.profiles[fid].to_numpy() * caps[str(fid)]
        lost = np.clip(available - raw.flows[fid].to_numpy(), 0.0, None)
        out[str(fid)] = float(lost.sum() * raw.dt_h)
    return out


def full_load_hours(raw: RawResults) -> dict[str, float]:
    """K-FLH per production flow with capacity > 0, as annual equivalent (h/a)."""
    caps = _capacities(raw)
    t = raw.flow_table
    out: dict[str, float] = {}
    kinds = ("renewable", "converter_output", "storage_discharge")
    for fid in t.index[t["kind"].isin(kinds)]:
        cap = caps[str(fid)]
        if math.isfinite(cap) and cap > 1e-9:
            out[str(fid)] = _energy(raw, [fid]) / cap / raw.annual_weight
    return out


def slack_by_bus(raw: RawResults) -> dict[str, float]:
    """K-SLACK: slack energy per bus (MWh, shortage + excess)."""
    meta = flow_meta(raw)
    out: dict[str, float] = {}
    for fid, value in raw.slack_energy().items():
        bus = str(meta[str(fid)]["bus_id"])
        out[bus] = out.get(bus, 0.0) + float(value)
    return out


def emissions_by_component(raw: RawResults) -> dict[str, float]:
    meta = flow_meta(raw)
    out: dict[str, float] = {}
    for fid in raw.emission_factors.columns:
        value = float((raw.emission_factors[fid] * raw.flows[fid]).sum() * raw.dt_h)
        component = str(meta[str(fid)]["component_id"])
        out[component] = out.get(component, 0.0) + value
    return out


def _first(values: dict[str, float], buses: list[str]) -> float:
    for bus in buses:
        if math.isfinite(values.get(bus, math.nan)):
            return values[bus]
    return math.nan


def compute_kpis(
    raw: RawResults, scenario: Scenario, costs: pd.DataFrame | None = None
) -> dict[str, Any]:
    """All K-* KPIs as a JSON-ready dict (NaN replaced by ``None``)."""
    if not raw.has_solution:
        raise ValueError("no solution to compute KPIs")
    costs = cost_table(raw) if costs is None else costs
    w = raw.annual_weight
    k_cost = total_cost(costs)
    lco = levelised_costs(raw, costs)
    sc, ss = electricity_shares(raw, scenario)
    curt = curtailment(raw)
    slack = slack_by_bus(raw)
    t = raw.flow_table
    demand = {
        str(bus): _energy(raw, t.index[(t["kind"] == "demand") & (t["bus_id"] == bus)])
        for bus in sorted(set(t["bus_id"]))
    }
    kpis: dict[str, Any] = {
        "horizon_hours": raw.periods * raw.dt_h,
        "annual_weight": w,
        "K-COST": {
            "total_EUR": k_cost,
            "annualised_EUR_per_a": k_cost / w,
            "by_type_EUR": costs_by_type(costs),
        },
        "K-CO2": {
            "total_t": emissions(raw),
            "annualised_t_per_a": emissions(raw) / w,
            "by_component_t": emissions_by_component(raw),
        },
        "K-LCOE": _first(lco, _carrier_buses(scenario, Carrier.ELECTRICITY)),
        "K-LCOH": _first(lco, _carrier_buses(scenario, Carrier.HEAT_LT)),
        "levelised_cost_by_bus_EUR_per_MWh": lco,
        "K-SC": sc,
        "K-SS": ss,
        "K-REN": renewable_share(supply_by_family(raw, scenario)),
        "K-CURT": {"total_MWh": sum(curt.values()), "by_flow_MWh": curt},
        "K-FLH": full_load_hours(raw),
        "K-SLACK": {"total_MWh": sum(slack.values()), "by_bus_MWh": slack},
        "demand_by_bus_MWh": demand,
        #: K-INV: overnight investment in new capacity (EUR, not annualised; C-BUDGET terms).
        "K-INV": investment_spend(raw),
        "objective_EUR": raw.objective,
    }
    ready: dict[str, Any] = _json_ready(kpis)
    return ready


def _json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_ready(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_ready(v) for v in value]
    if isinstance(value, float | np.floating):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, np.integer):
        return int(value)
    return value
