"""viz/: pure Plotly figures (no Streamlit), colour rules of the dataviz method."""

import numpy as np
import pandas as pd

from milp_energy import defaults
from milp_energy.compiler import SLACK_EXCESS_PREFIX, SLACK_SHORTAGE_PREFIX
from milp_energy.scenarios import cells as cl
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios.cells import Cell, CellLine, CellLink
from milp_energy.scenarios.consumptions import CARRIER_NAMES
from milp_energy.scenarios.templates import template_scenario
from milp_energy.viz import (
    CATEGORICAL,
    capacities_figure,
    cells_view,
    color_map,
    costs_figure,
    diagram_view,
    dispatch_figure,
    sankey_figure,
    slack_figure,
    storage_figure,
)
from milp_energy.viz.figures import CATEGORICAL_DARK, OTHER, OTHER_COLOR
from milp_energy.viz.sankey import EXCESS_PREFIX, SHORTAGE_PREFIX


def _flows(components: list[str], hours: int = 24) -> pd.DataFrame:
    """Bus 'el' with one supplier 'grid' and consumers ``components`` (1 MW each)."""
    rows = []
    for t in range(hours):
        rows.append((t, "grid->el", "grid", "el", "electricity", float(len(components))))
        for c in components:
            rows.append((t, f"el->{c}", "el", c, "electricity", 1.0))
    return pd.DataFrame(rows, columns=["t", "flow_id", "source", "target", "carrier", "value_MW"])


def test_color_map_fixed_order_and_overflow() -> None:
    names = [f"c{i}" for i in range(10)]
    colors = color_map(names)
    assert [colors[n] for n in names[:8]] == list(CATEGORICAL)
    assert colors["c8"] == colors["c9"] == OTHER_COLOR == colors[OTHER]
    assert color_map(["a", "b"], dark=True)["b"] == CATEGORICAL_DARK[1]
    # colour follows the entity: duplicates do not shift later entities
    assert color_map(["a", "a", "b"])["b"] == CATEGORICAL[1]


def test_dispatch_supply_positive_use_negative_and_window() -> None:
    fig = dispatch_figure(
        _flows(["load", "hp"]), "el", start=6, hours=12, order=["grid", "hp", "load"]
    )
    by_name = {trace.name: trace for trace in fig.data}
    assert set(by_name) == {"grid", "hp", "load"}
    assert np.all(np.asarray(by_name["grid"].y) > 0)
    assert np.all(np.asarray(by_name["load"].y) < 0)
    assert list(by_name["grid"].x) == list(range(6, 18))
    assert by_name["hp"].line.color == CATEGORICAL[1]  # scenario order, not plotting order
    assert fig.layout.hovermode == "x unified"


def test_dispatch_storage_both_sides_and_folding() -> None:
    flows = _flows([f"load{i}" for i in range(10)])
    extra = pd.DataFrame(
        [(t, "battery->el", "battery", "el", "electricity", 5.0) for t in range(24)]
        + [(t, "el->battery", "el", "battery", "electricity", 3.0) for t in range(24)],
        columns=flows.columns,
    )
    fig = dispatch_figure(pd.concat([flows, extra]), "el")
    names = [trace.name for trace in fig.data]
    assert "battery (entrega)" in names
    assert "battery (toma)" in names
    assert OTHER in names
    assert len({n.split(" (")[0] for n in names} - {OTHER}) <= len(CATEGORICAL) - 1


def test_storage_capacities_costs_and_slack_figures() -> None:
    storage = pd.DataFrame(
        {
            "t": [0, 1, 0, 1],
            "storage_id": ["bat", "bat", "tes", "tes"],
            "energy_MWh": [1.0, 2.0, 3.0, 4.0],
            "charge_MW": 0.0,
            "discharge_MW": 0.0,
        }
    )
    assert [t.name for t in storage_figure(storage, hours=2).data] == ["bat", "tes"]

    caps = pd.DataFrame(
        {
            "component_id": ["pv", "bat"],
            "flow_id": ["pv->el", None],
            "unit": ["MW", "MWh"],
            "existing": [0.2, 0.0],
            "new": [1.0, 5.0],
            "total": [1.2, 5.0],
            "installed": [True, True],
        }
    )
    fig = capacities_figure(caps, unit="MW")
    assert [t.name for t in fig.data] == ["Existente", "Nueva"]
    assert list(fig.data[1].y) == ["pv->el"]
    assert list(capacities_figure(caps, unit="MWh").data[0].y) == ["bat"]

    costs = pd.DataFrame(
        {
            "component_id": ["pv", "pv", "grid_export"],
            "cost_type": ["capex", "fom", "var"],
            "value_EUR": [100.0, 10.0, -50.0],
        }
    )
    fig = costs_figure(costs)
    assert [t.name for t in fig.data] == ["CAPEX", "O&M fijo", "Variable"]
    assert fig.layout.barmode == "relative"

    slack = pd.DataFrame(
        {"t": [3, 4], "bus": ["el", "el"], "kind": ["shortage", "shortage"], "value_MW": [1.0, 2.0]}
    )
    assert [t.name for t in slack_figure(slack).data] == ["el · déficit"]


def _sankey_flows(hours: int = 10) -> pd.DataFrame:
    """grid -> el -> {demand, battery, hp}; battery -> el; hp -> heat -> demand_heat; slack."""
    rows = []
    for t in range(hours):
        rows += [
            (t, "grid->el", "grid", "el", "electricity", 3.0),
            (t, "el->demand", "el", "demand", "electricity", 1.0),
            (t, "el->battery", "el", "battery", "electricity", 1.0),
            (t, "battery->el", "battery", "el", "electricity", 0.9),
            (t, "el->hp", "el", "hp", "electricity", 1.9),
            (t, "hp->heat", "hp", "heat", "heat_lt", 5.7),
            (t, "heat->demand_heat", "heat", "demand_heat", "heat_lt", 6.0),
            (t, "s->heat", "_slack_shortage__heat", "heat", "heat_lt", 0.3),
            (t, "el->idle", "el", "idle", "electricity", 0.0),
        ]
    return pd.DataFrame(rows, columns=["t", "flow_id", "source", "target", "carrier", "value_MW"])


def test_sankey_energy_storage_split_and_colours() -> None:
    assert (SHORTAGE_PREFIX, EXCESS_PREFIX) == (SLACK_SHORTAGE_PREFIX, SLACK_EXCESS_PREFIX)
    buses = {"el": "electricity", "heat": "heat_lt"}
    fig = sankey_figure(_sankey_flows(), buses=buses, storages=["battery"], annual_weight=0.5)
    sankey = fig.data[0]
    labels = list(sankey.node.label)
    assert "battery (carga)" in labels and "battery (descarga)" in labels
    assert "battery" not in labels  # split: no loop el -> battery -> el
    assert "el (electricidad)" in labels and "déficit no físico (heat)" in labels
    assert "idle" not in labels  # zero flows are dropped
    links = {
        (labels[s], labels[t]): v
        for s, t, v in zip(sankey.link.source, sankey.link.target, sankey.link.value, strict=True)
    }
    # 10 h x 3 MW x 1 h / weight 0.5 = 60 MWh/a
    assert np.isclose(links[("grid", "el (electricidad)")], 60.0)
    assert np.isclose(links[("el (electricidad)", "battery (carga)")], 20.0)
    assert np.isclose(links[("battery (descarga)", "el (electricidad)")], 18.0)
    node_color = dict(zip(labels, sankey.node.color, strict=True))
    assert node_color["el (electricidad)"] == CATEGORICAL[0]
    assert node_color["heat (calor)"] == CATEGORICAL[1]
    assert node_color["hp"] == OTHER_COLOR
    link_colors = set(sankey.link.color)
    assert len(link_colors) == 2 and all(c.startswith("rgba(") for c in link_colors)
    dark = sankey_figure(_sankey_flows(), buses=buses, dark=True).data[0]
    assert CATEGORICAL_DARK[0] in dark.node.color


# --- diagram: cells level and scope --------------------------------------------------------


def _line(label: str = "Caldera") -> CellLine:
    return CellLine(label, "heat_lt", "MW", 0.0, 1.0, None, ("boiler",))


def _cell(key: str, section: str, units: int | None, n_lines: int = 2) -> Cell:
    return Cell(key, key.upper(), section, None, units, tuple(_line() for _ in range(n_lines)), ())


def _community() -> tuple[dg.Diagram, dict[str, str]]:
    diagram = dg.from_scenario(template_scenario("community"))
    owners = {b.id: "A" for b in diagram.blocks}
    owners["heatpump"] = "B"
    return diagram, owners


def test_cells_view_one_block_per_cell_and_common_last() -> None:
    cells = [_cell("A", "domestico", 3), _cell("zz", cl.COMMON, None, 1)]
    view = cells_view(cells, [CellLink("A", "zz", "electricity")], {})
    assert [b["id"] for b in view["blocks"]] == ["cell:A", "cell:zz"]
    assert [c["id"] for c in view["columns"]][-1] == cl.COMMON
    assert {b["kind"] for b in view["blocks"]} == {"cell"}
    assert view["level"] == "top" and view["library"] == []
    edge = view["edges"][0]
    assert (edge["source"], edge["target"], edge["carrier"]) == ("cell:A", "cell:zz", "electricity")
    assert edge["color"] == view["carriers"]["electricity"]["color"]
    assert view["blocks"][0]["subtitle"] == "3 edificios · 2 equipos · completa"
    assert view["blocks"][0]["status_text"] == "completa"


def test_cells_view_links_between_cells_are_undirected() -> None:
    """A link between cells is a shared bus, not a flow: drawn without arrowheads."""
    cells = [_cell("A", "domestico", 3), _cell("zz", cl.COMMON, None, 1)]
    links = [CellLink("A", "zz", "electricity"), CellLink("A", "zz", "natural_gas")]
    view = cells_view(cells, links, {})
    assert [e["carrier"] for e in view["edges"]] == ["electricity", "natural_gas"]
    assert all(e["undirected"] and e["bidirectional"] for e in view["edges"])


def test_diagram_view_edges_are_directed() -> None:
    diagram, _owners = _community()
    assert not any(e.get("undirected") for e in diagram_view(diagram)["edges"])


def test_cells_view_status_groups_problems_by_cell() -> None:
    cells = [_cell("A", "domestico", 1), _cell("B", "servicios", 2)]
    report = dg.DiagramReport(blocks={"x": ["falta"], "y": [], "z": ["otro"]})
    view = cells_view(cells, [], {"x": "A", "y": "B", "z": "A"}, report)
    blocks = {b["id"]: b for b in view["blocks"]}
    assert not blocks["cell:A"]["ok"] and len(blocks["cell:A"]["problems"]) == 2
    assert blocks["cell:B"]["ok"] and blocks["cell:B"]["problems"] == []
    assert blocks["cell:A"]["subtitle"] == "1 edificio · 2 equipos · 2 problemas"
    assert blocks["cell:B"]["status_text"] == "completa"
    one = cells_view(cells, [], {"x": "A"}, dg.DiagramReport(blocks={"x": ["falta"]}))
    assert one["blocks"][0]["status_text"] == "1 problema"


def test_cells_view_problems_use_block_names_not_ids() -> None:
    cells = [_cell("A", "domestico", 1)]
    report = dg.DiagramReport(blocks={"x": ["falta"], "z": ["otro"]})
    view = cells_view(cells, [], {"x": "A", "z": "A"}, report, labels={"x": "Caldera"})
    assert view["blocks"][0]["problems"] == ["Caldera: falta", "otro"]


def test_cells_view_transport_has_no_building_count() -> None:
    view = cells_view([_cell("T", "transporte", None, 3)], [], {})
    assert view["blocks"][0]["subtitle"] == "3 equipos · completa"


def test_diagram_view_scope_filters_and_adds_ports() -> None:
    diagram, owners = _community()
    view = diagram_view(diagram, scope="B", owners=owners)
    assert view["level"] == "cell:B"
    ids = {b["id"] for b in view["blocks"]}
    ports = [b for b in view["blocks"] if b["kind"] == "port"]
    assert "heatpump" in ids and "demanda_calor" not in ids and ports
    assert all(b["id"].startswith("port:A:") and b["column"] == "bus" for b in ports)
    assert {b["id"] for b in view["blocks"] if b["kind"] != "port"} == {"heatpump"}
    for edge in view["edges"]:
        assert edge["source"] in ids and edge["target"] in ids
        assert "heatpump" in (edge["source"], edge["target"])


def test_diagram_view_scope_one_port_per_cell_and_vector() -> None:
    """Many outside blocks of one cell and vector share one port, named after the cell."""
    diagram, _ = _community()
    owners = {b.id: "A" for b in diagram.blocks}
    owners["bus_elec_res"] = owners["bus_elec_serv"] = "B"
    view = diagram_view(diagram, scope="B", owners=owners, cell_names={"A": "Residencial A"})
    ports = [b for b in view["blocks"] if b["kind"] == "port"]
    assert [b["id"] for b in ports] == ["port:A:electricity"]
    assert ports[0]["label"] == "→ Residencial A · electricidad"
    assert ports[0]["subtitle"] == "Otra celda · Residencial A"
    # one edge per bus of the cell: the two directions to the same port are one link
    pairs = [(e["source"], e["target"]) for e in view["edges"]]
    assert len(pairs) == 2 and len({frozenset(p) for p in pairs}) == 2
    assert all(e["bidirectional"] for e in view["edges"])


def test_diagram_view_scope_ports_hide_ids() -> None:
    """Without names the key is the fallback, but the common cell keeps its Spanish name."""
    diagram, _ = _community()
    owners = {b.id: cl.COMMON for b in diagram.blocks}
    owners["heatpump"] = "B"
    view = diagram_view(diagram, scope="B", owners=owners)
    labels = {b["id"]: b["label"] for b in view["blocks"] if b["kind"] == "port"}
    assert labels == {
        f"port:{cl.COMMON}:electricity": "→ Comunes y externos · electricidad",
        f"port:{cl.COMMON}:heat_lt": "→ Comunes y externos · calor",
    }
    port_ids = set(labels)
    texts = " ".join(b["label"] + b["subtitle"] for b in view["blocks"] if b["id"] in port_ids)
    assert "bus_" not in texts and "heatpump" not in texts and cl.COMMON not in texts


def test_diagram_view_scope_drops_edges_outside() -> None:
    """An edge with both ends outside the cell is not drawn (not even as a port)."""
    diagram, owners = _community()
    outside = [e for e in diagram.edges() if "heatpump" not in (e.source, e.target)]
    assert outside  # the fixture has edges that do not touch the cell
    view = diagram_view(diagram, scope="B", owners=owners)
    touching = [e for e in diagram.edges() if "heatpump" in (e.source, e.target)]
    assert len(view["edges"]) <= len(touching)
    drawn = {(e["source"], e["target"]) for e in view["edges"]}
    assert not drawn & {(e.source, e.target) for e in outside}


def test_diagram_view_empty_cell() -> None:
    """A cell without blocks (an entity with no consumptions yet) is an empty level."""
    diagram, owners = _community()
    view = diagram_view(diagram, scope="E", owners=owners)
    assert view["blocks"] == [] and view["edges"] == []
    assert view["level"] == "cell:E"


def test_diagram_view_entity_named_top_is_not_the_top_level() -> None:
    diagram, owners = _community()
    owners["heatpump"] = "top"
    assert diagram_view(diagram, scope="top", owners=owners)["level"] == "cell:top"


def test_cells_view_report_ids_without_owner_count_as_common() -> None:
    cells = [_cell("A", "domestico", 1), _cell(cl.COMMON, cl.COMMON, None, 0)]
    report = dg.DiagramReport(blocks={"x": ["falta"], "ghost": ["sin dueño"]})
    view = cells_view(cells, [], {"x": "A"}, report)
    blocks = {b["id"]: b for b in view["blocks"]}
    assert blocks["cell:A"]["problems"] == ["falta"]
    assert blocks[f"cell:{cl.COMMON}"]["problems"] == ["sin dueño"]
    assert blocks[f"cell:{cl.COMMON}"]["status_text"] == "1 problema"


def test_diagram_view_scope_none_unchanged() -> None:
    diagram, owners = _community()
    plain = diagram_view(diagram)
    assert "level" not in plain
    assert plain == diagram_view(diagram, owners=owners, allowed_presets=None)
    assert all(b["kind"] != "port" for b in plain["blocks"])
    assert {b["id"] for b in plain["blocks"]} == {b.id for b in diagram.blocks}
    assert {x["preset"] for x in plain["library"]} == set(defaults.BLOCK_PRESETS)


def test_diagram_view_scope_library_filtered() -> None:
    diagram, owners = _community()
    view = diagram_view(diagram, scope="A", owners=owners, allowed_presets=frozenset({"demand_el"}))
    assert [x["preset"] for x in view["library"]] == ["demand_el"]


def test_diagram_view_cell_level_labels_subtype_blocks() -> None:
    diagram, owners = _community()
    diagram.block("heatpump").data.update(entity="B", subtype="gas")
    names = {("B", "gas"): "Gas natural"}
    view = diagram_view(diagram, scope="B", owners=owners, subtype_names=names)
    block = next(b for b in view["blocks"] if b["id"] == "heatpump")
    assert block["subtype"] == {"id": "gas", "name": "Gas natural"}
    assert block["subtitle"].endswith(" · Gas natural")
    assert block["kind"] == "heat_pump"  # no new kind of canvas block
    # blocks without the tag, and the flat diagram, stay as they were
    assert all("subtype" not in b for b in view["blocks"] if b["id"] != "heatpump")
    flat = diagram_view(diagram, subtype_names=names)
    assert all("subtype" not in b for b in flat["blocks"])
    plain = diagram_view(diagram, scope="B", owners=owners)
    assert "subtype" not in next(b for b in plain["blocks"] if b["id"] == "heatpump")


def test_figures_show_names_instead_of_ids() -> None:
    names = {"grid": "Red eléctrica", "load": "Consumo", "el": "Bus de electricidad"}
    fig = dispatch_figure(_flows(["load"]), "el", names=names)
    assert {trace.name for trace in fig.data} == {"Red eléctrica", "Consumo"}
    assert "Bus de electricidad" in fig.layout.title.text

    storage = pd.DataFrame({"t": [0], "storage_id": ["bat"], "energy_MWh": [1.0]})
    assert storage_figure(storage, names={"bat": "Batería"}).data[0].name == "Batería"

    slack = pd.DataFrame({"t": [0], "bus": ["el"], "kind": ["shortage"], "value_MW": [1.0]})
    assert slack_figure(slack, names=names).data[0].name == "Bus de electricidad · déficit"


def test_sankey_names_and_height_grows_with_the_nodes() -> None:
    names = {"el": "Electricidad común", "battery": "Batería", "heat": "Calor"}
    buses = {"el": "electricity", "heat": "heat_lt"}
    fig = sankey_figure(_sankey_flows(), buses=buses, storages=["battery"], names=names)
    labels = list(fig.data[0].node.label)
    assert "Electricidad común (electricidad)" in labels
    assert "Batería (carga)" in labels
    assert "déficit no físico (Calor)" in labels
    many = sankey_figure(_flows([f"c{i}" for i in range(60)]), buses={"el": "electricity"})
    assert many.layout.height > fig.layout.height


def test_natural_gas_carrier_is_labelled_as_fuels() -> None:
    # liquid and solid fuels use this vector too: «gas natural» would be false
    assert dg.CARRIER_LABELS["natural_gas"] == "combustibles"
    assert CARRIER_NAMES["natural_gas"] == "combustibles"
