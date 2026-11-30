"""Project templates with synthetic data (``milp-energy init --template``).

The series are synthetic but plausible for a Mediterranean climate: they serve to try the tool
and as benchmarks, not as real data. Every column states its source as "synthetic".
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import pandas as pd
import yaml

from milp_energy import defaults
from milp_energy.domain import ColumnMeta, TimeSeriesMeta, TimeSeriesTable

Template = Literal["community", "building", "district"]
TEMPLATES: tuple[Template, ...] = ("community", "building", "district")
TIMESERIES_FILE = "timeseries/base.parquet"
DATA_DIR = Path(__file__).parent / "data"
COOLING_PROFILE = "refrigeracion"
SOURCE = "synthetic (milp_energy.scenarios.templates, seed {seed})"

SERIES_UNITS = {
    "price_import": "EUR/MWh",
    "price_export": "EUR/MWh",
    "ef_grid": "t/MWh",
    "pv_cf": "-",
    "t_ambient": "degC",
    "demand_el": "MW",
    "demand_heat": "MW",
    "demand_cold": "MW",
}
#: The community template splits the electric demand into residential and services.
COMMUNITY_SERIES_UNITS = {
    "price_import": "EUR/MWh",
    "price_export": "EUR/MWh",
    "ef_grid": "t/MWh",
    "pv_cf": "-",
    "t_ambient": "degC",
    "demand_el_res": "MW",
    "demand_el_serv": "MW",
    "demand_heat": "MW",
}

#: Demand scale (MW per unit of the normalised profiles).
_SCALE = {"building": 0.03, "district": 1.0, "community": 0.1}


def synthetic_timeseries(
    template: Template, *, periods: int = 8760, seed: int = 42
) -> TimeSeriesTable:
    """Hourly series for one year in internal units (deterministic for a given seed)."""
    rng = np.random.default_rng(seed)
    h = np.arange(periods)
    day = h // 24
    hod = h % 24
    weekday = (day % 7) < 5
    winter = np.cos(2 * np.pi * (day - 15) / 365)  # +1 mid-January, -1 mid-July

    t_ambient = (
        15.0
        - 9.0 * winter
        + 5.0 * np.sin(2 * np.pi * (hod - 9) / 24)
        + rng.normal(0.0, 1.5, periods)
    )

    sunrise = 7.0 + 1.5 * winter
    sunset = 19.0 - 1.5 * winter
    daylight = np.clip((hod + 0.5 - sunrise) / (sunset - sunrise), 0.0, 1.0)
    clouds = np.repeat(rng.uniform(0.45, 1.0, periods // 24 + 1), 24)[:periods]
    pv_cf = np.clip(0.85 * (1 - 0.3 * winter) * np.sin(np.pi * daylight) * clouds, 0.0, 1.0)

    activity = np.where(weekday, 1.0, 0.75) * (
        0.6 + 0.4 * np.exp(-(((hod - 13) / 4.0) ** 2)) + 0.3 * np.exp(-(((hod - 20) / 2.0) ** 2))
    )
    heating = np.clip(17.0 - t_ambient, 0.0, None)
    morning_evening = 1.0 + 0.3 * np.exp(-(((hod - 7) / 2.0) ** 2))
    scale = _SCALE[template]
    demand_el = scale * (0.9 * activity + 0.1)
    demand_heat = scale * (0.35 + 0.17 * heating * morning_evening)
    demand_cold = scale * np.clip(0.12 * (t_ambient - 23.0), 0.0, 1.5)

    wholesale = (
        55.0
        + 20.0 * winter
        + 35.0 * np.exp(-(((hod - 20) / 2.5) ** 2))
        - 35.0 * pv_cf
        + rng.normal(0.0, 6.0, periods)
    )
    price_import = np.clip(wholesale, 0.0, None) + 60.0  # energy + network charges and taxes
    price_export = np.clip(wholesale, 0.0, None)
    ef_grid = np.clip(0.22 + 0.05 * winter - 0.15 * pv_cf, 0.05, 0.4)

    units = SERIES_UNITS
    columns: dict[str, Any] = {
        "demand_el": demand_el,
        "demand_heat": demand_heat,
        "demand_cold": demand_cold,
    }
    if template == "community":
        # Residential: morning and evening peaks, every day; services: daytime, weekdays.
        residential = (
            0.45
            + 0.35 * np.exp(-(((hod - 8) / 1.5) ** 2))
            + 0.8 * np.exp(-(((hod - 21) / 2.5) ** 2))
        )
        services = np.where(weekday, 1.0, 0.4) * (0.25 + 0.75 * np.exp(-(((hod - 13) / 3.5) ** 2)))
        columns = {
            "demand_el_res": 2.0 * scale * residential,
            "demand_el_serv": 2.5 * scale * services,
            "demand_heat": demand_heat,
        }
        units = COMMUNITY_SERIES_UNITS
    data = pd.DataFrame(
        {
            "price_import": price_import,
            "price_export": price_export,
            "ef_grid": ef_grid,
            "pv_cf": pv_cf,
            "t_ambient": t_ambient,
            **columns,
        }
    )
    source = SOURCE.format(seed=seed)
    meta = TimeSeriesMeta(
        columns={
            name: ColumnMeta(unit_internal=unit, unit_source=unit, source=source)
            for name, unit in units.items()
        },
        notes=["synthetic data generated for the project template"],
    )
    return TimeSeriesTable(data=data, meta=meta)


def template_scenario(template: Template, *, name: str = "base") -> dict[str, Any]:
    """Scenario YAML content (strict units) for a template."""
    common: dict[str, Any] = {
        "schema_version": 1,
        "name": name,
        "catalog": defaults.PROJECT_CATALOG,
        "time": dict(defaults.TIME),
        "economics": dict(defaults.ECONOMICS),
        "constraints": dict(defaults.CONSTRAINTS),
        "solver": dict(defaults.SOLVER),
        "timeseries": TIMESERIES_FILE,
    }
    if template == "community":
        return {
            **common,
            "description": "Comunidad energética sintética: viviendas y servicios con FV, "
            "batería, bomba de calor y caldera de gas de respaldo",
            "scale": "district",
            "buses": [
                {"id": "bus_elec_res", "carrier": "electricity"},
                {"id": "bus_elec_serv", "carrier": "electricity"},
                {"id": "bus_calor", "carrier": "heat_lt"},
                {"id": "bus_gas", "carrier": "natural_gas"},
            ],
            "components": community_components(),
        }
    if template == "building":
        return {
            **common,
            "description": "Edificio terciario sintético: FV, bomba de calor, batería y caldera",
            "scale": "building",
            "buses": [
                {"id": "el", "carrier": "electricity"},
                {"id": "heat", "carrier": "heat_lt"},
                {"id": "gas", "carrier": "natural_gas"},
            ],
            "components": [
                _grid_import("150 kW"),
                _grid_export("150 kW"),
                _gas(),
                _pv("10 kW", "120 kW"),
                {
                    "id": "hp",
                    "type": "heat_pump",
                    "input": "el",
                    "output": "heat",
                    "technology": "heat_pump_air_water",
                    "capacity": {"invest": True, "max": "100 kW"},
                },
                {
                    "id": "boiler",
                    "type": "boiler",
                    "input": "gas",
                    "output": "heat",
                    "technology": "gas_boiler",
                    "capacity": {"existing": "150 kW"},
                },
                {
                    "id": "battery",
                    "type": "storage",
                    "bus": "el",
                    "technology": "li_ion",
                    "capacity": {"invest": True, "max_energy": "200 kWh"},
                },
                _demand("demand_el", "el"),
                _demand("demand_heat", "heat"),
            ],
        }
    return {
        **common,
        "description": "Distrito sintético: FV, bomba de calor, enfriadora y almacenes",
        "scale": "district",
        "buses": [
            {"id": "el", "carrier": "electricity"},
            {"id": "heat", "carrier": "heat_lt"},
            {"id": "cold", "carrier": "cold"},
            {"id": "gas", "carrier": "natural_gas"},
        ],
        "components": [
            _grid_import("5 MW"),
            _grid_export("5 MW"),
            _gas(),
            _pv("200 kW", "3 MW"),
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
                "capacity": {"existing": "5 MW"},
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
            _demand("demand_el", "el"),
            _demand("demand_heat", "heat"),
            _demand("demand_cold", "cold"),
        ],
    }


def community_components() -> list[dict[str, Any]]:
    """Components of the default (community) scenario."""
    grid = {"type": "grid_import", "price": "ts:price_import", "emission_factor": "ts:ef_grid"}
    return [
        {"id": "red_elec_res", **grid, "bus": "bus_elec_res", "max_power": "1 MW"},
        {"id": "red_elec_serv", **grid, "bus": "bus_elec_serv", "max_power": "1 MW"},
        {
            "id": "red_gas",
            "type": "commodity",
            "bus": "bus_gas",
            "price": "45 EUR/MWh",
            "emission_factor": "0.202 t/MWh",
        },
        {
            "id": "pv_individual",
            "type": "renewable",
            "bus": "bus_elec_res",
            "technology": "pv_rooftop",
            "profile": "ts:pv_cf",
            "capacity": {"invest": True, "max": "300 kW"},
        },
        {
            "id": "pv_comunal",
            "type": "renewable",
            "bus": "bus_elec_serv",
            "technology": "pv_ground",
            "profile": "ts:pv_cf",
            "capacity": {"invest": True, "max": "500 kW"},
        },
        {
            "id": "heatpump",
            "type": "heat_pump",
            "input": "bus_elec_res",
            "output": "bus_calor",
            "technology": "heat_pump_air_water",
            "capacity": {"invest": True, "max": "1 MW"},
        },
        {
            "id": "caldera_gas",
            "type": "boiler",
            "input": "bus_gas",
            "output": "bus_calor",
            "technology": "gas_boiler",
            "capacity": {"existing": "1 MW"},
        },
        {
            "id": "bateria",
            "type": "storage",
            "bus": "bus_elec_res",
            "technology": "li_ion",
            "capacity": {"invest": True, "max_energy": "1 MWh"},
        },
        _demand("demand_el_res", "bus_elec_res", "demanda_elec_res"),
        _demand("demand_el_serv", "bus_elec_serv", "demanda_elec_serv"),
        _demand("demand_heat", "bus_calor", "demanda_calor"),
    ]


def _grid_import(max_power: str) -> dict[str, Any]:
    return {
        "id": "grid_import",
        "type": "grid_import",
        "bus": "el",
        "price": "ts:price_import",
        "emission_factor": "ts:ef_grid",
        "max_power": max_power,
    }


def _grid_export(max_power: str) -> dict[str, Any]:
    return {
        "id": "grid_export",
        "type": "grid_export",
        "bus": "el",
        "price": "ts:price_export",
        "max_power": max_power,
    }


def _gas() -> dict[str, Any]:
    return {
        "id": "gas_supply",
        "type": "commodity",
        "bus": "gas",
        "price": "45 EUR/MWh",
        "emission_factor": "0.202 t/MWh",
    }


def _pv(existing: str, maximum: str) -> dict[str, Any]:
    return {
        "id": "pv",
        "type": "renewable",
        "bus": "el",
        "technology": "pv_rooftop",
        "profile": "ts:pv_cf",
        "capacity": {"existing": existing, "invest": True, "max": maximum},
    }


def _demand(column: str, bus: str, component_id: str | None = None) -> dict[str, Any]:
    return {"id": component_id or column, "type": "demand", "bus": bus, "profile": f"ts:{column}"}


def default_profiles(*, seed: int = 42) -> dict[str, npt.NDArray[np.float64]]:
    """Normalised hourly profiles (8760 values summing to 1) for the project library.

    The ``SECTOR_USE`` curves shipped in ``data/consumption_profiles.parquet`` plus a synthetic
    cooling curve (district template, ``seed``), as there is no measured one yet.
    """
    table = pd.read_parquet(DATA_DIR / "consumption_profiles.parquet")
    shapes = {str(name): table[name].to_numpy(dtype=np.float64) for name in table.columns}
    cooling = synthetic_timeseries("district", seed=seed).data["demand_cold"].to_numpy()
    shapes[COOLING_PROFILE] = np.asarray(cooling, dtype=np.float64)
    return {name: v / float(np.sum(v)) for name, v in shapes.items()}


def default_profile_sources() -> dict[str, str]:
    """Profile name -> origin of the data of every profile of :func:`default_profiles`."""
    text = (DATA_DIR / "consumption_profiles.yaml").read_text(encoding="utf-8")
    sources = {str(k): str(v) for k, v in yaml.safe_load(text).items()}
    sources[COOLING_PROFILE] = "sintético (plantilla district, semilla 42): sin curva medida"
    return sources
