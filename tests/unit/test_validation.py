from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from milp_energy.catalog import load_catalog
from milp_energy.domain import Catalog, ColumnMeta, Scenario, TimeSeriesTable
from milp_energy.errors import ScenarioValidationError
from milp_energy.validation import ValidationReport, validate_scenario
from tests.conftest import STRICT, make_table

CATALOG: Catalog = load_catalog()


def run(raw: dict[str, Any], table: TimeSeriesTable | None = None) -> ValidationReport:
    scenario = Scenario.model_validate(raw, context=STRICT)
    return validate_scenario(scenario, CATALOG, table if table is not None else make_table())


def component(raw: dict[str, Any], comp_id: str) -> dict[str, Any]:
    return next(c for c in raw["components"] if c["id"] == comp_id)


def test_reference_scenario_is_valid(district_raw: dict[str, Any]) -> None:
    report = run(district_raw)
    assert report.errors == []
    assert report.warnings == []
    report.raise_for_errors()  # no-op


def test_raise_for_errors() -> None:
    with pytest.raises(ScenarioValidationError, match="boom"):
        ValidationReport(errors=["boom"]).raise_for_errors()


Mutation = Callable[[dict[str, Any]], None]


def _dup_id(raw: dict[str, Any]) -> None:
    component(raw, "boiler")["id"] = "heat"


def _unknown_bus(raw: dict[str, Any]) -> None:
    component(raw, "demand_el")["bus"] = "nowhere"


def _wrong_carrier(raw: dict[str, Any]) -> None:
    component(raw, "boiler")["input"] = "el"


def _orphan_bus(raw: dict[str, Any]) -> None:
    raw["buses"].append({"id": "h2", "carrier": "electricity"})


def _no_consumer(raw: dict[str, Any]) -> None:
    raw["components"] = [c for c in raw["components"] if c["id"] != "demand_cold"]


def _unknown_tech(raw: dict[str, Any]) -> None:
    component(raw, "pv")["technology"] = "fusion"


def _wrong_category(raw: dict[str, Any]) -> None:
    component(raw, "pv")["technology"] = "gas_boiler"


def _missing_column(raw: dict[str, Any]) -> None:
    component(raw, "demand_el")["profile"] = "ts:demand_typo"


def _wrong_unit(raw: dict[str, Any]) -> None:
    component(raw, "grid_import")["price"] = "ts:demand_el"


def _cf_out_of_range(raw: dict[str, Any]) -> None:
    component(raw, "pv")["profile"] = 1.5


def _bad_ef(raw: dict[str, Any]) -> None:
    component(raw, "gas_supply")["emission_factor"] = "3 t/MWh"


def _bad_cop(raw: dict[str, Any]) -> None:
    component(raw, "hp")["cop"] = 0.5


def _bad_eer(raw: dict[str, Any]) -> None:
    component(raw, "chiller")["eer"] = 40


def _low_slack(raw: dict[str, Any]) -> None:
    raw["solver"]["slack"]["penalty"] = "500 EUR/MWh"


def _periods(raw: dict[str, Any]) -> None:
    raw["time"]["periods"] = 24


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_dup_id, "id 'heat' is used 2 times"),
        (_unknown_bus, "bus 'nowhere' is not a defined bus"),
        (_wrong_carrier, "carries 'electricity', expected 'natural_gas'"),
        (_orphan_bus, "bus 'h2' has no component supplying"),
        (_no_consumer, "bus 'cold' has no component taking"),
        (_unknown_tech, "technology 'fusion' not found"),
        (_wrong_category, "needs a technology of category 'renewable'"),
        (_missing_column, "column 'demand_typo' not found"),
        (_wrong_unit, "is in 'MW', expected 'EUR/MWh'"),
        (_cf_out_of_range, "outside the allowed range [0, 1] for capacity_factor"),
        (_bad_ef, "for emission_factor"),
        (_bad_cop, "for cop"),
        (_bad_eer, "for eer"),
        (_low_slack, "must be at least 10x the largest variable cost"),
        (_periods, "timeseries has 48 steps but time.periods is 24"),
    ],
)
def test_errors(district_raw: dict[str, Any], mutate: Mutation, message: str) -> None:
    mutate(district_raw)
    report = run(district_raw)
    assert not report.ok
    assert any(message in e for e in report.errors), report.errors


def test_heat_pump_without_cop_needs_ambient_temperature(district_raw: dict[str, Any]) -> None:
    table = make_table()
    table.data = table.data.drop(columns="t_ambient")
    del table.meta.columns["t_ambient"]
    report = run(district_raw, table)
    assert any("column 't_ambient' not found" in e for e in report.errors)
    component(district_raw, "hp")["cop"] = 3.0
    assert run(district_raw, table).ok


def test_series_without_timeseries_file(district_raw: dict[str, Any]) -> None:
    scenario = Scenario.model_validate(district_raw, context=STRICT)
    report = validate_scenario(scenario, CATALOG, None)
    assert any("no 'timeseries' file is set" in e for e in report.errors)


def test_constants_are_range_checked_without_table() -> None:
    raw = {
        "name": "tiny",
        "time": {"periods": 24},
        "buses": [{"id": "el", "carrier": "electricity"}],
        "components": [
            {"id": "grid", "type": "grid_import", "bus": "el", "price": "6000 EUR/MWh"},
            {"id": "load", "type": "demand", "bus": "el", "profile": "1 MW"},
        ],
    }
    scenario = Scenario.model_validate(raw, context=STRICT)
    report = validate_scenario(scenario, CATALOG, None)
    assert any("for price" in e for e in report.errors)


def test_nan_in_referenced_column(district_raw: dict[str, Any]) -> None:
    table = make_table()
    table.data.loc[5, "demand_el"] = np.nan
    report = run(district_raw, table)
    assert any("contains missing values" in e for e in report.errors)


def test_warning_for_unusual_price(district_raw: dict[str, Any]) -> None:
    component(district_raw, "gas_supply")["price"] = "1500 EUR/MWh"
    district_raw["solver"]["slack"]["penalty"] = "1e6 EUR/MWh"
    report = run(district_raw)
    assert report.ok
    assert any("unusual values" in w for w in report.warnings)


def test_warning_for_export_above_import(district_raw: dict[str, Any]) -> None:
    component(district_raw, "grid_export")["price"] = "120 EUR/MWh"
    report = run(district_raw)
    assert report.ok
    assert any("could import and export simultaneously" in w for w in report.warnings)


def test_warning_when_peak_exceeds_supply(district_raw: dict[str, Any]) -> None:
    component(district_raw, "chiller")["capacity"] = {"existing": "0.5 MW"}
    report = run(district_raw)
    assert report.ok
    assert any("bus 'cold': peak demand" in w for w in report.warnings)


def test_chp_contributes_to_both_buses(district_raw: dict[str, Any]) -> None:
    district_raw["components"].append(
        {
            "id": "chp",
            "type": "chp",
            "input": "gas",
            "output_el": "el",
            "output_heat": "heat",
            "technology": "chp_gas_engine",
            "capacity": {"existing": "1 MW"},
        }
    )
    component(district_raw, "grid_import").pop("max_power")
    assert run(district_raw).ok


def test_slack_check_skipped_when_disabled(district_raw: dict[str, Any]) -> None:
    district_raw["solver"]["slack"] = {"enabled": False, "penalty": "1 EUR/MWh"}
    assert run(district_raw).ok


def test_meta_unit_mismatch_detected(district_raw: dict[str, Any]) -> None:
    table = make_table()
    table.meta.columns["pv_cf"] = ColumnMeta(unit_internal="MW", unit_source="kW")
    report = run(district_raw, table)
    assert any("'pv_cf' is in 'MW', expected '-'" in e for e in report.errors)
