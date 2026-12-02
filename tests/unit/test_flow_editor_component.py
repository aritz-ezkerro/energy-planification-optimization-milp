"""Python side of the system canvas component (``app/components/flow_editor``) for the cell
levels: ``cell`` and ``port`` blocks and the ``level`` key reach the browser untouched."""

import importlib
import sys
from pathlib import Path

from milp_energy import viz
from milp_energy.scenarios import cells as cl
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios.cells import Cell, CellLine, CellLink
from milp_energy.scenarios.templates import template_scenario

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

flow_editor = importlib.import_module("components.flow_editor")


def _cell(key: str, section: str) -> Cell:
    line = CellLine("Caldera", "heat_lt", "MW", 0.0, 1.0, None, ("boiler",))
    return Cell(key, key.upper(), section, None, 2, (line,), ())


def test_component_data_keeps_cell_blocks_and_top_level() -> None:
    cells = [_cell("A", "domestico"), _cell("zz", cl.COMMON)]
    view = viz.cells_view(cells, [CellLink("A", "zz", "electricity")], {})
    data = flow_editor.component_data(view, storage_key="proyecto/actual", height=640)
    assert data["level"] == "top"
    assert data["blocks"] == view["blocks"]
    assert {b["kind"] for b in data["blocks"]} == {"cell"}
    assert data["library"] == [] and data["icons"] == {}
    assert data["storage_key"] == "proyecto/actual" and data["height"] == 640


def test_component_data_keeps_port_blocks_and_cell_level() -> None:
    diagram = dg.from_scenario(template_scenario("community"))
    owners = {b.id: "A" for b in diagram.blocks}
    owners["heatpump"] = "B"
    view = viz.diagram_view(diagram, scope="B", owners=owners)
    data = flow_editor.component_data(view, storage_key="proyecto/actual", height=640)
    assert data["level"] == "cell:B"
    kinds = {b["id"]: b["kind"] for b in data["blocks"]}
    assert "port" in kinds.values() and kinds == {b["id"]: b["kind"] for b in view["blocks"]}
    used = {b["icon"] for b in view["blocks"]} | {x["icon"] for x in view["library"]}
    assert set(data["icons"]) == used - {""}
    assert all(uri.startswith("data:image/svg+xml;base64,") for uri in data["icons"].values())


def test_component_data_without_level_stays_flat() -> None:
    view = viz.diagram_view(dg.from_scenario(template_scenario("community")))
    data = flow_editor.component_data(view, storage_key="proyecto/actual", height=640)
    assert "level" not in data
