from typing import Any

import pandas as pd
import pytest
from pydantic import ValidationError

from milp_energy.domain import (
    Capacity,
    ColumnMeta,
    Operation,
    Scenario,
    SeriesRef,
    StorageCapacity,
    Technology,
    TimeConfig,
    TimeSeriesMeta,
    TimeSeriesTable,
)

STRICT = {"strict_units": True}


class TestCapacity:
    def test_invest_requires_max(self) -> None:
        with pytest.raises(ValidationError, match="'max' is required"):
            Capacity(invest=True)

    def test_min_must_not_exceed_max(self) -> None:
        with pytest.raises(ValidationError, match="must not exceed"):
            Capacity(invest=True, min=5, max=3)

    def test_bounds_only_with_invest(self) -> None:
        with pytest.raises(ValidationError, match="only allowed when 'invest'"):
            Capacity(max=3)

    def test_nonconvex_and_upper_bound(self) -> None:
        assert not Capacity(existing=1, invest=True, max=3).nonconvex
        assert Capacity(invest=True, min=1, max=3).nonconvex
        assert Capacity(invest=True, max=3, fixed_cost=1000).nonconvex
        assert Capacity(existing=1, invest=True, max=3).upper_bound == 4
        assert Capacity(existing=2).upper_bound == 2

    def test_strict_mode_requires_units(self) -> None:
        with pytest.raises(ValidationError, match="explicit unit"):
            Capacity.model_validate({"existing": 1}, context=STRICT)
        cap = Capacity.model_validate({"existing": "500 kW"}, context=STRICT)
        assert cap.existing == pytest.approx(0.5)

    def test_series_reference_not_allowed_for_capacity(self) -> None:
        with pytest.raises(ValidationError, match="not allowed"):
            Capacity.model_validate({"existing": "ts:cap"})


class TestStorageCapacity:
    def test_rules(self) -> None:
        with pytest.raises(ValidationError, match="'max_energy' is required"):
            StorageCapacity(invest=True)
        with pytest.raises(ValidationError, match="must not exceed"):
            StorageCapacity(invest=True, min_energy=5, max_energy=1)
        with pytest.raises(ValidationError, match="only allowed"):
            StorageCapacity(max_energy=1)
        cap = StorageCapacity(existing_energy=1, invest=True, min_energy=1, max_energy=4)
        assert cap.nonconvex
        assert cap.upper_bound == 5


def test_operation_requires_nonconvex_for_min_load() -> None:
    with pytest.raises(ValidationError, match="require 'nonconvex: true'"):
        Operation(min_load=0.3)
    assert Operation(nonconvex=True, min_load=0.3).min_load == 0.3


def test_time_config_only_hourly() -> None:
    with pytest.raises(ValidationError, match="1 h time step"):
        TimeConfig.model_validate({"timestep": "15 min"}, context=STRICT)
    assert TimeConfig.model_validate({"timestep": "60 min"}, context=STRICT).timestep == 1.0


class TestScenario:
    def test_series_references_are_parsed(self, district_scenario: Scenario) -> None:
        grid = district_scenario.components[0]
        assert grid.type == "grid_import"
        assert grid.price == SeriesRef(column="price_import", unit="EUR/MWh")
        assert grid.emission_factor == SeriesRef(column="ef_grid", unit="t/MWh")
        assert district_scenario.economics.co2_price == 80.0

    def test_empty_series_reference(self, district_raw: dict[str, Any]) -> None:
        district_raw["components"][0]["price"] = "ts:"
        with pytest.raises(ValidationError, match="missing column name"):
            Scenario.model_validate(district_raw, context=STRICT)

    def test_unknown_component_type(self, district_raw: dict[str, Any]) -> None:
        district_raw["components"][0]["type"] = "nuclear"
        with pytest.raises(ValidationError, match="does not match any of the expected tags"):
            Scenario.model_validate(district_raw, context=STRICT)

    def test_unknown_field_is_rejected(self, district_raw: dict[str, Any]) -> None:
        district_raw["components"][0]["colour"] = "red"
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            Scenario.model_validate(district_raw, context=STRICT)

    def test_json_round_trip_in_strict_mode(self, district_scenario: Scenario) -> None:
        dumped = district_scenario.model_dump(mode="json", exclude_none=True)
        assert dumped["components"][0]["price"] == "ts:price_import"
        assert dumped["components"][3]["capacity"]["existing"] == "0.2 MW"
        reloaded = Scenario.model_validate(dumped, context=STRICT)
        assert reloaded == district_scenario

    def test_bus_lookup(self, district_scenario: Scenario) -> None:
        bus = district_scenario.bus("heat")
        assert bus is not None
        assert bus.carrier == "heat_lt"
        assert district_scenario.bus("nope") is None


class TestTechnology:
    def test_required_fields_per_category(self) -> None:
        with pytest.raises(ValidationError, match="requires: efficiency"):
            Technology(category="boiler", source="x", lifetime=20, capex=1e5)

    def test_chp_efficiency_sum(self) -> None:
        with pytest.raises(ValidationError, match="must not exceed 1"):
            Technology(
                category="chp",
                source="x",
                lifetime=20,
                capex=1e6,
                efficiency_el=0.6,
                efficiency_th=0.6,
            )

    def test_source_is_mandatory(self) -> None:
        with pytest.raises(ValidationError, match="source"):
            Technology.model_validate({"category": "renewable", "lifetime": 20, "capex": 1e6})


def test_timeseries_table_checks_columns() -> None:
    meta = TimeSeriesMeta(columns={"a": ColumnMeta(unit_internal="MW", unit_source="kW")})
    with pytest.raises(ValueError, match="columns differ"):
        TimeSeriesTable(data=pd.DataFrame({"b": [1.0]}), meta=meta)
    table = TimeSeriesTable(data=pd.DataFrame({"a": [1.0, 2.0]}), meta=meta)
    assert table.periods == 2
    assert table.unit("a") == "MW"
