"""Data of the system canvas: logos, ports and vectors (``viz.diagram_view``) and the assets
the component sends to the browser (``app/components/flow_editor``)."""

import importlib
import sys
from pathlib import Path
from typing import Any

import pytest

from milp_energy import defaults, viz
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios.templates import template_scenario

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

flow_editor = importlib.import_module("components.flow_editor")


@pytest.mark.parametrize(
    ("kind", "data", "carrier", "name", "expected"),
    [
        ("renewable", {"id": "pv", "technology": "pv_rooftop"}, "", "", "pv_rooftop"),
        ("renewable", {"id": "pv", "technology": "pv_ground"}, "", "", "pv_ground"),
        ("renewable", {"id": "pv2", "technology": "custom"}, "", "FV en suelo", "pv_ground"),
        ("renewable", {"id": "r1", "technology": "wind_small"}, "", "", "wind_small"),
        ("renewable", {"id": "r2", "technology": "wind_onshore"}, "", "Parque eólico", "wind"),
        ("renewable", {"id": "r3", "technology": "custom"}, "", "Minieólica", "wind_small"),
        ("grid_import", {"id": "g"}, "electricity", "", "grid"),
        ("grid_export", {"id": "v"}, "electricity", "", "export"),
        ("commodity", {"id": "red_gas"}, "natural_gas", "", "natural_gas"),
        ("commodity", {"id": "c"}, "natural_gas", "Biomasa local", "biomass"),
        ("commodity", {"id": "c"}, "natural_gas", "Leña", "biomass"),
        ("commodity", {"id": "c"}, "natural_gas", "Biogás", "biogas"),
        ("commodity", {"id": "c"}, "natural_gas", "Gasóleo", "diesel"),
        ("commodity", {"id": "c"}, "natural_gas", "Gas GLP", "lpg"),
        ("commodity", {"id": "c"}, "natural_gas", "Propano", "lpg"),
        ("commodity", {"id": "c"}, "natural_gas", "Gasolina", "gasoline"),
        ("commodity", {"id": "c"}, "natural_gas", "Hidrógeno", "supply"),
        ("commodity", {"id": "c3"}, "heat_lt", "Red de calor", "supply"),
        ("boiler", {"id": "b", "technology": "gas_boiler"}, "", "", "boiler"),
        ("boiler", {"id": "b"}, "heat_lt", "Caldera de biomasa", "boiler"),
        ("storage", {"id": "s", "technology": "li_ion"}, "electricity", "", "battery"),
        ("storage", {"id": "s"}, "heat_lt", "", "thermal_tank"),
        ("storage", {"id": "s"}, "cold", "", "thermal_tank_cold"),
        ("storage", {"id": "deposito_calor"}, "", "", "thermal_tank"),
        ("storage", {"id": "s", "technology": "water_tank_cold"}, "", "", "thermal_tank_cold"),
        ("demand", {"id": "d"}, "electricity", "Casas · Electricidad", "electricity_demand"),
        ("demand", {"id": "d"}, "heat_lt", "Casas · Calefacción", "heating"),
        ("demand", {"id": "d"}, "heat_lt", "Casas · ACS", "dhw"),
        ("demand", {"id": "d"}, "cold", "Casas · Refrigeración", "cooling"),
        ("demand", {"id": "d"}, "electricity", "Industria · Electricidad", "industry"),
        ("demand", {"id": "d"}, "electricity", "Barrio · Transporte", "transport_light"),
        ("demand", {"id": "d"}, "electricity", "Barrio · Vehículos", "transport_light"),
        ("demand", {"id": "d"}, "electricity", "Flota · Camiones", "transport_heavy"),
        ("demand", {"id": "d"}, "electricity", "Transporte pesado", "transport_heavy"),
        ("bus", {"id": "bus_elec"}, "electricity", "", ""),
    ],
)
def test_icon_of_a_block(
    kind: str, data: dict[str, Any], carrier: str, name: str, expected: str
) -> None:
    assert viz.icon_key(kind, data, carrier, name) == expected
    assert not expected or flow_editor.icon_uri(expected)


def test_transport_by_vehicle_and_renewable_diesel() -> None:
    cars = viz.icon_key("demand", {"id": "d"}, "natural_gas", "Turismos gasolina · Combustible")
    assert cars == "transport_light"
    assert viz.icon_key("commodity", {"id": "c"}, "natural_gas", "HVO") == "diesel"


@pytest.mark.skipif(not (APP.parent / "design").is_dir(), reason="no design folder")
def test_logos_are_the_approved_ones() -> None:
    approved = sorted((APP.parent / "design" / "iconos").glob("*.svg"))
    assert len(approved) == 28
    assert sorted(p.name for p in flow_editor.ICONS_DIR.iterdir()) == [p.name for p in approved]
    for path in approved:
        uri = flow_editor.icon_uri(path.stem)
        assert uri is not None and uri.startswith("data:image/svg+xml;"), path.stem


def test_view_has_logos_ports_and_vectors() -> None:
    diagram = dg.from_scenario(template_scenario("community"))
    diagram, chp = dg.add_block(diagram, "chp")
    view = viz.diagram_view(diagram, dg.validate(diagram))
    blocks = {b["id"]: b for b in view["blocks"]}
    assert blocks["heatpump"]["icon"] == "heat_pump"
    assert blocks["heatpump"]["ports"] == [
        {"side": "in", "carrier": "electricity"},
        {"side": "out", "carrier": "heat_lt"},
    ]
    assert [p["side"] for p in blocks[chp]["ports"]] == ["in", "out", "out"]
    assert blocks["bateria"]["ports"] == [{"side": "both", "carrier": "electricity"}]
    assert blocks["bus_elec_res"]["icon"] == ""
    assert [p["side"] for p in blocks["bus_elec_res"]["ports"]] == ["in", "out"]
    assert set(view["carriers"]) == {"electricity", "heat_lt", "cold", "natural_gas"}
    assert all(e["carrier"] in view["carriers"] for e in view["edges"])
    assert {x["preset"] for x in view["library"]} == set(defaults.BLOCK_PRESETS)
    assert all(x["icon"] or x["column"] == "bus" for x in view["library"])


def test_component_data_embeds_the_logos_it_uses() -> None:
    view = viz.diagram_view(dg.from_scenario(template_scenario("community")))
    data = flow_editor.component_data(view, storage_key="proyecto/actual", height=640)
    used = {b["icon"] for b in view["blocks"]} | {x["icon"] for x in view["library"]}
    assert set(data["icons"]) == used - {""}
    assert data["storage_key"] == "proyecto/actual" and data["height"] == 640
