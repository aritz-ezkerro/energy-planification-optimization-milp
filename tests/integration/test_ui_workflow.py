"""Pages of the guided workflow (ADR 0008) with Streamlit's AppTest."""

import importlib
import sys
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from milp_energy import api
from milp_energy.scenarios import diagram as dg

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

SPEC: dict[str, Any] = {
    "entities": [
        {
            "id": "residencial_a",
            "name": "Residencial A",
            "units": 25,
            "consumptions": [
                {
                    "id": "electricidad",
                    "name": "Electricidad",
                    "carrier": "electricity",
                    "annual": "3.5 MWh",
                    "profile": "unifamiliar_electricidad",
                },
                {
                    "id": "calefaccion",
                    "name": "Calefacción",
                    "carrier": "heat_lt",
                    "annual": "9 MWh",
                    "profile": "unifamiliar_calefaccion",
                },
            ],
        },
        {
            "id": "servicios",
            "name": "Servicios",
            "consumptions": [
                {
                    "id": "calor",
                    "name": "Calor",
                    "carrier": "heat_lt",
                    "annual": "40 MWh",
                    "profile": "unifamiliar_calefaccion",
                }
            ],
        },
    ]
}


@pytest.fixture
def projects_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(importlib.import_module("ui_state"), "PROJECTS_DIR", tmp_path)
    return tmp_path


def designed_project(base: Path, *, periods: int = 8760) -> tuple[Path, Path]:
    """Project whose current scenario has consumptions and a complete design."""
    root = api.create_blank_project(base, name="Proyecto UI", lifetime_years=25)
    scenario = api.scenario_file(root, "actual")
    assert api.apply_consumptions(scenario, SPEC) == []
    diagram = dg.merge_by_carrier(api.load_diagram(scenario), "heat_lt")
    el_bus = next(b for b, c in diagram.buses().items() if c == "electricity")
    heat_bus = next(b for b, c in diagram.buses().items() if c == "heat_lt")
    diagram, grid = dg.add_block(diagram, "grid_el")
    diagram.block(grid).data.pop("max_power", None)
    diagram = dg.connect(diagram, grid, el_bus)
    diagram, heater = dg.add_block(diagram, "electric_heater")
    diagram.block(heater).data["capacity"] = {"invest": True, "max": "10 MW"}
    diagram = dg.connect(diagram, el_bus, heater)
    diagram = dg.connect(diagram, heater, heat_bus)
    assert api.save_diagram(scenario, diagram)[0]
    if periods != 8760:
        raw = api.load_scenario_raw(scenario)
        raw["time"] = {**raw.get("time", {}), "periods": periods}
        assert api.save_scenario_raw(scenario, raw)[0]
        assert api.apply_consumptions(scenario, SPEC) == []  # series cut to the horizon
    api.set_unconstrained(root, "actual", on=True)  # Restricciones needs an explicit choice
    return root, scenario


def _app(project: Path | None = None, page: str = "inicio", **state: Any) -> AppTest:
    at = AppTest.from_file(str(APP / "streamlit_app.py"), default_timeout=90)
    if project is not None:
        at.session_state["project"] = str(project)
    for key, value in state.items():
        at.session_state[key] = value
    at.switch_page(f"views/{page}.py")
    return at.run()


def _button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


def _texts(at: AppTest) -> str:
    return " ".join(
        [m.value for m in at.markdown]
        + [c.value for c in at.caption]
        + [w.value for w in at.warning]
        + [i.value for i in at.info]
        + [t.value for t in at.title]
    )


def test_home_has_only_the_start_button() -> None:
    at = _app()
    assert not at.exception, at.exception
    assert [b.label for b in at.button] == ["Empezar"]
    assert f"v{api.app_version()}" in _texts(at)
    assert api.app_version() == ".".join(api.__version__.split(".")[:2])
    assert not at.sidebar.markdown  # no project context, tabs or settings on the home page


def test_create_a_new_project(projects_dir: Path) -> None:
    at = _app(page="proyectos")
    assert not at.exception, at.exception
    at.text_input[0].input("Barrio Norte")
    _button(at, "Crear proyecto").click().run()
    assert not at.exception, at.exception
    root = projects_dir / "barrio_norte"
    settings = api.read_settings(root)
    assert settings.name == "Barrio Norte" and settings.lifetime == 25
    assert at.session_state["project"] == str(root)
    assert [e.title for e in api.list_scenario_entries(root)] == ["Escenario actual"]


def test_reference_project_is_copied(projects_dir: Path) -> None:
    root = api.create_from_reference(projects_dir, "community", name="Comunidad Sur")
    assert root.name == "comunidad_sur"
    copy = api.create_from_reference(projects_dir, str(root), name="Copia")
    raw = api.load_scenario_raw(api.scenario_file(copy, "actual"))
    raw["description"] = "cambiada"
    assert api.save_scenario_raw(api.scenario_file(copy, "actual"), raw)[0]
    original = api.load_scenario_raw(api.scenario_file(root, "actual"))
    assert original["description"] != "cambiada"  # the original is not modified
    assert not (copy / "results").exists() or not any((copy / "results").iterdir())
    states = api.step_states(root, api.scenario_file(root, "actual"), record=False)
    assert states["consumos"].done and states["diseno"].done, states["diseno"].missing


def test_open_project_lists_and_opens(projects_dir: Path) -> None:
    root, _ = designed_project(projects_dir)
    at = _app(page="proyectos")
    _button(at, "Abrir").click().run()
    assert not at.exception, at.exception
    assert at.session_state["project"] == str(root)


@pytest.mark.parametrize(
    "page",
    ["proyecto", "escenarios", "consumos", "diseno", "restricciones", "variabilidad", "ejecutar"],
)
def test_pages_render(tmp_path: Path, page: str) -> None:
    root, _ = designed_project(tmp_path)
    at = _app(root, page)
    assert not at.exception, at.exception
    assert "Siguiente" in " ".join(b.label for b in at.button) or page == "ejecutar"


def test_locked_steps_say_what_to_do(tmp_path: Path) -> None:
    root = api.create_blank_project(tmp_path, name="Vacío", lifetime_years=20)
    for page in ("diseno", "restricciones", "ejecutar", "resultados", "comparar"):
        at = _app(root, page)
        assert not at.exception, at.exception
        assert any("Completa" in w.value for w in at.warning), page
    states = api.step_states(root, api.scenario_file(root, "actual"), record=False)
    assert states["consumos"].unlocked and not states["diseno"].unlocked
    at = _app(root, "consumos")
    assert _button(at, "Siguiente: Diseño del sistema").disabled


def test_scenarios_page_creates_and_duplicates(tmp_path: Path) -> None:
    root, _ = designed_project(tmp_path)
    at = _app(root, "escenarios")
    _button(at, "Nuevo escenario").click().run()
    form_title = next(t for t in at.text_input if t.placeholder.startswith("p. ej. Escenario"))
    form_title.input("Futuro 2030")
    next(s for s in at.selectbox if s.label == "Punto de partida").set_value("actual")
    _button(at, "Crear escenario").click().run()
    assert not at.exception, at.exception
    entries = {e.id: e for e in api.list_scenario_entries(root)}
    assert set(entries) == {"actual", "futuro_2030"}
    assert at.session_state["scenario"] == "futuro_2030"
    copy = api.load_consumptions(entries["futuro_2030"].path)
    assert [e.id for e in copy.entities] == ["residencial_a", "servicios"]


def test_consumption_page_adds_an_entity(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path)
    at = _app(root, "consumos")
    name = next(t for t in at.text_input if t.placeholder.startswith("p. ej. Residencial"))
    name.input("Oficinas")
    _button(at, "Añadir entidad").click().run()
    assert not at.exception, at.exception
    assert [e.name for e in api.load_consumptions(scenario).entities][-1] == "Oficinas"
    # an entity without consumptions keeps the step incomplete
    assert api.step_states(root, scenario, record=False)["consumos"].status == api.INCOMPLETE


def test_design_page_merges_and_dissolves_buses(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path)
    group = next(b for b in api.load_diagram(scenario).buses() if b.startswith("grupo_"))
    at = _app(root, "diseno")
    _button(at, "Disolver").click().run()
    assert not at.exception, at.exception
    diagram = api.load_diagram(scenario)
    assert not dg.is_group(diagram, group)
    assert len([c for c in diagram.buses().values() if c == "heat_lt"]) == 2


def test_constraints_page_saves_budget(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path)
    at = _app(root, "restricciones")
    assert any("sin restricciones" in i.value.lower() for i in at.info)
    budget = next(t for t in at.number_input if t.label.startswith("Presupuesto"))
    assert budget.label.endswith("(EUR)")  # the unit is imposed, not typed
    budget.set_value(2000000.0)
    _button(at, "Guardar").click().run()
    assert not at.exception, at.exception
    raw = api.load_scenario_raw(scenario)
    assert raw["constraints"]["max_investment"] == "2e+06 EUR"
    assert not api.is_unconstrained(root, "actual")  # a constraint undoes «Sin restricciones»


def test_variability_page_adds_a_case(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path)
    at = _app(root, "variabilidad")
    parameters = api.variability_parameters(scenario)
    key = next(k for k in parameters if k.endswith(".price"))
    at.selectbox[0].set_value(key)
    at.number_input[0].set_value(-50.0)
    _button(at, "Añadir caso").click().run()
    assert not at.exception, at.exception
    (view,) = api.variability_cases(scenario)
    assert view.case.parameter == key and view.case.percent == -50
    assert view.name.endswith("_-50")


@pytest.mark.solver
@pytest.mark.slow
def test_results_and_comparison_pages(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, periods=48)
    summary = api.run_scenario(scenario)
    assert str(summary.status) == "succeeded", summary.message
    key = next(k for k in api.variability_parameters(scenario) if k.endswith(".price"))
    view = api.add_variability_case(scenario, key, 20)
    api.run_scenario(api.materialise_case(scenario, view.name), variant=view.name)
    at = _app(root, "resultados")
    assert not at.exception, at.exception
    assert "Inversión inicial (EUR)" in [m.label for m in at.metric]
    html = " ".join(h.proto.body for h in at.get("html"))
    for text in ("Coste anual del sistema", "Parte renovable", "Capacidad instalada"):
        assert text in html, text
    assert "Mix de suministro" in html
    at.segmented_control[0].set_value("Resultados de variabilidad").run()
    assert not at.exception, at.exception
    at = _app(root, "comparar")
    assert not at.exception, at.exception
    assert any("Escenario actual" in str(d.value) for d in at.dataframe) or at.multiselect
