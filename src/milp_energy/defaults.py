"""Default values of every UI step, in one place (the UI and the templates read them from here).

With these defaults a user can go Proyecto -> Entradas -> Escenario -> Ejecutar with one click
per step. Values are written as the user would type them (unit strings, internal-unit floats
only for fractions and rates). Stdlib-only module: no imports from the rest of the package.
"""

from __future__ import annotations

from typing import Any, Final

# --- Indicadores -------------------------------------------------------------------------------

#: Renewable fraction of the electricity bought from the grid, used by K-REN in every scenario
#: (the 2050 ones too: the grid is held constant). It does not change the emission factor.
GRID_RENEWABLE_SHARE: Final = 0.503
#: Source of the figure (value given by the user, with Red Eléctrica as reference).
GRID_RENEWABLE_SOURCE: Final = "Red Eléctrica"

# --- Cubierta ----------------------------------------------------------------------------------

#: PV installed per square metre of roof used (kWp/m²) and share of the roof that can be used
#: (P-ROOF). Source: assumptions of the Gorbeialdea example.
ROOF_PV_DENSITY_KWP_PER_M2: Final = 0.2
ROOF_PV_USABLE_SHARE: Final = 0.5

# --- Paso 1: Proyecto --------------------------------------------------------------------------

PROJECT_NAME: Final = "mi_proyecto"
#: Template used when creating a project or a scenario from the UI (see scenarios.templates).
PROJECT_TEMPLATE: Final = "community"
PROJECT_CATALOG: Final = "default"
SCENARIO_NAME: Final = "base"
#: Economic life of a new project in years (P-ANN-PRJ).
PROJECT_LIFETIME: Final = 25.0

# --- Paso 2: Entradas --------------------------------------------------------------------------

#: Options of the CSV/Excel importer (Entradas > Series temporales).
IMPORT_OPTIONS: Final[dict[str, Any]] = {
    "sep": ",",
    "decimal": ".",
    "sheet": "",
    "timezone": "Europe/Madrid",
    "fill": "none",
    "periods": 8760,
    "target": "base",
}

#: Series roles the Entradas step needs: role -> (label, column prefix, column suffix).
#: A table satisfies a role when some column starts with the prefix and ends with the suffix.
REQUIRED_SERIES: Final[dict[str, tuple[str, str, str]]] = {
    "demand": ("una demanda (demand_*)", "demand_", ""),
    "resource": ("un recurso renovable (*_cf)", "", "_cf"),
    "price": ("un precio (price_*)", "price_", ""),
}

#: Discount rate used to show annualised costs in the catalogue table (%).
CATALOG_DISCOUNT_RATE_PCT: Final = 5.0

# --- Paso 3: Escenario (General) -------------------------------------------------------------

TIME: Final[dict[str, Any]] = {
    "year": 2025,
    "periods": 8760,
    "timestep": "1 h",
    "timezone": "Europe/Madrid",
}
ECONOMICS: Final[dict[str, Any]] = {"discount_rate": 0.05, "co2_price": "80 EUR/t"}
CONSTRAINTS: Final[dict[str, Any]] = {"co2_cap": None}
SOLVER: Final[dict[str, Any]] = {
    "name": "highs",
    "mip_gap": 0.01,
    "time_limit": "600 s",
    "threads": 0,
}
#: Defaults of the solver options that templates do not write explicitly.
SOLVER_FORM: Final[dict[str, Any]] = {
    "warm_start": True,
    "slack_enabled": False,
    "auto_retry": True,
}

# --- Paso 3: Escenario (Diagrama) ------------------------------------------------------------

#: Initial values (unit strings) for fields of a component created without a preset.
NEW_COMPONENT_VALUES: Final[dict[str, Any]] = {
    "price": "0 EUR/MWh",
    "emission_factor": "0 t/MWh",
    "profile": 0.0,
}

#: Blocks the diagram editor can create: preset -> label, palette group, base id and the
#: component (or bus) it starts from. Bus fields are filled by connecting the block.
BLOCK_PRESETS: Final[dict[str, dict[str, Any]]] = {
    # Consumos
    "demand_el": {
        "label": "Consumo eléctrico",
        "group": "Consumo",
        "id": "demanda_elec",
        "component": {"type": "demand", "profile": "ts:demand_el"},
    },
    "demand_heat": {
        "label": "Consumo térmico",
        "group": "Consumo",
        "id": "demanda_calor",
        "component": {"type": "demand", "profile": "ts:demand_heat"},
    },
    "demand_cold": {
        "label": "Consumo de frío",
        "group": "Consumo",
        "id": "demanda_frio",
        "component": {"type": "demand", "profile": "ts:demand_cold"},
    },
    "grid_export": {
        "label": "Venta a red",
        "group": "Consumo",
        "id": "venta_red",
        "component": {"type": "grid_export", "price": "ts:price_export", "max_power": "1 MW"},
    },
    # Generación infinita / suministro de red
    "grid_el": {
        "label": "Red eléctrica",
        "group": "Suministro de red",
        "id": "red_elec",
        "component": {
            "type": "grid_import",
            "price": "ts:price_import",
            "emission_factor": "ts:ef_grid",
            "max_power": "1 MW",
        },
    },
    "grid_gas": {
        "label": "Red de gas natural",
        "group": "Suministro de red",
        "id": "red_gas",
        "component": {
            "type": "commodity",
            "price": "45 EUR/MWh",
            "emission_factor": "0.202 t/MWh",
        },
    },
    # Generación local
    "pv": {
        "label": "Fotovoltaica",
        "group": "Generación local",
        "id": "pv",
        "component": {
            "type": "renewable",
            "technology": "pv_rooftop",
            "profile": "ts:pv_cf",
            "capacity": {"invest": True, "max": "500 kW"},
        },
    },
    "wind": {
        "label": "Eólica",
        "group": "Generación local",
        "id": "eolica",
        "component": {
            "type": "renewable",
            "technology": "wind_small",
            "profile": "ts:wind_cf",
            "capacity": {"invest": True, "max": "500 kW"},
        },
    },
    "heat_pump": {
        "label": "Bomba de calor",
        "group": "Generación local",
        "id": "heatpump",
        "component": {
            "type": "heat_pump",
            "technology": "heat_pump_air_water",
            "capacity": {"invest": True, "max": "1 MW"},
        },
    },
    "boiler": {
        "label": "Caldera de gas",
        "group": "Generación local",
        "id": "caldera_gas",
        "component": {
            "type": "boiler",
            "technology": "gas_boiler",
            "capacity": {"existing": "1 MW"},
        },
    },
    "electric_heater": {
        "label": "Resistencia eléctrica",
        "group": "Generación local",
        "id": "resistencia",
        "component": {
            "type": "electric_heater",
            "technology": "electric_heater",
            "capacity": {"invest": True, "max": "1 MW"},
        },
    },
    "chiller": {
        "label": "Enfriadora",
        "group": "Generación local",
        "id": "enfriadora",
        "component": {
            "type": "chiller",
            "technology": "chiller_air",
            "capacity": {"invest": True, "max": "1 MW"},
        },
    },
    "chp": {
        "label": "Cogeneración",
        "group": "Generación local",
        "id": "cogeneracion",
        "component": {
            "type": "chp",
            "technology": "chp_gas_engine",
            "capacity": {"invest": True, "max": "1 MW"},
        },
    },
    # Almacenamiento
    "battery": {
        "label": "Batería",
        "group": "Almacenamiento",
        "id": "bateria",
        "component": {
            "type": "storage",
            "technology": "li_ion",
            "capacity": {"invest": True, "max_energy": "1 MWh"},
        },
    },
    "heat_storage": {
        "label": "Depósito térmico",
        "group": "Almacenamiento",
        "id": "deposito_calor",
        "component": {
            "type": "storage",
            "technology": "water_tank_heat",
            "capacity": {"invest": True, "max_energy": "5 MWh"},
        },
    },
    # Buses
    "bus_el": {
        "label": "Bus eléctrico",
        "group": "Bus",
        "id": "bus_elec",
        "bus": {"carrier": "electricity"},
    },
    "bus_heat": {
        "label": "Bus térmico",
        "group": "Bus",
        "id": "bus_calor",
        "bus": {"carrier": "heat_lt"},
    },
    "bus_cold": {
        "label": "Bus de frío",
        "group": "Bus",
        "id": "bus_frio",
        "bus": {"carrier": "cold"},
    },
    "bus_gas": {
        "label": "Bus de gas",
        "group": "Bus",
        "id": "bus_gas",
        "bus": {"carrier": "natural_gas"},
    },
}
