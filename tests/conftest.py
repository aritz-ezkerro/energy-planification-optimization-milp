"""Shared fixtures: a small district scenario (48 h) with synthetic time series."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml
from streamlit.testing.v1 import AppTest

from milp_energy import api
from milp_energy.domain import ColumnMeta, Scenario, TimeSeriesMeta, TimeSeriesTable
from milp_energy.io import save_timeseries
from milp_energy.scenarios import diagram as dg

PERIODS = 48
STRICT = {"strict_units": True}

SERIES_UNITS = {
    "price_import": "EUR/MWh",
    "price_export": "EUR/MWh",
    "ef_grid": "t/MWh",
    "pv_cf": "-",
    "demand_el": "MW",
    "demand_heat": "MW",
    "demand_cold": "MW",
    "t_ambient": "degC",
}


def synthetic_series(periods: int = PERIODS) -> pd.DataFrame:
    hour = np.arange(periods) % 24
    day_shape = np.clip(np.sin((hour - 6) / 12 * np.pi), 0, None)
    return pd.DataFrame(
        {
            "price_import": 80.0 + 70.0 * day_shape,
            "price_export": np.full(periods, 30.0),
            "ef_grid": 0.15 + 0.15 * (1 - day_shape),
            "pv_cf": 0.8 * day_shape,
            "demand_el": 1.0 + 1.0 * day_shape,
            "demand_heat": 3.0 - 2.0 * day_shape,
            "demand_cold": 0.2 + 0.8 * day_shape,
            "t_ambient": 5.0 + 15.0 * day_shape,
        }
    )


def make_table(periods: int = PERIODS) -> TimeSeriesTable:
    data = synthetic_series(periods)
    meta = TimeSeriesMeta(
        columns={
            name: ColumnMeta(unit_internal=unit, unit_source=unit, source="synthetic")
            for name, unit in SERIES_UNITS.items()
        }
    )
    return TimeSeriesTable(data=data, meta=meta)


DISTRICT_RAW: dict[str, Any] = {
    "schema_version": 1,
    "name": "district_test",
    "description": "Distrito sintético de pruebas",
    "scale": "district",
    "time": {"year": 2025, "periods": PERIODS, "timestep": "1 h", "timezone": "Europe/Madrid"},
    "economics": {"discount_rate": 0.05, "co2_price": "80 EUR/t"},
    "constraints": {"co2_cap": "50000 t"},
    "solver": {
        "name": "highs",
        "mip_gap": 0.01,
        "time_limit": "600 s",
        "threads": 0,
        "slack": {"penalty": "1e5 EUR/MWh"},
    },
    "timeseries": "timeseries/base.parquet",
    "buses": [
        {"id": "el", "carrier": "electricity"},
        {"id": "heat", "carrier": "heat_lt"},
        {"id": "cold", "carrier": "cold"},
        {"id": "gas", "carrier": "natural_gas"},
    ],
    "components": [
        {
            "id": "grid_import",
            "type": "grid_import",
            "bus": "el",
            "price": "ts:price_import",
            "emission_factor": "ts:ef_grid",
            "max_power": "5 MW",
        },
        {
            "id": "grid_export",
            "type": "grid_export",
            "bus": "el",
            "price": "ts:price_export",
            "max_power": "5 MW",
        },
        {
            "id": "gas_supply",
            "type": "commodity",
            "bus": "gas",
            "price": "45 EUR/MWh",
            "emission_factor": "0.202 t/MWh",
        },
        {
            "id": "pv",
            "type": "renewable",
            "bus": "el",
            "technology": "pv_rooftop",
            "profile": "ts:pv_cf",
            "capacity": {"existing": "200 kW", "invest": True, "max": "3 MW"},
        },
        {
            "id": "hp",
            "type": "heat_pump",
            "input": "el",
            "output": "heat",
            "technology": "heat_pump_air_water",
            "capacity": {"invest": True, "max": "4 MW"},
            "operation": {"nonconvex": True, "min_load": 0.3},
        },
        {
            "id": "boiler",
            "type": "boiler",
            "input": "gas",
            "output": "heat",
            "technology": "gas_boiler",
            "capacity": {"existing": "3 MW"},
        },
        {
            "id": "chiller",
            "type": "chiller",
            "input": "el",
            "output": "cold",
            "technology": "chiller_air",
            "capacity": {"invest": True, "max": "2 MW"},
        },
        {
            "id": "battery",
            "type": "storage",
            "bus": "el",
            "technology": "li_ion",
            "capacity": {"invest": True, "max_energy": "10 MWh"},
        },
        {
            "id": "tes",
            "type": "storage",
            "bus": "heat",
            "technology": "water_tank_heat",
            "capacity": {"invest": True, "max_energy": "40 MWh"},
        },
        {"id": "demand_el", "type": "demand", "bus": "el", "profile": "ts:demand_el"},
        {"id": "demand_heat", "type": "demand", "bus": "heat", "profile": "ts:demand_heat"},
        {"id": "demand_cold", "type": "demand", "bus": "cold", "profile": "ts:demand_cold"},
    ],
}


@pytest.fixture
def district_raw() -> dict[str, Any]:
    """A deep copy of the raw (YAML-like) district scenario, safe to mutate."""
    return copy.deepcopy(DISTRICT_RAW)


@pytest.fixture
def district_scenario(district_raw: dict[str, Any]) -> Scenario:
    return Scenario.model_validate(district_raw, context=STRICT)


@pytest.fixture
def table() -> TimeSeriesTable:
    return make_table()


def write_project(root: Path, raw: dict[str, Any], table: TimeSeriesTable | None) -> Path:
    """Create a project folder and return the scenario path."""
    (root / "project.yaml").write_text("name: test\n", encoding="utf-8")
    scenario_path = root / "scenarios" / "base.yaml"
    scenario_path.parent.mkdir(parents=True)
    scenario_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    if table is not None:
        save_timeseries(table, root / "timeseries" / "base.parquet")
    return scenario_path


@pytest.fixture
def project_scenario(tmp_path: Path, district_raw: dict[str, Any], table: TimeSeriesTable) -> Path:
    return write_project(tmp_path, district_raw, table)


APP_DIR = Path(__file__).resolve().parents[1] / "app"


def ui_page(name: str, project: Path | None = None, **state: Any) -> Any:
    """Run one page of the guided UI (ADR 0008) through the app entry point with AppTest.

    The project is adopted first (schema 2, a project lifetime) so its steps can unlock.
    """
    if str(APP_DIR) not in sys.path:
        sys.path.insert(0, str(APP_DIR))
    at = AppTest.from_file(str(APP_DIR / "streamlit_app.py"), default_timeout=90)
    if project is not None:
        settings = api.migrate_project(project)
        if settings.lifetime is None:
            api.update_settings(
                project, name=settings.name, description=settings.description, lifetime_years=25
            )
        at.session_state["project"] = str(project)
    for key, value in state.items():
        at.session_state[key] = value
    at.switch_page(f"views/{name.removesuffix('.py')}.py")
    return at.run()


#: Two entities with electricity and heat, for the guided workflow tests.
GUIDED_SPEC: dict[str, Any] = {
    "entities": [
        {
            "id": "residencial_a",
            "name": "Residencial A",
            "units": 25,
            "consumptions": [
                {
                    "id": "electricidad",
                    "name": "Electricidad",
                    "carrier": "electricity",
                    "annual": "3.5 MWh",
                    "profile": "unifamiliar_electricidad",
                },
                {
                    "id": "calefaccion",
                    "name": "Calefacción",
                    "carrier": "heat_lt",
                    "annual": "9 MWh",
                    "profile": "unifamiliar_calefaccion",
                },
            ],
        },
        {
            "id": "servicios",
            "name": "Servicios",
            "consumptions": [
                {
                    "id": "calor",
                    "name": "Calor",
                    "carrier": "heat_lt",
                    "annual": "40 MWh",
                    "profile": "unifamiliar_calefaccion",
                }
            ],
        },
    ]
}


def designed_project(
    base: Path, *, periods: int = 8760, spec: dict[str, Any] | None = None
) -> tuple[Path, Path]:
    """Project whose current scenario has consumptions and a complete design."""
    spec = GUIDED_SPEC if spec is None else spec
    root = api.create_blank_project(base, name="Proyecto UI", lifetime_years=25)
    scenario = api.scenario_file(root, "actual")
    assert api.apply_consumptions(scenario, spec) == []
    diagram = dg.merge_by_carrier(api.load_diagram(scenario), "heat_lt")
    el_bus = next(b for b, c in diagram.buses().items() if c == "electricity")
    heat_bus = next(b for b, c in diagram.buses().items() if c == "heat_lt")
    diagram, grid = dg.add_block(diagram, "grid_el")
    diagram.block(grid).data.pop("max_power", None)
    diagram = dg.connect(diagram, grid, el_bus)
    diagram, heater = dg.add_block(diagram, "electric_heater")
    diagram.block(heater).data["capacity"] = {"invest": True, "max": "10 MW"}
    diagram = dg.connect(diagram, el_bus, heater)
    diagram = dg.connect(diagram, heater, heat_bus)
    assert api.save_diagram(scenario, diagram)[0]
    if periods != 8760:
        raw = api.load_scenario_raw(scenario)
        raw["time"] = {**raw.get("time", {}), "periods": periods}
        assert api.save_scenario_raw(scenario, raw)[0]
        assert api.apply_consumptions(scenario, spec) == []  # series cut to the horizon
    api.set_unconstrained(root, "actual", on=True)  # Restricciones needs an explicit choice
    return root, scenario
