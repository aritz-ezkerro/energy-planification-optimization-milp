"""Navigation rules of the Conexiones levels in Diseño (``app/design_scope.py``)."""

import importlib
import sys
from pathlib import Path

from milp_energy.api import defaults
from milp_energy.scenarios.cells import COMMON, Cell
from milp_energy.scenarios.diagram import DiagramReport

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

scope = importlib.import_module("design_scope")


def test_scope_of_cells_and_ports() -> None:
    assert scope.scope_of("cell:residencial_a") == "residencial_a"
    assert scope.scope_of(f"cell:{COMMON}") == COMMON
    assert scope.scope_of(f"port:{COMMON}:bus_electricidad") == COMMON
    assert scope.scope_of("port:residencial_a:grupo_1") == "residencial_a"
    for other in ("bus_electricidad", "cell:", "port:", ""):
        assert scope.scope_of(other) is None


def test_common_key_and_entity_of() -> None:
    assert scope.COMMON == COMMON
    assert scope.entity_of(COMMON) is None
    assert scope.entity_of(None) is None
    assert scope.entity_of("residencial_a") == "residencial_a"


def test_allowed_presets_by_scope() -> None:
    common = set(scope.allowed_presets(COMMON))
    building = set(scope.allowed_presets("residencial_a"))
    kinds = {
        p: defaults.BLOCK_PRESETS[p]["component"]["type"]
        for p in building
        if "component" in defaults.BLOCK_PRESETS[p]
    }
    assert building < common
    assert set(kinds) == building  # no buses inside a building cell
    assert not {"grid_import", "grid_export", "commodity", "demand"} & set(kinds.values())
    assert any("bus" in defaults.BLOCK_PRESETS[p] for p in common)  # new buses are common
    assert not any(
        defaults.BLOCK_PRESETS[p].get("component", {}).get("type") == "demand" for p in common
    )


def test_scope_report_keeps_the_problems_of_the_cell() -> None:
    report = DiagramReport(
        blocks={"a1": ["falta"], "b1": ["otro"], "ghost": ["sin dueño"], "a2": []},
        general=["sin demanda"],
    )
    owners = {"a1": "A", "a2": "A", "b1": "B"}
    in_a = scope.scope_report(report, owners, "A")
    assert in_a.blocks == {"a1": ["falta"], "a2": []} and in_a.general == []
    assert in_a.messages() == ["a1: falta"]
    # blocks without owner and the problems of the whole diagram belong to the common cell
    common = scope.scope_report(report, owners, COMMON)
    assert common.blocks == {"ghost": ["sin dueño"]} and common.general == ["sin demanda"]
    assert scope.scope_report(report, owners, "E").ok


def test_breadcrumb() -> None:
    house = Cell("unifamiliar", "Unifamiliar", "domestico", "unifamiliar", 10, (), ())
    common = Cell(COMMON, "Comunes y externos", COMMON, None, None, (), ())
    assert scope.breadcrumb(house) == ["Región", "Doméstico", "Unifamiliar"]
    assert scope.breadcrumb(common) == ["Región", "Comunes y externos"]
