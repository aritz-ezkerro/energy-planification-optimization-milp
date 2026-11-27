"""Pre-solve validation (RF-03, docs/VALIDATION_PLAN.md §5 step 1).

All problems are collected and reported together. ``errors`` block the optimisation;
``warnings`` are shown to the user but do not block.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from milp_energy.catalog import resolve_technology
from milp_energy.domain import (
    Boiler,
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
    Renewable,
    Scenario,
    SeriesRef,
    Storage,
    Technology,
    TimeSeriesTable,
)
from milp_energy.errors import ScenarioValidationError

if TYPE_CHECKING:
    from milp_energy.io import ScenarioBundle

#: Column with the ambient temperature used by P-COP when a heat pump has no explicit COP.
AMBIENT_TEMPERATURE_COLUMN = "t_ambient"
#: The slack penalty must exceed the largest variable cost by this factor (ADR 0006).
SLACK_PENALTY_FACTOR = 10.0


@dataclass(frozen=True)
class _Range:
    low: float
    high: float
    warn_low: float | None = None
    warn_high: float | None = None


RANGES: dict[str, _Range] = {
    "capacity_factor": _Range(0.0, 1.0),
    "demand": _Range(0.0, math.inf),
    "cop": _Range(1.0, 10.0),
    "eer": _Range(1.0, 15.0),
    "emission_factor": _Range(0.0, 2.0),
    "price": _Range(-500.0, 5000.0, warn_low=-50.0, warn_high=1000.0),
    "ambient_temperature": _Range(-40.0, 50.0),
}

# (input carrier, output carriers) per converter type.
_CONVERTER_CARRIERS: dict[type, tuple[Carrier, tuple[Carrier, ...]]] = {
    HeatPump: (Carrier.ELECTRICITY, (Carrier.HEAT_LT,)),
    Boiler: (Carrier.NATURAL_GAS, (Carrier.HEAT_LT,)),
    ElectricHeater: (Carrier.ELECTRICITY, (Carrier.HEAT_LT,)),
    Chiller: (Carrier.ELECTRICITY, (Carrier.COLD,)),
    Chp: (Carrier.NATURAL_GAS, (Carrier.ELECTRICITY, Carrier.HEAT_LT)),
}


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def raise_for_errors(self) -> None:
        if self.errors:
            raise ScenarioValidationError(self.errors)


def validate_bundle(bundle: ScenarioBundle) -> ValidationReport:
    return validate_scenario(bundle.scenario, bundle.catalog, bundle.timeseries)


def validate_scenario(
    scenario: Scenario, catalog: Catalog, timeseries: TimeSeriesTable | None
) -> ValidationReport:
    report = ValidationReport()
    _check_ids(scenario, report)
    _check_bus_references(scenario, report)
    technologies = _check_technologies(scenario, catalog, report)
    _check_solver_limitations(scenario, technologies, report)
    _check_bus_connectivity(scenario, report)
    _check_series(scenario, timeseries, report)
    if report.errors:
        # Numeric checks below assume a coherent scenario.
        return report
    _check_supply_vs_peak(scenario, technologies, timeseries, report)
    _check_slack_penalty(scenario, technologies, timeseries, report)
    _check_export_vs_import_price(scenario, timeseries, report)
    return report


# --- topology ------------------------------------------------------------------------------


def _check_ids(scenario: Scenario, report: ValidationReport) -> None:
    ids = [b.id for b in scenario.buses] + [c.id for c in scenario.components]
    for dup, count in Counter(ids).items():
        if count > 1:
            report.errors.append(
                f"id '{dup}' is used {count} times (bus and component ids share one namespace)"
            )


def _bus_ports(component: object) -> list[tuple[str, str]]:
    """(field name, bus id) pairs of a component."""
    names = ("bus", "input", "output", "output_el", "output_heat")
    return [
        (n, getattr(component, n)) for n in names if isinstance(getattr(component, n, None), str)
    ]


def _check_bus_references(scenario: Scenario, report: ValidationReport) -> None:
    for comp in scenario.components:
        for field_name, bus_id in _bus_ports(comp):
            bus = scenario.bus(bus_id)
            if bus is None:
                report.errors.append(
                    f"component '{comp.id}': {field_name} '{bus_id}' is not a defined bus"
                )
                continue
            expected = _expected_carrier(comp, field_name)
            if expected is not None and bus.carrier is not expected:
                report.errors.append(
                    f"component '{comp.id}': {field_name} bus '{bus_id}' carries "
                    f"'{bus.carrier}', expected '{expected}'"
                )


def _expected_carrier(comp: object, field_name: str) -> Carrier | None:
    if isinstance(comp, GridImport | GridExport | Renewable):
        return Carrier.ELECTRICITY
    carriers = _CONVERTER_CARRIERS.get(type(comp))
    if carriers is None:
        return None
    inp, outs = carriers
    if field_name == "input":
        return inp
    if field_name in ("output", "output_el"):
        return outs[0]
    if field_name == "output_heat":
        return outs[1]
    return None


def _check_bus_connectivity(scenario: Scenario, report: ValidationReport) -> None:
    producers: Counter[str] = Counter()
    consumers: Counter[str] = Counter()
    for comp in scenario.components:
        if isinstance(comp, GridImport | Commodity | Renewable):
            producers[comp.bus] += 1
        elif isinstance(comp, GridExport | Demand):
            consumers[comp.bus] += 1
        elif isinstance(comp, Chp):
            consumers[comp.input] += 1
            producers[comp.output_el] += 1
            producers[comp.output_heat] += 1
        elif isinstance(comp, HeatPump | Boiler | ElectricHeater | Chiller):
            consumers[comp.input] += 1
            producers[comp.output] += 1
    for bus in scenario.buses:
        if producers[bus.id] == 0:
            report.errors.append(f"bus '{bus.id}' has no component supplying energy to it")
        if consumers[bus.id] == 0:
            report.errors.append(f"bus '{bus.id}' has no component taking energy from it")


def _check_technologies(
    scenario: Scenario, catalog: Catalog, report: ValidationReport
) -> dict[str, Technology]:
    resolved: dict[str, Technology] = {}
    for comp in scenario.components:
        if not isinstance(
            comp, Renewable | HeatPump | Boiler | ElectricHeater | Chiller | Chp | Storage
        ):
            continue
        try:
            resolved[comp.id] = resolve_technology(catalog, comp)
        except ScenarioValidationError as exc:
            report.errors.extend(exc.problems)
    return resolved


def _check_solver_limitations(
    scenario: Scenario, technologies: dict[str, Technology], report: ValidationReport
) -> None:
    """oemof.solph 0.6 cannot combine existing capacity with some non-convex options."""
    for c in scenario.components:
        tech = technologies.get(c.id)
        if tech is None:
            continue
        cap = getattr(c, "capacity", None)
        if isinstance(c, Storage):
            # Same expressions as compiler/build.py::_storage (C-INV-NC).
            fixed = c.capacity.fixed_cost
            if fixed is None:
                fixed = tech.fixed_cost or 0.0
            nonconvex_inv = c.capacity.invest and ((c.capacity.min_energy or 0.0) > 0 or fixed > 0)
            if nonconvex_inv and c.capacity.existing_energy > 0:
                report.errors.append(
                    f"component '{c.id}': 'existing_energy' must be 0 when the investment is "
                    "non-convex ('min_energy' or 'fixed_cost'); model existing and new storage as "
                    "two components"
                )
            continue
        if cap is None or not cap.invest:
            continue
        # Same expressions as compiler/build.py::_investment (C-INV-NC).
        fixed = cap.fixed_cost if cap.fixed_cost is not None else (tech.fixed_cost or 0.0)
        minimum = cap.min if cap.min is not None else (tech.min_size or 0.0)
        nonconvex_inv = minimum > 0 or fixed > 0
        if cap.max is not None and minimum > cap.max:
            source = "capacity.min" if cap.min is not None else "catalogue 'min_size'"
            report.errors.append(
                f"component '{c.id}': {source} ({minimum:g} MW) exceeds capacity.max "
                f"({cap.max:g} MW), so it could never be built"
            )
        operation = getattr(c, "operation", None)
        nonconvex_op = bool(operation is not None and operation.nonconvex)
        if cap.existing > 0 and (nonconvex_inv or nonconvex_op):
            reason = (
                "the investment is non-convex ('min', 'fixed_cost' or catalogue "
                "'fixed_cost'/'min_size')"
                if nonconvex_inv
                else "the operation is non-convex (on/off) and capacity is invested"
            )
            report.errors.append(
                f"component '{c.id}': 'capacity.existing' must be 0 when {reason}; model the "
                "existing unit as a separate component"
            )


# --- time series and ranges ----------------------------------------------------------------


def _roles(scenario: Scenario) -> list[tuple[str, str, float | SeriesRef]]:
    """(component id + field, range key, value) for every value with a physical range."""
    out: list[tuple[str, str, float | SeriesRef]] = []
    for c in scenario.components:
        if isinstance(c, GridImport | Commodity):
            out.append((f"{c.id}.price", "price", c.price))
            out.append((f"{c.id}.emission_factor", "emission_factor", c.emission_factor))
        elif isinstance(c, GridExport):
            out.append((f"{c.id}.price", "price", c.price))
        elif isinstance(c, Renewable):
            out.append((f"{c.id}.profile", "capacity_factor", c.profile))
        elif isinstance(c, Demand):
            out.append((f"{c.id}.profile", "demand", c.profile))
        elif isinstance(c, HeatPump) and c.cop is not None:
            out.append((f"{c.id}.cop", "cop", c.cop))
        elif isinstance(c, Chiller) and c.eer is not None:
            out.append((f"{c.id}.eer", "eer", c.eer))
    return out


def _needs_ambient_temperature(scenario: Scenario) -> list[str]:
    return [c.id for c in scenario.components if isinstance(c, HeatPump) and c.cop is None]


def _check_series(
    scenario: Scenario, table: TimeSeriesTable | None, report: ValidationReport
) -> None:
    roles = _roles(scenario)
    hp_without_cop = _needs_ambient_temperature(scenario)
    if hp_without_cop:
        roles.append(
            (
                f"{', '.join(hp_without_cop)} (P-COP)",
                "ambient_temperature",
                SeriesRef(column=AMBIENT_TEMPERATURE_COLUMN, unit="degC"),
            )
        )
    uses_series = any(isinstance(v, SeriesRef) for _, _, v in roles)

    if table is None:
        if uses_series:
            report.errors.append(
                "the scenario references time series ('ts:...' or P-COP ambient temperature) "
                "but no 'timeseries' file is set"
            )
        for label, key, value in roles:
            if isinstance(value, float | int):
                _check_range(label, key, np.array([float(value)]), report)
        return

    if table.periods != scenario.time.periods:
        report.errors.append(
            f"timeseries has {table.periods} steps but time.periods is {scenario.time.periods}"
        )
    for label, key, value in roles:
        if isinstance(value, SeriesRef):
            if value.column not in table.data.columns:
                report.errors.append(f"{label}: column '{value.column}' not found in timeseries")
                continue
            unit = table.unit(value.column)
            if unit != value.unit:
                report.errors.append(
                    f"{label}: column '{value.column}' is in '{unit}', expected '{value.unit}'"
                )
                continue
            values = table.data[value.column].to_numpy(dtype=float)
            if np.isnan(values).any():
                report.errors.append(f"{label}: column '{value.column}' contains missing values")
                continue
        else:
            values = np.array([float(value)])
        _check_range(label, key, values, report)


def _check_range(label: str, key: str, values: np.ndarray, report: ValidationReport) -> None:
    rng = RANGES[key]
    lo, hi = float(values.min()), float(values.max())
    if lo < rng.low or hi > rng.high:
        report.errors.append(
            f"{label}: values in [{lo:g}, {hi:g}] outside the allowed range "
            f"[{rng.low:g}, {rng.high:g}] for {key}"
        )
        return
    if (rng.warn_low is not None and lo < rng.warn_low) or (
        rng.warn_high is not None and hi > rng.warn_high
    ):
        report.warnings.append(
            f"{label}: unusual values in [{lo:g}, {hi:g}] for {key} "
            f"(typical range [{rng.warn_low:g}, {rng.warn_high:g}])"
        )


# --- numeric heuristics (warnings / slack) --------------------------------------------------


def _array(value: float | SeriesRef, table: TimeSeriesTable | None) -> np.ndarray:
    if isinstance(value, SeriesRef):
        assert table is not None  # guaranteed by _check_series
        return table.data[value.column].to_numpy(dtype=float)
    return np.array([float(value)])


def _check_supply_vs_peak(
    scenario: Scenario,
    technologies: dict[str, Technology],
    table: TimeSeriesTable | None,
    report: ValidationReport,
) -> None:
    """Warn when the maximum possible supply of a bus is below its peak fixed demand."""
    supply: defaultdict[str, float] = defaultdict(float)
    unbounded: set[str] = set()
    for c in scenario.components:
        if isinstance(c, GridImport | Commodity):
            if c.max_power is None:
                unbounded.add(c.bus)
            else:
                supply[c.bus] += c.max_power
        elif isinstance(c, Renewable):
            supply[c.bus] += c.capacity.upper_bound * float(_array(c.profile, table).max())
        elif isinstance(c, Chp):
            tech = technologies[c.id]
            cap = c.capacity.upper_bound
            supply[c.output_el] += cap
            if tech.efficiency_el and tech.efficiency_th:
                supply[c.output_heat] += cap * tech.efficiency_th / tech.efficiency_el
        elif isinstance(c, HeatPump | Boiler | ElectricHeater | Chiller):
            supply[c.output] += c.capacity.upper_bound
        # Storage shifts energy in time but adds no net supply: deliberately ignored.
    for c in scenario.components:
        if isinstance(c, Demand) and c.bus not in unbounded:
            peak = float(_array(c.profile, table).max())
            if peak > supply[c.bus] + 1e-9:
                report.warnings.append(
                    f"bus '{c.bus}': peak demand of '{c.id}' ({peak:g} MW) exceeds the maximum "
                    f"possible supply ({supply[c.bus]:g} MW, storage excluded); the model may "
                    "need slack"
                )


def _check_slack_penalty(
    scenario: Scenario,
    technologies: dict[str, Technology],
    table: TimeSeriesTable | None,
    report: ValidationReport,
) -> None:
    slack = scenario.solver.slack
    if not (slack.enabled or slack.auto_retry):
        return
    if slack.enabled:
        report.warnings.append(
            "solver.slack.enabled is true: the penalty only dominates variable costs, not "
            "investment, fixed or start-up costs, so the optimum may use slack instead of "
            "building capacity; use it for diagnosis only and rely on auto_retry otherwise "
            "(ADR 0006)"
        )
    co2 = scenario.economics.co2_price
    largest = 0.0
    for c in scenario.components:
        if isinstance(c, GridImport | Commodity):
            cost = np.abs(_array(c.price, table)) + co2 * _array(c.emission_factor, table)
            largest = max(largest, float(cost.max()))
        elif isinstance(c, GridExport):
            largest = max(largest, float(np.abs(_array(c.price, table)).max()))
    for tech in technologies.values():
        largest = max(largest, tech.vom)
    if slack.penalty < SLACK_PENALTY_FACTOR * largest:
        report.errors.append(
            f"solver.slack.penalty ({slack.penalty:g} EUR/MWh) must be at least "
            f"{SLACK_PENALTY_FACTOR:g}x the largest variable cost ({largest:g} EUR/MWh) so that "
            "the solver never prefers slack over real supply (ADR 0006)"
        )


def _check_export_vs_import_price(
    scenario: Scenario, table: TimeSeriesTable | None, report: ValidationReport
) -> None:
    """Export paid above the effective import cost (price + CO2 price * ef) is arbitrage.

    With max_power on either side it is only a warning (simultaneous import/export); with both
    unbounded the model is unbounded, which is an error.
    """
    imports = [c for c in scenario.components if isinstance(c, GridImport)]
    exports = [c for c in scenario.components if isinstance(c, GridExport)]
    co2 = scenario.economics.co2_price
    for exp in exports:
        for imp in imports:
            if imp.bus != exp.bus:
                continue
            exp_p = _array(exp.price, table)
            imp_cost = _array(imp.price, table) + co2 * _array(imp.emission_factor, table)
            n = max(len(exp_p), len(imp_cost))
            diff = np.broadcast_to(exp_p, n) - np.broadcast_to(imp_cost, n)
            hours = int((diff > 0).sum())
            if not hours:
                continue
            if imp.max_power is None and exp.max_power is None:
                report.errors.append(
                    f"'{exp.id}' pays more than '{imp.id}' costs (price + CO2) in {hours} time "
                    "steps and neither has max_power: the model would be unbounded; set "
                    "max_power on one of them or fix the prices"
                )
            else:
                report.warnings.append(
                    f"'{exp.id}' pays more than '{imp.id}' costs (price + CO2) in {hours} time "
                    "steps; the model could import and export simultaneously (see "
                    "MATH_FORMULATION C-GRID)"
                )
