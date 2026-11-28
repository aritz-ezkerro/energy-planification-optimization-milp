"""Step gating (api.step_states) and the new navigation: Proyecto -> Entradas -> Escenario -> ..."""

import importlib
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from streamlit.testing.v1 import AppTest

from milp_energy import api
from milp_energy.scenarios.templates import synthetic_timeseries, template_scenario

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


def _status(states: dict[str, api.StepState]) -> dict[str, tuple[str, bool]]:
    return {k: (s.status, s.unlocked) for k, s in states.items()}


def test_without_project_only_the_first_step_is_open() -> None:
    states = api.step_states(None)
    assert states["proyecto"].status == api.PENDING and states["proyecto"].unlocked
    assert not any(s.unlocked for k, s in states.items() if k != "proyecto")
    assert states["entradas"].blocked_by == "Proyecto"


def test_empty_project_waits_for_inputs(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root)
    states = api.step_states(root)
    assert states["proyecto"].status == api.COMPLETE
    assert states["entradas"].status == api.PENDING and states["entradas"].unlocked
    assert not states["escenario"].unlocked
    assert states["escenario"].blocked_by == "Entradas"


def test_inputs_need_demand_resource_and_price(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root)
    table = synthetic_timeseries("community")
    table.data = table.data.drop(columns=["price_import", "price_export"])
    for column in ("price_import", "price_export"):
        del table.meta.columns[column]
    api.save_timeseries(table, root / "timeseries" / "base.parquet")
    state = api.step_states(root)["entradas"]
    assert state.status == api.INCOMPLETE
    assert state.missing == ["falta una serie con un precio (price_*)"]
    api.restore_default_series(root)
    assert api.step_states(root)["entradas"].status == api.COMPLETE


def test_default_project_is_ready_to_run(tmp_path: Path) -> None:
    """With every default, Proyecto, Entradas and Escenario are complete in one click."""
    root = tmp_path / "p"
    api.create_project(root, template="community")
    scenario = root / "scenarios" / "base.yaml"
    states = api.step_states(root, scenario)
    assert _status(states) == {
        "proyecto": (api.COMPLETE, True),
        "entradas": (api.COMPLETE, True),
        "escenario": (api.COMPLETE, True),
        "ejecutar": (api.PENDING, True),
        "resultados": (api.PENDING, False),
        "comparar": (api.PENDING, False),
    }


def test_editing_an_earlier_input_invalidates_later_steps(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root, template="community")
    scenario = root / "scenarios" / "base.yaml"
    assert api.step_states(root, scenario)["escenario"].status == api.COMPLETE
    # Entradas changes: the heat demand column disappears from the series
    table = api.load_timeseries_file(root / "timeseries" / "base.parquet")
    table.data = table.data.drop(columns=["demand_heat"])
    del table.meta.columns["demand_heat"]
    api.save_timeseries(table, root / "timeseries" / "base.parquet")
    states = api.step_states(root, scenario)
    assert states["entradas"].status == api.COMPLETE  # still has a demand, a resource, a price
    assert states["escenario"].status == api.INCOMPLETE
    assert "timeseries/base.parquet" in states["escenario"].changed
    assert any("demand_heat" in m for m in states["escenario"].missing)
    assert not states["ejecutar"].unlocked


def test_diagram_round_trip_through_files(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root, template="community")
    scenario = root / "scenarios" / "base.yaml"
    before = scenario.read_text(encoding="utf-8")
    diagram = api.load_diagram(scenario)
    diagram, block_id = api.dg.add_block(diagram, "battery")
    saved, report = api.save_diagram(scenario, diagram)
    assert saved and report.ok
    assert scenario.read_text(encoding="utf-8") == before  # the draft is not in the YAML
    layout = yaml.safe_load(api.diagram_layout_path(scenario).read_text(encoding="utf-8"))
    assert [d["id"] for d in layout["drafts"]] == [block_id]
    assert api.step_states(root, scenario)["escenario"].status == api.INCOMPLETE
    assert api.list_scenarios(root) == [scenario]  # layouts are not scenarios
    api.restore_default_scenario(scenario)
    assert not api.diagram_layout_path(scenario).exists()
    assert api.load_scenario_raw(scenario) == template_scenario("community")


# --- pages (AppTest) ---------------------------------------------------------------------------


@pytest.fixture
def projects_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(importlib.import_module("ui_state"), "PROJECTS_DIR", tmp_path)
    return tmp_path


def _page(name: str, project: Path, **state: Any) -> AppTest:
    at = AppTest.from_file(str(APP / "pages" / name), default_timeout=60)
    at.session_state["project"] = str(project)
    for key, value in state.items():
        at.session_state[key] = value
    return at.run()


@pytest.mark.parametrize(
    ("page", "blocker"),
    [("escenario.py", "Entradas"), ("ejecutar.py", "Escenario"), ("resultados.py", "Ejecutar")],
)
def test_locked_pages_say_what_to_complete(tmp_path: Path, page: str, blocker: str) -> None:
    root = tmp_path / "p"
    api.create_project(root)  # no series: Entradas pending
    at = _page(page, root)
    assert not at.exception, at.exception
    assert next(w.value for w in at.warning) == f"Completa «{blocker}» para continuar."
    assert not at.title or at.title[0].value != page  # the page stopped before its content


def test_inputs_page_merges_series_and_catalogue(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root)
    at = _page("entradas.py", root)
    assert not at.exception, at.exception
    assert at.title[0].value == "Entradas"
    labels = [t.label for t in at.tabs]
    assert labels[0] == "Series temporales"
    expected = {
        "Catálogo de tecnologías",
        "Ver series",
        "Importar CSV/Excel",
        "Tecnologías",
        "YAML",
    }
    assert expected <= set(labels)
    next(b for b in at.button if b.label == "Usar series por defecto").click().run()
    assert not at.exception, at.exception
    assert api.step_states(root)["entradas"].status == api.COMPLETE


def test_scenario_page_has_the_new_tabs_and_edits_the_diagram(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root, template="community")
    scenario = root / "scenarios" / "base.yaml"
    at = _page("escenario.py", root)
    assert not at.exception, at.exception
    assert [t.label for t in at.tabs][:5] == [
        "General",
        "Diagrama",
        "Variantes",
        "Barridos",
        "YAML",
    ]
    assert not {"Buses", "Componentes", "Topología"} & {t.label for t in at.tabs}
    assert any("Diagrama completo" in s.value for s in at.success)
    # add a block and connect it without drag and drop
    next(s for s in at.selectbox if s.label == "Añadir bloque").set_value("grid_export")
    next(b for b in at.button if b.label == "Añadir").click().run()
    assert not at.exception, at.exception
    layout = yaml.safe_load(api.diagram_layout_path(scenario).read_text(encoding="utf-8"))
    assert [d["id"] for d in layout["drafts"]] == ["venta_red"]
    next(s for s in at.selectbox if s.label == "Conectar desde").set_value("venta_red")
    next(s for s in at.selectbox if s.label == "hasta").set_value("bus_elec_serv")
    next(b for b in at.button if b.label == "Conectar").click().run()
    assert not at.exception, at.exception
    component = next(
        c for c in api.load_scenario_raw(scenario)["components"] if c["id"] == "venta_red"
    )
    assert component["bus"] == "bus_elec_serv"
    assert api.step_states(root, scenario)["escenario"].status == api.COMPLETE


def test_scenario_page_edits_a_selected_block(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root, template="community")
    scenario = root / "scenarios" / "base.yaml"
    at = _page("escenario.py", root, diagram_selected="pv_individual")
    assert not at.exception, at.exception
    maximum = next(t for t in at.text_input if t.label == "Máximo nuevo (MW)")
    maximum.set_value("250 kW")
    next(b for b in at.button if b.label == "Guardar bloque").click().run()
    assert not at.exception, at.exception
    pv = next(
        c for c in api.load_scenario_raw(scenario)["components"] if c["id"] == "pv_individual"
    )
    assert pv["capacity"]["max"] == "250 kW"
    assert pv["bus"] == "bus_elec_res"  # the connection is kept


def test_project_page_creates_the_default_project(projects_dir: Path) -> None:
    at = AppTest.from_file(str(APP / "pages" / "proyecto.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    next(b for b in at.button if b.label == "Crear proyecto").click().run()  # all defaults
    assert not at.exception, at.exception
    root = projects_dir / "mi_proyecto"
    states = api.step_states(root, root / "scenarios" / "base.yaml", record=False)
    assert states["escenario"].status == api.COMPLETE
    assert states["ejecutar"].unlocked
