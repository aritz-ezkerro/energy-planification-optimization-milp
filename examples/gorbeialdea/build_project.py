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
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from milp_energy import api
from milp_energy.scenarios import diagram as dg

log = logging.getLogger("gorbeialdea")

HERE = Path(__file__).resolve().parent
SCENARIOS = ("actual", "r1", "r2", "r3", "r4")
SECTOR_NAMES = {"domestico": "Doméstico", "servicios": "Servicios", "industria": "Industria"}
BUILDINGS = ("domestico", "servicios")
TRANSPORT_NAMES = {"ligero": "Transporte ligero", "pesado": "Transporte pesado"}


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


def _consumption(name: str, carrier: str, mwh: float, profile: str) -> dict[str, Any]:
    return {
        "id": api.slug(name),
        "name": name,
        "carrier": carrier,
        "annual": f"{round(mwh, 3)} MWh",
        "profile": profile,
    }


def _entity(name: str, consumptions: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": api.slug(name), "name": name, "consumptions": consumptions}


def heat_entity_name(a: dict[str, Any], sector: str, fuel: str) -> str:
    return f"{SECTOR_NAMES[sector]} {a['suministros'][fuel]['nombre']}"


def current_consumptions(a: dict[str, Any]) -> dict[str, Any]:
    """Today: one heat entity (and heat bus) per sector and fuel."""
    d = a["demanda_actual"]
    entities = []
    for sector, e in d["electricidad"].items():
        c = _consumption("Electricidad", "electricity", e["MWh"], e["perfil"])
        entities.append(_entity(SECTOR_NAMES[sector], [c]))
    for sector, fuels in d["calor"].items():
        for fuel, mwh in fuels.items():
            shares = d["perfiles_calor"]["lena" if fuel == "lena" else sector]
            heat = [
                _consumption(name, "heat_lt", mwh * share, profile)
                for name, (share, profile) in shares.items()
            ]
            entities.append(_entity(heat_entity_name(a, sector, fuel), heat))
    for t in d["transporte"].values():
        c = _consumption("Combustible", "natural_gas", t["MWh"], t["perfil"])
        entities.append(_entity(t["nombre"], [c]))
    return {"entities": entities}


def future_consumptions(a: dict[str, Any], sid: str) -> dict[str, Any]:
    """2050: one entity per sector and the transport split into electricity and fuel."""
    d = a["demanda_actual"]
    sc = a["escenarios_2050"][sid]
    entities = []
    for sector, e in d["electricidad"].items():
        building = sector in BUILDINGS
        f_el = 1.0 - (sc.get("reduccion_electricidad_edificios", 0.0) if building else 0.0)
        f_heat = 1.0 - (sc.get("reduccion_calor_edificios", 0.0) if building else 0.0)
        consumptions = [_consumption("Electricidad", "electricity", e["MWh"] * f_el, e["perfil"])]
        fuels = d["calor"][sector]
        regular = sum(v for k, v in fuels.items() if k != "lena")
        wood = fuels.get("lena", 0.0)  # wood heat is space heating only
        for name, (share, profile) in d["perfiles_calor"][sector].items():
            extra = wood if name == "Calefacción" else 0.0
            mwh = (regular * share + extra) * f_heat
            consumptions.append(_consumption(name, "heat_lt", mwh, profile))
        entities.append(_entity(SECTOR_NAMES[sector], consumptions))
    for group, group_name in TRANSPORT_NAMES.items():
        items = [t for t in d["transporte"].values() if t["grupo"] == group]
        activity = sum(t["MWh"] for t in items)
        share = sc["cuota_electrica"][group]
        ratio = a["transporte_2050"]["consumo_electrico_relativo"][group]
        profile = items[0]["perfil"]
        consumptions = [
            _consumption("Electricidad", "electricity", activity * share * ratio, profile)
        ]
        if share < 1.0:
            fuel = activity * (1.0 - share)
            consumptions.append(_consumption("Combustible", "natural_gas", fuel, profile))
        entities.append(_entity(group_name, consumptions))
    return {"entities": entities}


# --- design ------------------------------------------------------------------------------------


def entity_bus(entity_name: str, carrier: str) -> str:
    return f"bus_{api.slug(entity_name)}_{carrier}"


class Design:
    """Small wrapper over the diagram edits of one scenario."""

    def __init__(self, scenario: Path, a: dict[str, Any]) -> None:
        self.scenario = scenario
        own = a.get("maximos_por_escenario", {}).get(scenario.stem, {})
        self.a = {**a, "maximos": {**a["maximos"], **own}}
        self.d = api.load_diagram(scenario)

    def _add(self, preset: str, block_id: str, data: dict[str, Any]) -> None:
        self.d, new = dg.add_block(self.d, preset)
        self.d = dg.update_block(self.d, new, {**data, "id": block_id})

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

    def converter(
        self, preset: str, block_id: str, tech: str, source: str, target: str, **data: Any
    ) -> None:
        self._add(preset, block_id, {"technology": tech, **data})
        self._link(source, block_id)
        self._link(block_id, target)

    def invest(self, maximum: str) -> dict[str, Any]:
        return {"invest": True, "max": self.a["maximos"][maximum]}

    def heat_pump(self, block_id: str, el: str, heat: str, *, industrial: bool = False) -> None:
        self.converter(
            "heat_pump",
            block_id,
            "hp_industrial" if industrial else "heat_pump_air_water",
            el,
            heat,
            cop=self.a["cop"]["industria" if industrial else "edificios"],
            capacity=self.invest("bomba_calor"),
        )

    def new_boiler(self, block_id: str, tech: str, fuel_bus: str, heat: str) -> None:
        self.converter("boiler", block_id, tech, fuel_bus, heat, capacity=self.invest("caldera"))

    def existing_boiler(
        self, block_id: str, fuel: str, fuel_bus: str, heat: str, mw: float
    ) -> None:
        tech = self.a["calderas_existentes"][fuel]["tecnologia"]
        capacity = {"existing": f"{mw:.3f} MW"}
        self.converter("boiler", block_id, tech, fuel_bus, heat, capacity=capacity)

    def biogas(self, el: str, heat: str) -> None:
        """Local biogas: a fuel limited in power, burnt in a boiler or a CHP unit."""
        bus = self.bus("bus_biogas", "Biogás")
        self.fuel("suministro_biogas", "biogas", bus)
        self.new_boiler("caldera_biogas", "biogas_boiler", bus, heat)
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


def design_current(design: Design) -> dict[tuple[str, str], float]:
    """Today's system; returns the existing boiler capacities {(sector, fuel): MW}."""
    a = design.a
    d = a["demanda_actual"]
    el = design.merge(
        [entity_bus(SECTOR_NAMES[s], "electricity") for s in d["electricidad"]], "Electricidad"
    )
    design.grid(el, export=False)

    raw = api.load_scenario_raw(design.scenario)
    root = design.scenario.parent.parent
    series = api.load_timeseries_file(root / raw["timeseries"]).data
    fuel_buses: dict[str, str] = {}
    capacities: dict[tuple[str, str], float] = {}
    for sector, fuels in d["calor"].items():
        for fuel in fuels:
            if fuel not in fuel_buses:
                fuel_buses[fuel] = design.bus(f"bus_{fuel}", a["suministros"][fuel]["nombre"])
                design.fuel(f"suministro_{fuel}", fuel, fuel_buses[fuel])
            entity = heat_entity_name(a, sector, fuel)
            columns = series.filter(regex=f"^dem_{api.slug(entity)}_")
            peak = float(columns.sum(axis=1).max())
            mw = math.ceil(peak * a["margen_calderas_existentes"] * 1000) / 1000
            capacities[sector, fuel] = mw
            heat = entity_bus(entity, "heat_lt")
            design.existing_boiler(f"caldera_{sector}_{fuel}", fuel, fuel_buses[fuel], heat, mw)

    transport = d["transporte"].values()
    for fuel in dict.fromkeys(t["combustible"] for t in transport):
        buses = [
            entity_bus(t["nombre"], "natural_gas") for t in transport if t["combustible"] == fuel
        ]
        bus = design.merge(buses, a["suministros"][fuel]["nombre"])
        design.fuel(f"suministro_{fuel}", fuel, bus)
    return capacities


def design_future(design: Design, sid: str, existing: dict[tuple[str, str], float]) -> None:
    a = design.a
    sc = a["escenarios_2050"][sid]
    names = [*SECTOR_NAMES.values(), *TRANSPORT_NAMES.values()]
    el = design.merge([entity_bus(n, "electricity") for n in names], "Electricidad")
    design.grid(el, export=True)

    # transport fuel: fossil diesel or HVO, whichever the optimiser prefers
    transport = [
        entity_bus(name, "natural_gas")
        for group, name in TRANSPORT_NAMES.items()
        if sc["cuota_electrica"][group] < 1.0
    ]
    if transport:
        fuel_bus = design.merge(transport, "Gasóleo A / HVO")
        design.fuel("suministro_gasoleo_a", "gasoleo_a", fuel_bus)
        design.fuel("suministro_hvo", "hvo", fuel_bus)

    heat = {s: entity_bus(name, "heat_lt") for s, name in SECTOR_NAMES.items()}
    if sid == "r1":
        _design_r1(design, el, heat)
    elif sid == "r2":
        _design_r2(design, el, heat)
    elif sid == "r3":
        _design_r3(design, el, heat)
    else:
        _design_r4(design, el, heat, existing)


def _design_r1(design: Design, el: str, heat: dict[str, str]) -> None:
    design.renewable("fv_cubierta", "pv_rooftop", "pv_cf", "fv_cubierta", el)
    design.renewable("minieolica", "wind_small", "wind_small_cf", "minieolica", el)
    biomass = design.bus("bus_biomasa", "Biomasa")
    design.fuel("suministro_biomasa", "biomasa", biomass)
    for sector, bus in heat.items():
        design.heat_pump(f"bdc_{sector}", el, bus, industrial=sector == "industria")
        design.new_boiler(f"caldera_biomasa_{sector}", "biomass_boiler", biomass, bus)
    design.biogas(el, heat["domestico"])
    design.storage("bateria", "li_ion", el, "bateria")


def _design_r2(design: Design, el: str, heat: dict[str, str]) -> None:
    design.renewable("fv_cubierta", "pv_rooftop", "pv_cf", "fv_cubierta", el)
    design.renewable("fv_suelo", "pv_ground", "pv_cf", "fv_suelo", el)
    design.renewable("minieolica", "wind_small", "wind_small_cf", "minieolica", el)
    network = design.merge([heat["domestico"], heat["servicios"]], "Red de calor")
    biomass = design.bus("bus_biomasa", "Biomasa")
    design.fuel("suministro_biomasa", "biomasa", biomass)
    design.new_boiler("caldera_biomasa_central", "biomass_boiler", biomass, network)
    design.heat_pump("bdc_red_calor", el, network)
    design.storage("deposito_red_calor", "water_tank_heat", network, "deposito")
    industry = heat["industria"]
    design.new_boiler("caldera_biomasa_industria", "biomass_boiler", biomass, industry)
    design.heat_pump("bdc_industria", el, industry, industrial=True)
    design.storage("bateria_comunitaria", "li_ion", el, "bateria")


def _design_r3(design: Design, el: str, heat: dict[str, str]) -> None:
    design.renewable("fv_suelo", "pv_ground", "pv_cf", "fv_suelo", el)
    design.renewable("eolica", "wind_large", "wind_cf", "eolica", el)
    for sector in BUILDINGS:
        design.heat_pump(f"bdc_{sector}", el, heat[sector])
    design.heat_pump("bdc_industria", el, heat["industria"], industrial=True)
    design.converter(
        "electric_heater",
        "resistencia_industria",
        "electric_heater",
        el,
        heat["industria"],
        capacity=design.invest("resistencia"),
    )
    design.biogas(el, heat["domestico"])
    design.storage("bateria_grande", "li_ion_grande", el, "bateria")


def _design_r4(
    design: Design, el: str, heat: dict[str, str], existing: dict[tuple[str, str], float]
) -> None:
    a = design.a
    sc = a["escenarios_2050"]["r4"]
    design.renewable("fv_cubierta", "pv_rooftop", "pv_cf", "fv_cubierta", el)
    for sector, bus in heat.items():
        design.heat_pump(f"bdc_{sector}", el, bus, industrial=sector == "industria")
    fuel_buses: dict[str, str] = {}
    for (sector, fuel), mw in existing.items():
        if fuel not in fuel_buses:
            fuel_buses[fuel] = design.bus(f"bus_{fuel}", a["suministros"][fuel]["nombre"])
            design.fuel(f"suministro_{fuel}", fuel, fuel_buses[fuel])
        block = f"caldera_{sector}_{fuel}"
        design.existing_boiler(block, fuel, fuel_buses[fuel], heat[sector], mw)
    minimum = sc["bateria_respaldo_min"]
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
    total = sum(e["MWh"] for e in d["electricidad"].values()) * a["series"]["factor_emision_red"]
    for fuels in d["calor"].values():
        for fuel, mwh in fuels.items():
            total += mwh / a["calderas_existentes"][fuel]["rendimiento"] * ef[fuel]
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
