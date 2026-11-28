"""Compile a validated scenario into an oemof.solph model (docs/MATH_FORMULATION.md).

Every constraint/objective term is tagged with its ID. Units are already internal (MW, MWh, EUR,
t); nothing here converts units (CLAUDE.md rule 4).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyomo.environ as po
from oemof import solph

from milp_energy.catalog import project_annuity_factor, resolve_technology
from milp_energy.compiler.preprocess import (
    FloatArray,
    annual_weight,
    as_array,
    carnot_cop,
)
from milp_energy.compiler.specs import (
    CompiledModel,
    ConversionSpec,
    FlowKind,
    FlowSpec,
    InvestmentSpec,
    StorageSpec,
)
from milp_energy.domain import (
    Boiler,
    Capacity,
    Carrier,
    Catalog,
    Chiller,
    Chp,
    Commodity,
    Demand,
    ElectricHeater,
    GridExport,
    GridImport,
    HeatPump,
    Operation,
    Renewable,
    Scenario,
    Storage,
    Technology,
    TimeSeriesTable,
)

log = logging.getLogger(__name__)

AMBIENT_TEMPERATURE_COLUMN = "t_ambient"
#: Slack labels start with "_", which user identifiers cannot (no collisions).
SLACK_SHORTAGE_PREFIX = "_slack_shortage__"
SLACK_EXCESS_PREFIX = "_slack_excess__"


def flow_id(source: str, target: str) -> str:
    return f"{source}->{target}"


@dataclass
class _Ctx:
    scenario: Scenario
    catalog: Catalog
    table: TimeSeriesTable | None
    es: Any
    buses: dict[str, Any]
    out: CompiledModel

    @property
    def n(self) -> int:
        return self.scenario.time.periods

    def arr(self, value: Any) -> FloatArray:
        return as_array(value, self.table, self.n)

    def co2_price(self) -> float:
        return self.scenario.economics.co2_price

    def annuity(self, tech: Technology) -> float:
        """P-ANN, or P-ANN-PRJ when the scenario has a project lifetime."""
        eco = self.scenario.economics
        return project_annuity_factor(eco.discount_rate, tech.lifetime, eco.project_lifetime)

    def register(self, spec: FlowSpec, source: Any, target: Any) -> None:
        self.out.flows[spec.flow_id] = spec
        self.out.flow_nodes[spec.flow_id] = (source, target)


def compile_scenario(
    scenario: Scenario,
    catalog: Catalog,
    timeseries: TimeSeriesTable | None,
    *,
    slack: bool | None = None,
) -> CompiledModel:
    """Build the solph EnergySystem and Model.

    ``slack`` overrides ``scenario.solver.slack.enabled`` (used for the automatic retry).
    The scenario must have passed ``milp_energy.validation`` first.
    """
    n = scenario.time.periods
    dt_h = scenario.time.timestep
    timeindex = solph.create_time_index(year=scenario.time.year, interval=dt_h, number=n)
    es = solph.EnergySystem(timeindex=timeindex, infer_last_interval=False)
    out = CompiledModel(
        model=None,
        energy_system=es,
        periods=n,
        dt_h=dt_h,
        annual_weight=annual_weight(n, dt_h),
        co2_price=scenario.economics.co2_price,
    )
    buses = {b.id: solph.buses.Bus(label=b.id) for b in scenario.buses}  # C-BAL
    es.add(*buses.values())
    ctx = _Ctx(scenario, catalog, timeseries, es, buses, out)

    for comp in scenario.components:
        _BUILDERS[type(comp)](ctx, comp)

    out.slack_enabled = scenario.solver.slack.enabled if slack is None else slack
    if out.slack_enabled:
        _add_slack(ctx)

    out.model = solph.Model(es)
    cap = scenario.constraints.effective_co2_cap()  # C-CO2 (with C-CO2-RED)
    if cap is not None:
        out.co2_cap = cap * out.annual_weight
        _add_co2_cap(out)
    if scenario.constraints.max_investment is not None:
        out.max_investment = scenario.constraints.max_investment
        _add_budget(out)
    if scenario.constraints.min_self_sufficiency is not None:
        out.min_self_sufficiency = scenario.constraints.min_self_sufficiency
        _add_self_sufficiency(out, scenario)
    log.info(
        "compiled scenario '%s': %d flows, %d investments, %d storages, slack=%s",
        scenario.name,
        len(out.flows),
        len(out.investments),
        len(out.storages),
        out.slack_enabled,
    )
    return out


# --- capacity helpers ----------------------------------------------------------------------


def _investment(
    ctx: _Ctx,
    component_id: str,
    capacity: Capacity,
    tech: Technology,
    capex: float,
) -> tuple[Any, InvestmentSpec]:
    """solph Investment for a flow capacity (O-CAPEX, C-INV, C-INV-NC). Id = component id."""
    inv_id = component_id
    a = ctx.annuity(tech)
    w = ctx.out.annual_weight
    ep = capex * (a + tech.fom) * w
    _add_fixed_om_existing(ctx, component_id, tech.fom * capex * capacity.existing)
    fixed = capacity.fixed_cost if capacity.fixed_cost is not None else (tech.fixed_cost or 0.0)
    offset = a * fixed * w
    minimum = capacity.min if capacity.min is not None else (tech.min_size or 0.0)
    nonconvex = minimum > 0 or offset > 0
    maximum = float(capacity.max or 0.0)
    spec = InvestmentSpec(
        investment_id=inv_id,
        component_id=component_id,
        target="flow",
        existing=capacity.existing,
        maximum=maximum,
        minimum=minimum,
        ep_costs=ep,
        offset=offset,
        nonconvex=nonconvex,
        capex_cost=a * capex * w,
        fom_cost=tech.fom * capex * w,
        overnight=capex,
        overnight_fixed=fixed if nonconvex else 0.0,
    )
    inv = solph.Investment(
        ep_costs=ep,
        maximum=maximum,
        minimum=minimum,
        existing=capacity.existing,
        nonconvex=nonconvex,
        offset=offset,
    )
    ctx.out.investments[inv_id] = spec
    return inv, spec


def _nominal(
    ctx: _Ctx, component_id: str, capacity: Capacity, tech: Technology, capex: float | None
) -> tuple[Any, str | None, float | None]:
    """Return (nominal_capacity argument, investment id, fixed capacity)."""
    if capacity.invest:
        inv, spec = _investment(ctx, component_id, capacity, tech, capex or 0.0)
        return inv, spec.investment_id, None
    _add_fixed_om_existing(ctx, component_id, tech.fom * (capex or 0.0) * capacity.existing)
    return capacity.existing, None, capacity.existing


def _add_fixed_om_existing(ctx: _Ctx, component_id: str, annual_eur: float) -> None:
    """O-FOM-EX (constant, prorated with W-PRORATE): reported, not part of the model."""
    if annual_eur > 0:
        fom = ctx.out.fixed_om_existing
        fom[component_id] = fom.get(component_id, 0.0) + annual_eur * ctx.out.annual_weight


def _nonconvex(ctx: _Ctx, operation: Operation) -> Any:
    if not operation.nonconvex:
        return None
    max_startups = operation.max_startups
    if max_startups is not None:
        # W-PRORATE: max_startups is per year; rounded up so a shorter horizon keeps >= 1 start
        max_startups = math.ceil(max_startups * ctx.out.annual_weight - 1e-9)
    return solph.NonConvex(  # C-OP-NC-1..3; solph assumes u_{-1} = 0 (off before t = 0)
        startup_costs=operation.startup_cost,  # O-START
        maximum_startups=max_startups,
    )


# --- builders ------------------------------------------------------------------------------


def _grid_import(ctx: _Ctx, c: GridImport | Commodity) -> None:
    price = ctx.arr(c.price)
    ef = ctx.arr(c.emission_factor)
    cost = price + ctx.co2_price() * ef  # O-VAR + O-CO2
    node = solph.components.Source(
        label=c.id,
        outputs={
            ctx.buses[c.bus]: solph.flows.Flow(
                nominal_capacity=c.max_power,  # C-GRID
                variable_costs=cost,
            )
        },
    )
    ctx.es.add(node)
    kind = FlowKind.GRID_IMPORT if isinstance(c, GridImport) else FlowKind.COMMODITY
    spec = FlowSpec(
        flow_id=flow_id(c.id, c.bus),
        component_id=c.id,
        bus_id=c.bus,
        sign=+1,
        kind=kind,
        variable_cost=cost,
        emission_factor=ef if np.any(ef) else None,
        nominal_capacity=c.max_power,
    )
    ctx.register(spec, node, ctx.buses[c.bus])


def _grid_export(ctx: _Ctx, c: GridExport) -> None:
    cost = -ctx.arr(c.price)  # O-VAR: revenue enters the objective with negative sign
    node = solph.components.Sink(
        label=c.id,
        inputs={
            ctx.buses[c.bus]: solph.flows.Flow(nominal_capacity=c.max_power, variable_costs=cost)
        },
    )
    ctx.es.add(node)
    spec = FlowSpec(
        flow_id=flow_id(c.bus, c.id),
        component_id=c.id,
        bus_id=c.bus,
        sign=-1,
        kind=FlowKind.GRID_EXPORT,
        variable_cost=cost,
        nominal_capacity=c.max_power,
    )
    ctx.register(spec, ctx.buses[c.bus], node)


def _renewable(ctx: _Ctx, c: Renewable) -> None:
    tech = resolve_technology(ctx.catalog, c)
    profile = ctx.arr(c.profile)
    nominal, inv_id, fixed = _nominal(ctx, c.id, c.capacity, tech, tech.capex)
    vom = np.full(ctx.n, tech.vom)
    if c.curtailable:
        flow = solph.flows.Flow(
            nominal_capacity=nominal, maximum=profile, variable_costs=vom
        )  # C-CAP
    else:
        flow = solph.flows.Flow(nominal_capacity=nominal, fix=profile, variable_costs=vom)  # C-FIX
    node = solph.components.Source(label=c.id, outputs={ctx.buses[c.bus]: flow})
    ctx.es.add(node)
    spec = FlowSpec(
        flow_id=flow_id(c.id, c.bus),
        component_id=c.id,
        bus_id=c.bus,
        sign=+1,
        kind=FlowKind.RENEWABLE,
        variable_cost=vom,
        nominal_capacity=fixed,
        investment_id=inv_id,
        profile=profile,
        profile_fixed=not c.curtailable,
    )
    ctx.register(spec, node, ctx.buses[c.bus])


def _converter_efficiency(
    ctx: _Ctx, c: HeatPump | Boiler | ElectricHeater | Chiller, tech: Technology
) -> FloatArray:
    if isinstance(c, HeatPump):
        if c.cop is not None:
            return ctx.arr(c.cop)
        assert ctx.table is not None  # guaranteed by validation (t_ambient required)
        ambient = ctx.table.data[AMBIENT_TEMPERATURE_COLUMN].to_numpy(dtype=np.float64)
        assert tech.sink_temperature is not None
        assert tech.carnot_efficiency is not None
        assert tech.cop_max is not None
        return carnot_cop(  # P-COP
            ambient,
            sink_temperature=tech.sink_temperature,
            carnot_efficiency=tech.carnot_efficiency,
            cop_max=tech.cop_max,
        )
    if isinstance(c, Chiller):
        if c.eer is not None:
            return ctx.arr(c.eer)
        assert tech.eer is not None
        return np.full(ctx.n, tech.eer)
    assert tech.efficiency is not None
    return np.full(ctx.n, tech.efficiency)


def _converter(ctx: _Ctx, c: HeatPump | Boiler | ElectricHeater | Chiller) -> None:
    tech = resolve_technology(ctx.catalog, c)
    eta = _converter_efficiency(ctx, c, tech)
    nominal, inv_id, fixed = _nominal(ctx, c.id, c.capacity, tech, tech.capex)
    vom = np.full(ctx.n, tech.vom)
    out_flow = solph.flows.Flow(
        nominal_capacity=nominal,  # C-CAP on the main output
        variable_costs=vom,
        minimum=c.operation.min_load if c.operation.nonconvex else None,  # C-OP-NC-2
        nonconvex=_nonconvex(ctx, c.operation),
    )
    bus_in, bus_out = ctx.buses[c.input], ctx.buses[c.output]
    node = solph.components.Converter(
        label=c.id,
        inputs={bus_in: solph.flows.Flow()},
        outputs={bus_out: out_flow},
        conversion_factors={bus_out: eta},  # C-CONV: out = eta * in
    )
    ctx.es.add(node)
    ctx.out.conversions.append(
        ConversionSpec(c.id, flow_id(c.input, c.id), {flow_id(c.id, c.output): eta})
    )
    zero = np.zeros(ctx.n)
    ctx.register(
        FlowSpec(
            flow_id=flow_id(c.input, c.id),
            component_id=c.id,
            bus_id=c.input,
            sign=-1,
            kind=FlowKind.CONVERTER_INPUT,
            variable_cost=zero,
        ),
        bus_in,
        node,
    )
    ctx.register(
        FlowSpec(
            flow_id=flow_id(c.id, c.output),
            component_id=c.id,
            bus_id=c.output,
            sign=+1,
            kind=FlowKind.CONVERTER_OUTPUT,
            variable_cost=vom,
            nominal_capacity=fixed,
            investment_id=inv_id,
            nonconvex=c.operation.nonconvex,
            startup_cost=c.operation.startup_cost or 0.0,
            min_load=c.operation.min_load if c.operation.nonconvex else 0.0,
        ),
        node,
        bus_out,
    )


def _chp(ctx: _Ctx, c: Chp) -> None:
    tech = resolve_technology(ctx.catalog, c)
    assert tech.efficiency_el is not None
    assert tech.efficiency_th is not None
    nominal, inv_id, fixed = _nominal(ctx, c.id, c.capacity, tech, tech.capex)
    vom = np.full(ctx.n, tech.vom)
    el_flow = solph.flows.Flow(
        nominal_capacity=nominal,  # C-CAP / C-INV on the electrical output
        variable_costs=vom,
        minimum=c.operation.min_load if c.operation.nonconvex else None,  # C-OP-NC-2
        nonconvex=_nonconvex(ctx, c.operation),
    )
    b_in, b_el, b_th = ctx.buses[c.input], ctx.buses[c.output_el], ctx.buses[c.output_heat]
    node = solph.components.Converter(
        label=c.id,
        inputs={b_in: solph.flows.Flow()},
        outputs={b_el: el_flow, b_th: solph.flows.Flow()},
        conversion_factors={b_el: tech.efficiency_el, b_th: tech.efficiency_th},  # C-CONV
    )
    ctx.es.add(node)
    ctx.out.conversions.append(
        ConversionSpec(
            c.id,
            flow_id(c.input, c.id),
            {
                flow_id(c.id, c.output_el): np.full(ctx.n, tech.efficiency_el),
                flow_id(c.id, c.output_heat): np.full(ctx.n, tech.efficiency_th),
            },
        )
    )
    zero = np.zeros(ctx.n)
    ctx.register(
        FlowSpec(flow_id(c.input, c.id), c.id, c.input, -1, FlowKind.CONVERTER_INPUT, zero),
        b_in,
        node,
    )
    ctx.register(
        FlowSpec(
            flow_id(c.id, c.output_el),
            c.id,
            c.output_el,
            +1,
            FlowKind.CONVERTER_OUTPUT,
            vom,
            nominal_capacity=fixed,
            investment_id=inv_id,
            nonconvex=c.operation.nonconvex,
            startup_cost=c.operation.startup_cost or 0.0,
            min_load=c.operation.min_load if c.operation.nonconvex else 0.0,
        ),
        node,
        b_el,
    )
    ctx.register(
        FlowSpec(
            flow_id(c.id, c.output_heat), c.id, c.output_heat, +1, FlowKind.CONVERTER_OUTPUT, zero
        ),
        node,
        b_th,
    )


def _storage(ctx: _Ctx, c: Storage) -> None:
    tech = resolve_technology(ctx.catalog, c)
    assert tech.capex_energy is not None
    assert tech.efficiency_charge is not None
    assert tech.efficiency_discharge is not None
    assert tech.c_rate_charge is not None
    assert tech.c_rate_discharge is not None
    cap = c.capacity
    bus = ctx.buses[c.bus]
    a = ctx.annuity(tech)
    w = ctx.out.annual_weight
    vom = np.full(ctx.n, tech.vom)
    zero = np.zeros(ctx.n)
    charge_id, discharge_id = flow_id(c.bus, c.id), flow_id(c.id, c.bus)
    inv_id: str | None = None

    if cap.invest:
        inv_id = c.id
        max_energy = float(cap.max_energy or 0.0)
        fixed = cap.fixed_cost if cap.fixed_cost is not None else (tech.fixed_cost or 0.0)
        offset = a * fixed * w
        minimum = cap.min_energy or 0.0
        nonconvex = minimum > 0 or offset > 0
        ep_energy = tech.capex_energy * (a + tech.fom) * w
        energy_nominal: Any = solph.Investment(  # O-CAPEX-STO, C-STO-2
            ep_costs=ep_energy,
            maximum=max_energy,
            minimum=minimum,
            existing=cap.existing_energy,
            nonconvex=nonconvex,
            offset=offset,
        )
        ctx.out.investments[inv_id] = InvestmentSpec(
            inv_id,
            c.id,
            "storage",
            cap.existing_energy,
            max_energy,
            minimum,
            ep_energy,
            offset,
            nonconvex,
            capex_cost=a * tech.capex_energy * w,
            fom_cost=tech.fom * tech.capex_energy * w,
            overnight=tech.capex_energy,
            overnight_fixed=fixed if nonconvex else 0.0,
        )
        # O-CAPEX-STO: power capex charged on the discharge capacity only
        ep_power = (tech.capex_power or 0.0) * (a + tech.fom) * w
        charge_nominal: Any = solph.Investment(  # C-STO-4 via invest_relation_input_capacity
            existing=tech.c_rate_charge * cap.existing_energy,
            maximum=tech.c_rate_charge * max_energy,
        )
        discharge_nominal: Any = solph.Investment(
            ep_costs=ep_power,
            existing=tech.c_rate_discharge * cap.existing_energy,
            maximum=tech.c_rate_discharge * max_energy,
        )
        for suffix, ep, rate in (
            ("charge", 0.0, tech.c_rate_charge),
            ("discharge", ep_power, tech.c_rate_discharge),
        ):
            ctx.out.investments[f"{c.id}:{suffix}"] = InvestmentSpec(
                investment_id=f"{c.id}:{suffix}",
                component_id=c.id,
                target="flow",
                existing=rate * cap.existing_energy,
                maximum=rate * max_energy,
                minimum=0.0,
                ep_costs=ep,
                offset=0.0,
                nonconvex=False,
                capex_cost=ep and a * (tech.capex_power or 0.0) * w,
                fom_cost=ep and tech.fom * (tech.capex_power or 0.0) * w,
                overnight=(tech.capex_power or 0.0) if suffix == "discharge" else 0.0,
            )
        relations: dict[str, Any] = {
            "invest_relation_input_capacity": tech.c_rate_charge,
            "invest_relation_output_capacity": tech.c_rate_discharge,
        }
    else:
        energy_nominal = cap.existing_energy
        charge_nominal = tech.c_rate_charge * cap.existing_energy  # C-STO-4
        discharge_nominal = tech.c_rate_discharge * cap.existing_energy
        relations = {}

    node = solph.components.GenericStorage(
        label=c.id,
        inputs={bus: solph.flows.Flow(nominal_capacity=charge_nominal, variable_costs=vom)},
        outputs={bus: solph.flows.Flow(nominal_capacity=discharge_nominal)},
        nominal_capacity=energy_nominal,
        loss_rate=tech.self_discharge,  # C-STO-1
        inflow_conversion_factor=tech.efficiency_charge,
        outflow_conversion_factor=tech.efficiency_discharge,
        min_storage_level=tech.min_soc,  # C-STO-2
        initial_storage_level=None,
        balanced=True,  # C-STO-3
        **relations,
    )
    ctx.es.add(node)
    ctx.out.storage_nodes[c.id] = node
    _add_fixed_om_existing(  # O-FOM-EX of existing energy and discharge capacity
        ctx,
        c.id,
        tech.fom
        * (
            tech.capex_energy * cap.existing_energy
            + (tech.capex_power or 0.0) * tech.c_rate_discharge * cap.existing_energy
        ),
    )
    ctx.register(
        FlowSpec(
            charge_id,
            c.id,
            c.bus,
            -1,
            FlowKind.STORAGE_CHARGE,
            vom,
            nominal_capacity=None if cap.invest else float(charge_nominal),
            investment_id=f"{c.id}:charge" if cap.invest else None,
        ),
        bus,
        node,
    )
    ctx.register(
        FlowSpec(
            discharge_id,
            c.id,
            c.bus,
            +1,
            FlowKind.STORAGE_DISCHARGE,
            zero,
            nominal_capacity=None if cap.invest else float(discharge_nominal),
            investment_id=f"{c.id}:discharge" if cap.invest else None,
        ),
        node,
        bus,
    )
    ctx.out.storages[c.id] = StorageSpec(
        storage_id=c.id,
        bus_id=c.bus,
        charge_flow=charge_id,
        discharge_flow=discharge_id,
        efficiency_charge=tech.efficiency_charge,
        efficiency_discharge=tech.efficiency_discharge,
        loss_rate=tech.self_discharge,
        min_soc=tech.min_soc,
        existing_energy=cap.existing_energy,
        investment_id=inv_id,
    )


def _demand(ctx: _Ctx, c: Demand) -> None:
    profile = ctx.arr(c.profile)
    node = solph.components.Sink(
        label=c.id,
        inputs={ctx.buses[c.bus]: solph.flows.Flow(nominal_capacity=1.0, fix=profile)},  # C-FIX
    )
    ctx.es.add(node)
    spec = FlowSpec(
        flow_id=flow_id(c.bus, c.id),
        component_id=c.id,
        bus_id=c.bus,
        sign=-1,
        kind=FlowKind.DEMAND,
        variable_cost=np.zeros(ctx.n),
        nominal_capacity=float(profile.max()) if len(profile) else 0.0,
        profile=profile,
        profile_fixed=True,
        profile_absolute=True,
    )
    ctx.register(spec, ctx.buses[c.bus], node)


def _add_slack(ctx: _Ctx) -> None:
    """Shortage source and excess sink per bus (C-BAL sigma terms, O-SLACK, ADR 0006)."""
    penalty = np.full(ctx.n, ctx.scenario.solver.slack.penalty)
    for bus_id, bus in ctx.buses.items():
        shortage = solph.components.Source(
            label=f"{SLACK_SHORTAGE_PREFIX}{bus_id}",
            outputs={bus: solph.flows.Flow(variable_costs=penalty)},
        )
        excess = solph.components.Sink(
            label=f"{SLACK_EXCESS_PREFIX}{bus_id}",
            inputs={bus: solph.flows.Flow(variable_costs=penalty)},
        )
        ctx.es.add(shortage, excess)
        ctx.register(
            FlowSpec(
                flow_id(shortage.label, bus_id),
                shortage.label,
                bus_id,
                +1,
                FlowKind.SLACK_SHORTAGE,
                penalty,
            ),
            shortage,
            bus,
        )
        ctx.register(
            FlowSpec(
                flow_id(bus_id, excess.label),
                excess.label,
                bus_id,
                -1,
                FlowKind.SLACK_EXCESS,
                penalty,
            ),
            bus,
            excess,
        )


def _add_co2_cap(out: CompiledModel) -> None:
    """C-CO2: sum_t sum_f e_{f,t} P_{f,t} dt <= cap (prorated to the horizon)."""
    m = out.model
    emitting = [(fid, s) for fid, s in out.flows.items() if s.emission_factor is not None]
    if not emitting:
        log.info("co2_cap set but no flow emits; constraint C-CO2 is trivially satisfied")
        return
    expr = sum(
        float(spec.emission_factor[t])
        * m.flow[out.flow_nodes[fid][0], out.flow_nodes[fid][1], t]
        * m.timeincrement[t]
        for fid, spec in emitting
        if spec.emission_factor is not None
        for t in m.TIMESTEPS
    )
    m.co2_cap = po.Constraint(expr=expr <= out.co2_cap)


def _invest_terms(out: CompiledModel, inv_id: str) -> tuple[Any, Any]:
    """(new-capacity expression, build binary or None) of an investment, as Pyomo terms."""
    m = out.model
    spec = out.investments[inv_id]
    if spec.target == "storage":
        blk = m.GenericInvestmentStorageBlock
        node = out.storage_nodes[spec.component_id]
        status = getattr(blk, "invest_status", None)
        binary = status[node, 0] if status is not None and (node, 0) in status else None
        return blk.invest[node, 0], binary
    fid = next(f for f, s in out.flows.items() if s.investment_id == inv_id)
    s, t = out.flow_nodes[fid]
    inc = getattr(m, "InvestNonConvexFlowBlock", None)
    inc_invest = getattr(inc, "invest", None) if inc is not None else None
    if inc_invest is not None and (s, t, 0) in inc_invest:
        # This block's invest is the total capacity (non-convex investments have no existing).
        status = getattr(inc, "invest_status", None)
        binary = status[s, t, 0] if status is not None and (s, t, 0) in status else None
        return inc_invest[s, t, 0] - spec.existing, binary
    blk = m.InvestmentFlowBlock
    status = getattr(blk, "invest_status", None)
    binary = status[s, t, 0] if status is not None and (s, t, 0) in status else None
    return blk.invest[s, t, 0], binary


def _add_budget(out: CompiledModel) -> None:
    """C-BUDGET: sum_f c_f^capex * new_f + c_f^fix * y_f <= B (overnight EUR, not prorated)."""
    m = out.model
    terms: list[Any] = []
    for inv_id, spec in out.investments.items():
        if spec.overnight <= 0 and spec.overnight_fixed <= 0:
            continue
        new, binary = _invest_terms(out, inv_id)
        terms.append(spec.overnight * new)
        if binary is not None and spec.overnight_fixed > 0:
            terms.append(spec.overnight_fixed * binary)
    if not terms:
        log.info("max_investment set but nothing can be built; C-BUDGET is trivially satisfied")
        return
    m.max_investment = po.Constraint(expr=sum(terms) <= out.max_investment)


def _add_self_sufficiency(out: CompiledModel, scenario: Scenario) -> None:
    """C-SS: sum_t import_t dt <= (1 - s) * sum_t (demand_t + converter input_t) dt on the
    electricity buses (the definition of K-SS)."""
    m = out.model
    el = {b.id for b in scenario.buses if b.carrier is Carrier.ELECTRICITY}
    out.electricity_buses = tuple(sorted(el))
    share = 1.0 - float(out.min_self_sufficiency or 0.0)

    def flows_of(kinds: tuple[FlowKind, ...]) -> list[str]:
        return [f for f, s in out.flows.items() if s.bus_id in el and s.kind in kinds]

    imports = flows_of((FlowKind.GRID_IMPORT,))
    consumers = flows_of((FlowKind.DEMAND, FlowKind.CONVERTER_INPUT))
    if not imports:
        log.info("min_self_sufficiency set but nothing is imported; C-SS is trivially satisfied")
        return

    def energy(fids: list[str]) -> Any:
        return sum(
            m.flow[out.flow_nodes[f][0], out.flow_nodes[f][1], t] * m.timeincrement[t]
            for f in fids
            for t in m.TIMESTEPS
        )

    m.min_self_sufficiency = po.Constraint(expr=energy(imports) <= share * energy(consumers))


_BUILDERS: dict[type, Callable[[_Ctx, Any], None]] = {
    GridImport: _grid_import,
    Commodity: _grid_import,
    GridExport: _grid_export,
    Renewable: _renewable,
    HeatPump: _converter,
    Boiler: _converter,
    ElectricHeater: _converter,
    Chiller: _converter,
    Chp: _chp,
    Storage: _storage,
    Demand: _demand,
}
