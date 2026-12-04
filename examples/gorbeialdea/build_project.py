"""Build the example project «Gorbeialdea» with ``milp_energy.api``.

Usage (from the repository root)::

    uv run python examples/gorbeialdea/build_project.py --base projects [--run]

Values come from ``supuestos.yaml`` and the series from ``datos/``. The project folder
``<base>/gorbeialdea`` must not exist.
"""

from __future__ import annotations

import argparse
import logging
import math
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from milp_energy import api
from milp_energy.scenarios import consumptions as cs
from milp_energy.scenarios import diagram as dg

log = logging.getLogger("gorbeialdea")

HERE = Path(__file__).resolve().parent
SCENARIOS = ("actual", "r1", "r2", "r3", "r4")
SECTOR_NAMES = {"domestico": "Doméstico", "servicios": "Servicios", "industria": "Industria"}
BUILDINGS = ("domestico", "servicios")
TRANSPORT_NAMES = {"ligero": "Ligero", "pesado": "Pesado"}


def load_assumptions() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((HERE / "supuestos.yaml").read_text(encoding="utf-8"))
    return data


# --- series ----------------------------------------------------------------------------------


def series_csv(a: dict[str, Any]) -> bytes:
    """Supply-side series of every scenario, as a CSV the app can import."""
    s = a["series"]

    def read(key: str, *, header: bool = False) -> np.ndarray:
        path = HERE / "datos" / s[key]["fichero"]
        values: np.ndarray = np.loadtxt(path, skiprows=int(header), encoding="utf-8-sig")
        return values

    wind = read("eolica", header=True)
    columns = {
        "price_import [EUR/kWh]": read("precio_compra"),
        "price_export [EUR/kWh]": read("precio_venta"),
        "ef_grid [t/MWh]": np.full(len(wind), s["factor_emision_red"]),
        "pv_cf [-]": read("fv", header=True),
        "wind_cf [-]": wind,
        "wind_small_cf [-]": wind * s["factor_minieolica"],
    }
    frame = pd.DataFrame(columns)
    frame.index.name = "hour"
    return frame.to_csv().encode("utf-8")


# --- consumptions ------------------------------------------------------------------------------

#: Name and profile suffix of each heat use (``reparto_calor``).
USES = {"calefaccion": "Calefacción", "acs": "ACS", "proceso": "Calor de proceso"}


def _round(mwh: float) -> str:
    return f"{round(mwh, 6)} MWh"


def _consumption(
    name: str, carrier: str, mwh: float, profile: str, circuit: str | None = None
) -> dict[str, Any]:
    """One consumption; ``mwh`` is the annual energy of ONE unit of its entity."""
    data = {
        "id": api.slug(name),
        "name": name,
        "carrier": carrier,
        "annual": _round(mwh),
        "profile": profile,
    }
    if circuit is not None:
        data["circuit"] = circuit
    return data


def profile(curves: str, use: str) -> str:
    """Profile of a use (``electricidad``, ``calefaccion``, ``acs``) for the curves of a type."""
    return "industria" if curves == "industria" else f"{curves}_{use}"


def building_types(a: dict[str, Any], sector: str) -> dict[str, dict[str, Any]]:
    return {k: t for k, t in a["tipos_edificio"].items() if t["sector"] == sector}


def type_shares(a: dict[str, Any], sector: str) -> dict[str, float]:
    """Share of each building type of a sector in its demand: by m² of roof (SUPUESTO)."""
    types = building_types(a, sector)
    total = sum(float(t["cubierta_m2"]) for t in types.values())
    return {k: float(t["cubierta_m2"]) / total for k, t in types.items()}


def _type_entity(key: str, t: dict[str, Any], consumptions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": key,
        "name": t["nombre"],
        "sector": t["sector"],
        "building_type": key,
        "units": int(t["edificios"]),
        "roof_area_m2": f"{t['cubierta_m2']} m**2",
        "consumptions": consumptions,
    }


def _transport_entity(cell: str, consumptions: list[dict[str, Any]]) -> dict[str, Any]:
    name = TRANSPORT_NAMES[cell]
    return {
        "id": api.slug(name),
        "name": name,
        "sector": "transporte",
        "units": 1,
        "consumptions": consumptions,
    }


def _heat_uses(a: dict[str, Any], sector: str, fuel: str) -> dict[str, float]:
    """Share of each heat use of a fuel; wood heat is space heating only."""
    shares: dict[str, float] = a["demanda_actual"]["reparto_calor"][sector]
    return {"calefaccion": 1.0} if fuel == "lena" else shares


def allot_buildings(n: int, energy: Mapping[str, float]) -> dict[str, int]:
    """Share ``n`` buildings among fuels in proportion to their heat (largest remainder).

    SUPUESTO while there is no data of buildings per fuel; a fuel left without buildings is
    dropped from the type.
    """
    total = sum(energy.values())
    quota = {k: n * v / total for k, v in energy.items()}
    units = {k: int(q) for k, q in quota.items()}
    spare = n - sum(units.values())
    for key in sorted(quota, key=lambda k: quota[k] - units[k], reverse=True)[:spare]:
        units[key] += 1
    return {k: u for k, u in units.items() if u > 0}


def current_consumptions(a: dict[str, Any]) -> dict[str, Any]:
    """Today: one entity per building type, split into one subtype per heating fuel (all the
    buildings of a type use the same heat), and transport."""
    d = a["demanda_actual"]
    entities = []
    for sector in SECTOR_NAMES:
        fuels: dict[str, float] = d["calor"][sector]
        uses: dict[str, float] = {}
        for fuel, mwh in fuels.items():
            for use, part in _heat_uses(a, sector, fuel).items():
                uses[use] = uses.get(use, 0.0) + mwh * part
        for key, share in type_shares(a, sector).items():
            t = a["tipos_edificio"][key]
            n = int(t["edificios"])
            el = d["electricidad"][sector] * share / n
            items = [
                _consumption(
                    "Electricidad", "electricity", el, profile(t["curvas"], "electricidad")
                )
            ]
            for use, mwh in uses.items():
                curve = profile(t["curvas"], use)
                items.append(_consumption(USES[use], "heat_lt", mwh * share / n, curve))
            entity = _type_entity(key, t, items)
            entity["subtypes"] = [
                {
                    "id": api.slug(a["suministros"][fuel]["nombre"]),
                    "name": a["suministros"][fuel]["nombre"],
                    "units": units,
                    "heating": a["calderas_existentes"][fuel]["tecnologia"],
                    "fuel_bus": f"bus_{fuel}",
                }
                for fuel, units in allot_buildings(n, fuels).items()
            ]
            entities.append(entity)
    for cell in TRANSPORT_NAMES:
        items = []
        for t in d["transporte"].values():
            if t["celda"] != cell:
                continue
            fuel_name = a["suministros"][t["combustible"]]["nombre"]
            items.append(_consumption(fuel_name, "natural_gas", t["MWh"], t["perfil"], fuel_name))
        entities.append(_transport_entity(cell, items))
    return {"entities": entities}


def future_consumptions(a: dict[str, Any], sid: str) -> dict[str, Any]:
    """2050: one entity per building type (one heat bus each) and transport split into
    electricity and fuel."""
    d = a["demanda_actual"]
    sc = a["escenarios_2050"][sid]
    entities = []
    for sector in SECTOR_NAMES:
        building = sector in BUILDINGS
        f_el = 1.0 - (sc.get("reduccion_electricidad_edificios", 0.0) if building else 0.0)
        f_heat = 1.0 - (sc.get("reduccion_calor_edificios", 0.0) if building else 0.0)
        fuels = d["calor"][sector]
        regular = sum(v for k, v in fuels.items() if k != "lena")
        wood = fuels.get("lena", 0.0)  # wood heat is space heating only
        for key, share in type_shares(a, sector).items():
            t = a["tipos_edificio"][key]
            n = int(t["edificios"])
            el = d["electricidad"][sector] * f_el * share / n
            items = [
                _consumption(
                    "Electricidad", "electricity", el, profile(t["curvas"], "electricidad")
                )
            ]
            for use, part in d["reparto_calor"][sector].items():
                extra = wood if use == "calefaccion" else 0.0
                mwh = (regular * part + extra) * f_heat * share / n
                items.append(_consumption(USES[use], "heat_lt", mwh, profile(t["curvas"], use)))
            entities.append(_type_entity(key, t, items))
    for cell in TRANSPORT_NAMES:
        group = [t for t in d["transporte"].values() if t["celda"] == cell]
        activity = sum(t["MWh"] for t in group)
        share = sc["cuota_electrica"][cell]
        ratio = a["transporte_2050"]["consumo_electrico_relativo"][cell]
        curve = group[0]["perfil"]
        items = [_consumption("Electricidad", "electricity", activity * share * ratio, curve)]
        if share < 1.0:
            fuel = activity * (1.0 - share)
            items.append(_consumption("Combustible", "natural_gas", fuel, curve))
        entities.append(_transport_entity(cell, items))
    return {"entities": entities}


# --- design ------------------------------------------------------------------------------------


def split_limit(total_mw: float, peaks: Mapping[str, float]) -> dict[str, float]:
    """Share a sector limit among its cells in proportion to their heat peak (same sum)."""
    keys = list(peaks)
    weight = sum(peaks.values())
    out: dict[str, float] = {}
    for key in keys[:-1]:
        out[key] = round(total_mw * peaks[key] / weight, 6)
    out[keys[-1]] = round(total_mw - sum(out.values()), 6)
    return out


def _mw(text: str) -> float:
    value, unit = str(text).split()
    if unit != "MW":
        raise ValueError(f"expected a limit in MW, got '{text}'")
    return float(value)


class Design:
    """Small wrapper over the diagram edits of one scenario."""

    def __init__(self, scenario: Path, a: dict[str, Any]) -> None:
        self.scenario = scenario
        own = a.get("maximos_por_escenario", {}).get(scenario.stem, {})
        self.a = {**a, "maximos": {**a["maximos"], **own}}
        self.d = api.load_diagram(scenario)
        self.spec = api.load_consumptions(scenario)
        raw = api.load_scenario_raw(scenario)
        self.series = api.load_timeseries_file(scenario.parent.parent / raw["timeseries"]).data

    # -- cells --

    def cells(self, sector: str) -> list[str]:
        return [e.id for e in self.spec.entities if str(e.sector) == sector]

    def demand_bus(self, entity_id: str, consumption_id: str) -> str:
        entity = self.spec.entity(entity_id)
        assert entity is not None
        consumption = next(c for c in entity.consumptions if c.id == consumption_id)
        return str(self.d.block(cs.demand_id(entity, consumption)).data["bus"])

    def heat_bus(self, entity_id: str) -> str:
        """The one heat bus of a cell (2050 scenarios)."""
        entity = self.spec.entity(entity_id)
        assert entity is not None
        heat = [c for c in entity.consumptions if str(c.carrier) == "heat_lt"]
        return self.demand_bus(entity_id, heat[0].id)

    def heat_peak(self, entity_id: str, circuit: str | None = None) -> float:
        """Hourly peak (MW) of the heat demands of a cell, or of one of its circuits."""
        entity = self.spec.entity(entity_id)
        assert entity is not None
        columns = [
            cs.demand_id(entity, c)
            for c in entity.consumptions
            if str(c.carrier) == "heat_lt" and (circuit is None or c.circuit == circuit)
        ]
        return float(self.series[columns].sum(axis=1).max())

    def sector_limits(self, sector: str, maximum: str) -> dict[str, float]:
        """A limit of ``maximos`` per sector, shared among its cells (:func:`split_limit`)."""
        peaks = {e: self.heat_peak(e) for e in self.cells(sector)}
        return split_limit(_mw(self.a["maximos"][maximum]), peaks)

    # -- blocks --

    def _add(
        self, preset: str, block_id: str, data: dict[str, Any], entity: str | None = None
    ) -> None:
        self.d, new = dg.add_block(self.d, preset)
        tag = {} if entity is None else {"entity": entity}
        self.d = dg.update_block(self.d, new, {**data, **tag, "id": block_id})

    def _link(self, source: str, target: str) -> None:
        self.d = dg.connect(self.d, source, target)

    def bus(self, bus_id: str, label: str) -> str:
        """A fuel bus (carrier ``natural_gas``, the only fuel vector of the app)."""
        self._add("bus_gas", bus_id, {"carrier": "natural_gas"})
        self.d.labels[bus_id] = label
        return bus_id

    def merge(self, buses: list[str], label: str) -> str:
        group = buses[0]
        for other in buses[1:]:
            self.d.labels.pop(group, None)
            self.d.labels.pop(other, None)
            self.d, group = dg.merge_buses(self.d, other, group)
        self.d.labels[group] = label
        return group

    def heat_network(self, entity_ids: list[str], label: str) -> str:
        """Join the heat buses of several cells into a common heat network."""
        self.d, group = api.connect_heat_network(self.scenario, self.d, entity_ids, label)
        return group

    def grid(self, bus: str, *, export: bool) -> None:
        limit = self.a["maximos"]["red"]
        buy = {"price": "ts:price_import", "emission_factor": "ts:ef_grid", "max_power": limit}
        self._add("grid_el", "red_compra", buy)
        self._link("red_compra", bus)
        if export:
            self._add(
                "grid_export",
                "red_venta",
                {
                    "price": "ts:price_export",
                    "max_power": self.a["maximos"].get("venta", limit),
                },
            )
            self._link(bus, "red_venta")

    def fuel(self, block_id: str, fuel: str, bus: str) -> None:
        s = self.a["suministros"][fuel]
        data = {
            "description": s["nombre"],
            "price": f"{s['precio']} EUR/MWh",
            "emission_factor": f"{s['emisiones']} t/MWh",
        }
        if "potencia_max" in s:
            data["max_power"] = s["potencia_max"]
        self._add("grid_gas", block_id, data)
        self._link(block_id, bus)

    def renewable(self, block_id: str, tech: str, profile: str, maximum: str, bus: str) -> None:
        data = {
            "technology": tech,
            "profile": f"ts:{profile}",
            "capacity": {"invest": True, "max": self.a["maximos"][maximum]},
        }
        self._add("pv", block_id, data)
        self._link(block_id, bus)

    def roof_pv(self, entity_id: str, bus: str) -> None:
        """Roof PV of a cell, limited by its roof area (P-ROOF)."""
        self.d, new = api.add_cell_block(self.scenario, self.d, entity_id, "pv", {"bus": bus})
        data = dict(self.d.block(new).data)
        self.d = dg.update_block(self.d, new, {**data, "id": f"fv_cubierta_{entity_id}"})

    def converter(
        self,
        preset: str,
        block_id: str,
        tech: str,
        source: str,
        target: str,
        *,
        entity: str | None = None,
        **data: Any,
    ) -> None:
        self._add(preset, block_id, {"technology": tech, **data}, entity)
        self._link(source, block_id)
        self._link(block_id, target)

    def invest(self, maximum: str | float) -> dict[str, Any]:
        """Investment up to a key of ``maximos`` or a number of MW."""
        limit = f"{maximum} MW" if isinstance(maximum, float) else self.a["maximos"][maximum]
        return {"invest": True, "max": limit}

    def heat_pump(
        self,
        block_id: str,
        el: str,
        heat: str,
        maximum: str | float,
        *,
        industrial: bool = False,
        entity: str | None = None,
    ) -> None:
        self.converter(
            "heat_pump",
            block_id,
            "hp_industrial" if industrial else "heat_pump_air_water",
            el,
            heat,
            entity=entity,
            cop=self.a["cop"]["industria" if industrial else "edificios"],
            capacity=self.invest(maximum),
        )

    def new_boiler(
        self,
        block_id: str,
        tech: str,
        fuel_bus: str,
        heat: str,
        maximum: str | float,
        *,
        entity: str | None = None,
    ) -> None:
        capacity = self.invest(maximum)
        self.converter("boiler", block_id, tech, fuel_bus, heat, entity=entity, capacity=capacity)

    def existing_boiler(
        self, block_id: str, fuel: str, fuel_bus: str, heat: str, mw: float, *, entity: str
    ) -> None:
        tech = self.a["calderas_existentes"][fuel]["tecnologia"]
        capacity = {"existing": f"{mw:.3f} MW"}
        self.converter("boiler", block_id, tech, fuel_bus, heat, entity=entity, capacity=capacity)

    def biogas(self, el: str, heat: str) -> None:
        """Local biogas: a fuel limited in power, burnt in a boiler or a CHP unit (common)."""
        bus = self.bus("bus_biogas", "Biogás")
        self.fuel("suministro_biogas", "biogas", bus)
        self.new_boiler("caldera_biogas", "biogas_boiler", bus, heat, "caldera")
        block = "cogeneracion_biogas"
        data = {"technology": "chp_gas_engine", "capacity": self.invest("cogeneracion")}
        self._add("chp", block, data)
        self._link(bus, block)
        self._link(block, el)
        self._link(block, heat)

    def storage(self, block_id: str, tech: str, bus: str, maximum: str, **extra: str) -> None:
        capacity = {"invest": True, "max_energy": self.a["maximos"][maximum], **extra}
        self._add("battery", block_id, {"technology": tech, "capacity": capacity})
        self._link(bus, block_id)

    def save(self) -> None:
        report = api.diagram_report(self.scenario, self.d)
        if not report.ok:
            raise RuntimeError(f"{self.scenario.stem}: incomplete diagram: {report.messages()}")
        saved, validation = api.save_diagram(self.scenario, self.d)
        if not saved or validation.errors:
            raise RuntimeError(f"{self.scenario.stem}: {validation.errors}")


def _fuel_keys(a: dict[str, Any]) -> dict[str, str]:
    """Fuel name (the circuit of a consumption) -> key of ``suministros``."""
    return {s["nombre"]: k for k, s in a["suministros"].items()}


def _circuit_capacities(design: Design) -> dict[tuple[str, str], float]:
    """Boiler capacities {(entity, fuel): MW} of today's heat split exactly by fuel (not by
    whole buildings), for the existing boilers that R4 keeps."""
    a = design.a
    capacities: dict[tuple[str, str], float] = {}
    for sector in SECTOR_NAMES:
        fuels: dict[str, float] = a["demanda_actual"]["calor"][sector]
        for entity_id in design.cells(sector):
            entity = design.spec.entity(entity_id)
            assert entity is not None
            heat = [c for c in entity.consumptions if str(c.carrier) == "heat_lt"]
            uses = {u: k for k, u in USES.items()}
            totals: dict[str, float] = {}
            for fuel, mwh in fuels.items():
                for use, part in _heat_uses(a, sector, fuel).items():
                    totals[use] = totals.get(use, 0.0) + mwh * part
            flat = cs.flatten(design.spec).entity(entity_id)
            assert flat is not None
            series = {
                uses[c.name]: design.series[
                    [
                        cs.demand_id(flat, f)
                        for f in flat.consumptions
                        if f.profile == c.profile and str(f.carrier) == "heat_lt"
                    ]
                ].sum(axis=1)
                for c in heat
            }
            for fuel, mwh in fuels.items():
                load = sum(
                    series[use] * (mwh * part / totals[use])
                    for use, part in _heat_uses(a, sector, fuel).items()
                )
                capacities[entity_id, fuel] = _boiler_mw(a, float(load.max()))
    return capacities


def _boiler_mw(a: dict[str, Any], peak: float) -> float:
    """Peak times ``margen_calderas_existentes``, rounded up to kW."""
    return math.ceil(peak * a["margen_calderas_existentes"] * 1000) / 1000


def design_current(design: Design) -> dict[tuple[str, str], float]:
    """Today's system; returns the boiler capacities {(entity, fuel): MW} for R4.

    Each subtype has its managed existing boiler, sized to the peak of its demand times
    ``margen_calderas_existentes`` (rounded up to kW). Fuel supplies are common.
    """
    a = design.a
    design.grid(cs.COMMON_ELECTRICITY_BUS, export=False)
    keys = _fuel_keys(a)
    for fuel in dict.fromkeys(f for s in SECTOR_NAMES for f in a["demanda_actual"]["calor"][s]):
        bus = design.bus(f"bus_{fuel}", a["suministros"][fuel]["nombre"])
        design.fuel(f"suministro_{fuel}", fuel, bus)

    transport = design.cells("transporte")
    by_fuel: dict[str, list[str]] = {}
    for entity_id in transport:
        entity = design.spec.entity(entity_id)
        assert entity is not None
        for c in entity.consumptions:
            bus = design.demand_bus(entity_id, c.id)
            by_fuel.setdefault(keys[str(c.circuit)], []).append(bus)
    for fuel, buses in by_fuel.items():
        bus = design.merge(buses, a["suministros"][fuel]["nombre"])
        design.fuel(f"suministro_{fuel}", fuel, bus)
    capacities = _circuit_capacities(design)

    # With the fuel buses in the diagram, saving the consumptions again connects the managed
    # boilers and fixes their power with the margin of the assumptions.
    api.save_diagram(design.scenario, design.d)
    raw = current_consumptions(a)
    flat = cs.flatten(design.spec)
    for item in raw["entities"]:
        for subtype in item.get("subtypes", []):
            entity = flat.entity(item["id"])
            assert entity is not None
            columns = [
                cs.demand_id(entity, c)
                for c in entity.consumptions
                if c.circuit == subtype["name"] and str(c.carrier) == "heat_lt"
            ]
            peak = float(design.series[columns].sum(axis=1).max())
            subtype["existing_power"] = f"{_boiler_mw(a, peak)} MW"
    problems = api.apply_consumptions(design.scenario, raw)
    if problems:
        raise RuntimeError(f"{design.scenario.stem}: {problems}")
    design.d = api.load_diagram(design.scenario)
    return capacities


def design_future(design: Design, sid: str, existing: dict[tuple[str, str], float]) -> None:
    el = cs.COMMON_ELECTRICITY_BUS
    design.grid(el, export=True)

    # transport fuel: fossil diesel or HVO, whichever the optimiser prefers
    transport = [
        design.demand_bus(e.id, c.id)
        for e in design.spec.entities
        for c in e.consumptions
        if str(e.sector) == "transporte" and str(c.carrier) == "natural_gas"
    ]
    if transport:
        fuel_bus = design.merge(transport, "Gasóleo A / HVO")
        design.fuel("suministro_gasoleo_a", "gasoleo_a", fuel_bus)
        design.fuel("suministro_hvo", "hvo", fuel_bus)

    if sid == "r1":
        _design_r1(design, el)
    elif sid == "r2":
        _design_r2(design, el)
    elif sid == "r3":
        _design_r3(design, el)
    else:
        _design_r4(design, el, existing)


def _building_cells(design: Design) -> list[tuple[str, str]]:
    """(sector, entity id) of every building cell."""
    return [(s, e) for s in SECTOR_NAMES for e in design.cells(s)]


def _heat_pumps(design: Design, el: str, sectors: tuple[str, ...]) -> None:
    """A heat pump per cell of ``sectors``; the limit of each sector is shared by peak."""
    for sector in sectors:
        industrial = sector == "industria"
        for entity_id, limit in design.sector_limits(sector, "bomba_calor").items():
            heat = design.heat_bus(entity_id)
            design.heat_pump(
                f"bdc_{entity_id}", el, heat, limit, industrial=industrial, entity=entity_id
            )


def _biomass_boilers(design: Design, biomass: str, sectors: tuple[str, ...]) -> None:
    for sector in sectors:
        for entity_id, limit in design.sector_limits(sector, "caldera").items():
            heat = design.heat_bus(entity_id)
            block = f"caldera_biomasa_{entity_id}"
            design.new_boiler(block, "biomass_boiler", biomass, heat, limit, entity=entity_id)


def _roof_pv(design: Design, el: str) -> None:
    for _, entity_id in _building_cells(design):
        design.roof_pv(entity_id, el)


def _design_r1(design: Design, el: str) -> None:
    _roof_pv(design, el)
    design.renewable("minieolica", "wind_small", "wind_small_cf", "minieolica", el)
    biomass = design.bus("bus_biomasa", "Biomasa")
    design.fuel("suministro_biomasa", "biomasa", biomass)
    sectors = tuple(SECTOR_NAMES)
    _heat_pumps(design, el, sectors)
    _biomass_boilers(design, biomass, sectors)
    network = design.heat_network(design.cells("domestico"), "Red de calor biogás")
    design.biogas(el, network)
    design.storage("bateria", "li_ion", el, "bateria")


def _design_r2(design: Design, el: str) -> None:
    _roof_pv(design, el)
    design.renewable("fv_suelo", "pv_ground", "pv_cf", "fv_suelo", el)
    design.renewable("minieolica", "wind_small", "wind_small_cf", "minieolica", el)
    cells = design.cells("domestico") + design.cells("servicios")
    network = design.heat_network(cells, "Red de calor")
    biomass = design.bus("bus_biomasa", "Biomasa")
    design.fuel("suministro_biomasa", "biomasa", biomass)
    design.new_boiler("caldera_biomasa_central", "biomass_boiler", biomass, network, "caldera")
    design.heat_pump("bdc_red_calor", el, network, "bomba_calor")
    design.storage("deposito_red_calor", "water_tank_heat", network, "deposito")
    _biomass_boilers(design, biomass, ("industria",))
    _heat_pumps(design, el, ("industria",))
    design.storage("bateria_comunitaria", "li_ion", el, "bateria")


def _design_r3(design: Design, el: str) -> None:
    design.renewable("fv_suelo", "pv_ground", "pv_cf", "fv_suelo", el)
    design.renewable("eolica", "wind_large", "wind_cf", "eolica", el)
    _heat_pumps(design, el, tuple(SECTOR_NAMES))
    (industrial,) = design.cells("industria")
    design.converter(
        "electric_heater",
        f"resistencia_{industrial}",
        "electric_heater",
        el,
        design.heat_bus(industrial),
        entity=industrial,
        capacity=design.invest("resistencia"),
    )
    network = design.heat_network(design.cells("domestico"), "Red de calor biogás")
    design.biogas(el, network)
    design.storage("bateria_grande", "li_ion_grande", el, "bateria")


def _design_r4(design: Design, el: str, existing: dict[tuple[str, str], float]) -> None:
    a = design.a
    _roof_pv(design, el)
    _heat_pumps(design, el, tuple(SECTOR_NAMES))
    fuel_buses: dict[str, str] = {}
    for (entity_id, fuel), mw in existing.items():
        if fuel not in fuel_buses:
            fuel_buses[fuel] = design.bus(f"bus_{fuel}", a["suministros"][fuel]["nombre"])
            design.fuel(f"suministro_{fuel}", fuel, fuel_buses[fuel])
        block = f"caldera_{entity_id}_{fuel}"
        heat = design.heat_bus(entity_id)
        design.existing_boiler(block, fuel, fuel_buses[fuel], heat, mw, entity=entity_id)
    minimum = a["escenarios_2050"]["r4"]["bateria_respaldo_min"]
    design.storage("bateria_respaldo", "li_ion", el, "bateria", min_energy=minimum)


# --- project -----------------------------------------------------------------------------------


def build(base: Path) -> Path:
    """Create ``<base>/gorbeialdea`` with its five scenarios (nothing is solved)."""
    a = load_assumptions()
    p = a["proyecto"]
    folder = base / api.slug(p["nombre"])
    if folder.exists():
        raise FileExistsError(f"{folder} already exists: delete it or choose another --base")
    root = api.create_blank_project(
        base, name=p["nombre"], description=p["descripcion"], lifetime_years=p["vida_util_anios"]
    )
    for sid in SCENARIOS[1:]:
        sc = a["escenarios_2050"][sid]
        created = api.create_scenario(root, sid.upper(), sc["descripcion"])
        api.update_scenario_meta(root, created, title=sc["titulo"], description=sc["descripcion"])
    paths = {sid: api.scenario_file(root, sid) for sid in SCENARIOS}

    content = series_csv(a)
    for sid, path in paths.items():
        api.import_timeseries_upload(
            content,
            "gorbeialdea.csv",
            destination=root / "timeseries" / f"{sid}.parquet",
            source_label="REE y factores de capacidad (examples/gorbeialdea/datos)",
        )
        spec = current_consumptions(a) if sid == "actual" else future_consumptions(a, sid)
        problems = api.apply_consumptions(path, spec)
        if problems:
            raise RuntimeError(f"{sid}: {problems}")

    api.copy_default_catalog(root, list(paths.values()))
    catalog = api.load_catalog_raw(root, api.PROJECT_CATALOG)
    catalog["technologies"].update(a["catalogo"])
    errors = api.save_catalog_raw(root, api.PROJECT_CATALOG, catalog)
    if errors:
        raise RuntimeError(f"catalog: {errors}")

    existing: dict[tuple[str, str], float] = {}
    for sid, path in paths.items():
        design = Design(path, a)
        if sid == "actual":
            existing = design_current(design)
        else:
            design_future(design, sid, existing)
        design.save()

        raw = api.load_scenario_raw(path)
        eco = a["economia"]
        raw["economics"] = {
            "discount_rate": eco["tasa_descuento"],
            "co2_price": eco["co2_actual" if sid == "actual" else "co2_2050"],
        }
        raw["solver"]["time_limit"] = p["limite_tiempo"]
        minimum = None if sid == "actual" else a["escenarios_2050"][sid]["autosuficiencia_min"]
        raw["constraints"] = {"co2_cap": None}
        if minimum is not None:
            raw["constraints"]["min_self_sufficiency"] = minimum
        saved, report = api.save_scenario_raw(path, raw)
        if not saved or report.errors:
            raise RuntimeError(f"{sid}: {report.errors}")
        if minimum is None:
            api.set_unconstrained(root, sid, on=True)
    return root


def analytic_current_co2(a: dict[str, Any]) -> float:
    """t/a of today's scenario: every demand has a single supply, so no optimisation is needed."""
    d = a["demanda_actual"]
    ef = {k: v["emisiones"] for k, v in a["suministros"].items()}
    total = sum(d["electricidad"].values()) * a["series"]["factor_emision_red"]
    # every building of a type uses the same heat; its fuel is the one of its subtype
    for sector in SECTOR_NAMES:
        fuels = d["calor"][sector]
        for key, share in type_shares(a, sector).items():
            n = int(a["tipos_edificio"][key]["edificios"])
            per_building = sum(fuels.values()) * share / n
            for fuel, units in allot_buildings(n, fuels).items():
                efficiency = a["calderas_existentes"][fuel]["rendimiento"]
                total += per_building * units / efficiency * ef[fuel]
    total += sum(t["MWh"] * ef[t["combustible"]] for t in d["transporte"].values())
    return float(total)


def run(root: Path) -> None:
    """Solve the five scenarios one after another and log a summary of each."""
    for sid in SCENARIOS:
        started = time.perf_counter()
        summary = api.run_scenario(api.scenario_file(root, sid))
        elapsed = time.perf_counter() - started
        log.info(
            "%s: %s %s (%.0f s, run %s)",
            sid, summary.status, summary.message, elapsed, summary.run_id,
        )  # fmt: skip
        if not summary.kpis:
            continue
        k = summary.kpis
        log.info(
            "  cost %.3f MEUR/a | CO2 %.1f t/a | self-sufficiency %s | slack %.3f MWh | gap %s",
            k["K-COST"]["annualised_EUR_per_a"] / 1e6,
            k["K-CO2"]["annualised_t_per_a"],
            k.get("K-SS"),
            k.get("K-SLACK", {}).get("total_MWh", 0.0),
            summary.gap,
        )
        for row in api.compare_runs(root, [summary.run_id]).capacities.itertuples():
            log.info("    %s: %.2f %s", row.component_id, row.total, row.unit)
    log.info("analytic CO2 of 'actual': %.1f t/a", analytic_current_co2(load_assumptions()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path("projects"), help="projects folder")
    parser.add_argument("--run", action="store_true", help="also solve the five scenarios")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    log.setLevel(logging.INFO)
    root = build(args.base)
    log.info("project created in %s", root)
    if args.run:
        run(root)


if __name__ == "__main__":
    main()
