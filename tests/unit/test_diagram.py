"""Energy-flow diagram (scenarios/diagram.py): YAML round trip, edits, live checks, snapshot."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from milp_energy import defaults
from milp_energy.domain import Scenario
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios.templates import TEMPLATES, template_scenario
from milp_energy.viz import diagram_view

SNAPSHOT = Path(__file__).resolve().parents[1] / "snapshots" / "community_base.yaml"
CATALOG = {
    "pv_rooftop": "renewable",
    "pv_ground": "renewable",
    "heat_pump_air_water": "heat_pump",
    "gas_boiler": "boiler",
    "li_ion": "storage",
}
SERIES = {"price_import", "ef_grid", "pv_cf", "demand_el_res", "demand_el_serv", "demand_heat"}


def _empty() -> dict[str, Any]:
    raw = template_scenario("community")
    raw["buses"], raw["components"] = [], []
    return raw


@pytest.mark.parametrize("template", TEMPLATES)
def test_round_trip_keeps_the_yaml(template: str) -> None:
    raw = template_scenario(template)  # type: ignore[arg-type]
    diagram = dg.from_scenario(raw)
    new, layout = dg.to_scenario(raw, diagram)
    assert new == raw
    assert "drafts" not in layout
    assert dg.validate(diagram).ok, dg.validate(diagram).messages()


def test_columns_follow_the_block_kind() -> None:
    diagram = dg.from_scenario(template_scenario("community"))
    assert [b.id for b in diagram.column("bus")] == [
        "bus_elec_res",
        "bus_elec_serv",
        "bus_calor",
        "bus_gas",
    ]
    assert {b.id for b in diagram.column("load")} == {
        "demanda_elec_res",
        "demanda_elec_serv",
        "demanda_calor",
    }
    assert "bateria" in {b.id for b in diagram.column("tech")}
    edges = {(e.source, e.target, e.port, e.bidirectional) for e in diagram.edges()}
    assert ("bus_elec_res", "heatpump", "input", False) in edges  # converter input
    assert ("heatpump", "bus_calor", "output", False) in edges
    assert ("bus_elec_res", "bateria", "bus", True) in edges  # storage: both ways


def _build_default() -> dict[str, Any]:
    """The default scenario built block by block, as a user would in the editor."""
    d = dg.Diagram()

    def add(preset: str, data: dict[str, Any] | None = None) -> str:
        nonlocal d
        d, block_id = dg.add_block(d, preset)
        if data is not None:
            d = dg.update_block(d, block_id, data)
            block_id = str(data["id"])
        return block_id

    add("bus_el", {"id": "bus_elec_res", "carrier": "electricity"})
    add("bus_el", {"id": "bus_elec_serv", "carrier": "electricity"})
    add("bus_heat")
    add("bus_gas")
    grid = dict(defaults.BLOCK_PRESETS["grid_el"]["component"])
    add("grid_el", {"id": "red_elec_res", **grid})
    add("grid_el", {"id": "red_elec_serv", **grid})
    add("grid_gas")
    pv = {"type": "renewable", "profile": "ts:pv_cf"}
    add(
        "pv",
        {
            "id": "pv_individual",
            **pv,
            "technology": "pv_rooftop",
            "capacity": {"invest": True, "max": "300 kW"},
        },
    )
    add(
        "pv",
        {
            "id": "pv_comunal",
            **pv,
            "technology": "pv_ground",
            "capacity": {"invest": True, "max": "500 kW"},
        },
    )
    add("heat_pump")
    add("boiler")
    add("battery")
    add("demand_el", {"id": "demanda_elec_res", "type": "demand", "profile": "ts:demand_el_res"})
    add("demand_el", {"id": "demanda_elec_serv", "type": "demand", "profile": "ts:demand_el_serv"})
    add("demand_heat")
    for source, target in [
        ("red_elec_res", "bus_elec_res"),
        ("red_elec_serv", "bus_elec_serv"),
        ("red_gas", "bus_gas"),
        ("pv_individual", "bus_elec_res"),
        ("pv_comunal", "bus_elec_serv"),
        ("bus_elec_res", "heatpump"),
        ("heatpump", "bus_calor"),
        ("bus_gas", "caldera_gas"),
        ("caldera_gas", "bus_calor"),
        ("bateria", "bus_elec_res"),
        ("bus_elec_res", "demanda_elec_res"),
        ("demanda_elec_serv", "bus_elec_serv"),  # a consumer takes its bus either way
        ("bus_calor", "demanda_calor"),
    ]:
        d = dg.connect(d, source, target)
    report = dg.validate(d, technologies=CATALOG, series_columns=SERIES)
    assert report.ok, report.messages()
    raw, layout = dg.to_scenario(_empty(), d)
    assert "drafts" not in layout
    return raw


def test_diagram_builds_the_default_scenario_snapshot() -> None:
    """Acceptance: the diagram generates the same YAML as the default scenario (snapshot)."""
    built = _build_default()
    snapshot = yaml.safe_load(SNAPSHOT.read_text(encoding="utf-8"))
    assert built == snapshot
    assert template_scenario("community") == snapshot
    Scenario.model_validate(built, context={"strict_units": True})


def test_unfinished_blocks_stay_out_of_the_yaml() -> None:
    raw = template_scenario("community")
    d, block_id = dg.add_block(dg.from_scenario(raw), "grid_export")
    new, layout = dg.to_scenario(raw, d)
    assert block_id not in {c["id"] for c in new["components"]}
    assert [x["id"] for x in layout["drafts"]] == [block_id]
    assert layout["order"]["load"][-1] == block_id
    report = dg.validate(d)
    assert "the block is not connected" in report.blocks[block_id]
    # the draft comes back from the layout
    again = dg.from_scenario(new, layout)
    assert again.has(block_id)
    connected = dg.connect(again, block_id, "bus_elec_serv")
    new, layout = dg.to_scenario(new, connected)
    assert block_id in {c["id"] for c in new["components"]}
    assert "drafts" not in layout


def test_connect_rejects_wrong_carriers_and_directions() -> None:
    d = dg.from_scenario(template_scenario("community"))
    with pytest.raises(dg.DiagramError, match="carrier 'electricity'"):
        dg.connect(d, "pv_individual", "bus_calor")
    with pytest.raises(dg.DiagramError, match="is a supply"):
        dg.connect(d, "bus_elec_res", "red_gas")
    with pytest.raises(dg.DiagramError, match="through a bus"):
        dg.connect(d, "pv_individual", "demanda_elec_res")
    with pytest.raises(dg.DiagramError, match="needs a bus of carrier 'natural_gas'"):
        dg.connect(d, "bus_elec_res", "caldera_gas")


def test_chp_outputs_are_chosen_by_carrier() -> None:
    d, chp = dg.add_block(dg.from_scenario(template_scenario("community")), "chp")
    d = dg.connect(d, "bus_gas", chp)
    d = dg.connect(d, chp, "bus_elec_res")
    d = dg.connect(d, chp, "bus_calor")
    data = d.block(chp).data
    assert (data["input"], data["output_el"], data["output_heat"]) == (
        "bus_gas",
        "bus_elec_res",
        "bus_calor",
    )


def test_delete_and_rename_keep_references_consistent() -> None:
    d = dg.from_scenario(template_scenario("community"))
    renamed = dg.update_block(d, "bus_calor", {"id": "bus_heat", "carrier": "heat_lt"})
    assert renamed.block("heatpump").data["output"] == "bus_heat"
    assert renamed.block("demanda_calor").data["bus"] == "bus_heat"
    with pytest.raises(dg.DiagramError, match="already used"):
        dg.update_block(d, "bus_gas", {"id": "bus_calor", "carrier": "natural_gas"})
    deleted = dg.delete_block(d, "bus_gas")
    assert "input" not in deleted.block("caldera_gas").data
    report = dg.validate(deleted)
    assert "missing connection: input" in report.blocks["caldera_gas"]
    unlinked = dg.disconnect(d, "bus_calor", "demanda_calor")
    assert "bus" not in unlinked.block("demanda_calor").data
    moved = dg.move_block(d, "bus_gas", 0)
    assert moved.column("bus")[0].id == "bus_gas"


def test_live_checks() -> None:
    d = dg.from_scenario(template_scenario("community"))
    d = dg.delete_block(d, "red_elec_serv")
    d = dg.delete_block(d, "pv_comunal")
    d, bus = dg.add_block(d, "bus_cold")
    report = dg.validate(d, technologies={"pv_rooftop": "renewable"}, series_columns={"pv_cf"})
    assert "nothing supplies its bus 'bus_elec_serv'" in report.blocks["demanda_elec_serv"]
    assert any("has no supply" in p for p in report.blocks["bus_elec_serv"])
    assert any("feeds nothing" in p for p in report.blocks[bus])
    assert "technology 'gas_boiler' is not in the catalogue" in report.blocks["caldera_gas"]
    assert any("demand_heat" in p for p in report.blocks["demanda_calor"])
    empty = dg.validate(dg.Diagram())
    assert "add at least one consumer (demand) block" in empty.general


def test_editor_view() -> None:
    d = dg.from_scenario(template_scenario("community"))
    d, draft = dg.add_block(d, "grid_export")
    view = diagram_view(d, dg.validate(d), selected="heatpump", dark=True)
    assert [c["id"] for c in view["columns"]] == ["tech", "bus", "load"]
    blocks = {b["id"]: b for b in view["blocks"]}
    assert blocks["bus_elec_res"]["color"] is not None
    assert blocks["heatpump"]["color"] is None
    assert not blocks[draft]["ok"] and blocks[draft]["problems"]
    assert view["selected"] == "heatpump"
    assert {x["preset"] for x in view["library"]} == set(defaults.BLOCK_PRESETS)
    assert {"source": "bus_elec_res", "target": "bateria"}.items() <= next(
        e for e in view["edges"] if e["target"] == "bateria"
    ).items()
