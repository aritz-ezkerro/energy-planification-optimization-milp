"""Pages of the guided workflow (ADR 0008) with Streamlit's AppTest."""

import copy
import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from milp_energy import api
from milp_energy.scenarios import cells as cl
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios import subtypes
from tests.conftest import GUIDED_SPEC, designed_project

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


@pytest.fixture
def projects_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(importlib.import_module("ui_state"), "PROJECTS_DIR", tmp_path)
    return tmp_path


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
    assert api.app_version() == "0.3"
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
    entities = api.load_consumptions(api.scenario_file(root, "actual")).entities
    assert entities[0].sector == "domestico"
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


def test_consumption_page_saves_sector_type_and_roof(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path)
    at = _app(root, "consumos")
    next(s for s in at.selectbox if s.label == "Sector").set_value("domestico").run()
    next(s for s in at.selectbox if s.label == "Tipo de edificio").set_value("unifamiliar")
    next(n for n in at.number_input if n.label.startswith("Cubierta")).set_value(500.0)
    next(b for b in at.button if b.label == "Guardar entidad").click().run()
    assert not at.exception, at.exception
    entity = api.load_consumptions(scenario).entities[0]
    assert (entity.sector, entity.building_type) == ("domestico", "unifamiliar")
    assert entity.roof_area_m2 == pytest.approx(500.0)
    assert {"Doméstico", "Sin clasificar"} <= {s.value for s in at.subheader}


def test_consumption_page_keeps_circuit_and_roof_precision(tmp_path: Path) -> None:
    spec = copy.deepcopy(GUIDED_SPEC)
    spec["entities"][0]["roof_area_m2"] = "338968.02 m**2"
    spec["entities"][0]["consumptions"][1]["circuit"] = "Gas natural"
    root, scenario = designed_project(tmp_path)
    assert api.apply_consumptions(scenario, spec) == []
    at = _app(root, "consumos")
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    entity = api.load_consumptions(scenario).entities[0]
    assert [c.circuit for c in entity.consumptions] == [None, "Gas natural"]
    assert entity.roof_area_m2 == 338968.02


def test_consumption_page_transport_has_no_building_fields(tmp_path: Path) -> None:
    spec = copy.deepcopy(GUIDED_SPEC)
    spec["entities"][0].update(
        sector="domestico", building_type="unifamiliar", roof_area_m2="500 m**2"
    )
    root, scenario = designed_project(tmp_path)
    assert api.apply_consumptions(scenario, spec) == []
    at = _app(root, "consumos")
    next(s for s in at.selectbox if s.label == "Sector").set_value("transporte").run()
    # only the second entity and the new-entity block keep the building widgets
    assert len([s for s in at.selectbox if s.label == "Tipo de edificio"]) == 2
    assert len([n for n in at.number_input if n.label.startswith("Cubierta")]) == 1
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    entity = api.load_consumptions(scenario).entities[0]
    assert (entity.sector, entity.units) == ("transporte", 25)  # demand is not dropped
    assert entity.building_type is None and entity.roof_area_m2 is None
    assert "Transporte" in {s.value for s in at.subheader}


def test_consumption_page_delete_lists_the_equipment(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path)
    diagram, boiler = dg.add_block(api.load_diagram(scenario), "boiler")
    diagram.block(boiler).data.update(entity="residencial_a", description="Caldera de A")
    assert api.save_diagram(scenario, diagram)[0]
    at = _app(root, "consumos")
    _button(at, "Eliminar entidad").click().run()
    assert not at.exception, at.exception
    assert "Se borrarán también sus equipos: Caldera de A" in _texts(at)


def test_consumption_page_keeps_full_precision(tmp_path: Path) -> None:
    spec = copy.deepcopy(GUIDED_SPEC)
    spec["entities"][0]["roof_area_m2"] = "338968.0212345 m**2"
    spec["entities"][0]["consumptions"][0]["annual"] = "13.559894857142858 MWh"
    root, scenario = designed_project(tmp_path)
    assert api.apply_consumptions(scenario, spec) == []
    at = _app(root, "consumos")
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    entity = api.load_consumptions(scenario).entities[0]
    assert entity.consumptions[0].annual == 13.559894857142858
    assert entity.roof_area_m2 == 338968.0212345


def test_consumption_page_keeps_the_units_of_transport(tmp_path: Path) -> None:
    spec = copy.deepcopy(GUIDED_SPEC)
    spec["entities"][0]["sector"] = "transporte"  # units = 25, written by hand
    root, scenario = designed_project(tmp_path)
    assert api.apply_consumptions(scenario, spec) == []
    at = _app(root, "consumos")
    assert "× 25" in _texts(at)  # the hidden multiplier is stated
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    assert api.load_consumptions(scenario).entities[0].units == 25


@pytest.mark.parametrize(
    ("sector", "building_type", "units"),
    [("servicios", "oficina", 4), ("transporte", None, 1), (None, None, 1)],
)
def test_consumption_page_new_entity_takes_a_sector(
    tmp_path: Path, sector: str | None, building_type: str | None, units: int
) -> None:
    root, scenario = designed_project(tmp_path)
    at = _app(root, "consumos")

    def new(widgets: Any, prefix: str) -> list[Any]:
        return [w for w in widgets if str(w.key).startswith(prefix)]

    new(at.text_input, "new-name")[0].input("Nueva")
    new(at.selectbox, "new-sector")[0].set_value(sector).run()
    if sector == "transporte":
        assert not new(at.selectbox, "new-type") and not new(at.number_input, "new-units")
    elif building_type:
        new(at.selectbox, "new-type")[0].set_value(building_type)
        new(at.number_input, "new-units")[0].set_value(units)
    _button(at, "Añadir entidad").click().run()
    assert not at.exception, at.exception
    entity = api.load_consumptions(scenario).entities[-1]
    assert (entity.name, entity.sector, entity.building_type, entity.units) == (
        "Nueva",
        sector,
        building_type,
        units,
    )
    assert new(at.text_input, "new-name")[0].value == ""  # the block is cleared


SUBTYPE_SPEC = copy.deepcopy(GUIDED_SPEC)
SUBTYPE_SPEC["entities"][0] |= {
    "sector": "domestico",
    "building_type": "unifamiliar",
    "subtypes": [
        {"id": "gas_natural", "name": "Gas natural", "units": 15},
        {"id": "gasoleo", "name": "Gasóleo", "units": 10},
    ],
}


def _with_gas_supply(scenario: Path) -> None:
    diagram, bus = dg.add_block(api.load_diagram(scenario), "bus_gas")
    diagram, supply = dg.add_block(diagram, "grid_gas")
    assert api.save_diagram(scenario, dg.connect(diagram, supply, bus))[0]


def _subtype_editor_key(at: AppTest) -> str:
    keys = [str(e.key) for e in at.data_editor if str(e.key).endswith("-subtypes")]
    assert len(keys) == 1, keys
    return keys[0]


def test_consumos_subtype_table_saves_into_spec(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    _with_gas_supply(scenario)
    at = _app(root, "consumos")
    split = [t for t in at.toggle if t.label == "Dividir en subtipos"]
    assert len(split) == 2 and not split[0].value  # one per building entity, off
    split[0].set_value(True).run()
    assert not at.exception, at.exception
    at.session_state[_subtype_editor_key(at)] = {
        "edited_rows": {},
        "added_rows": [
            {
                "Nombre": "Gas natural",
                "Sistema existente": "gas_boiler",
                "Combustible": "bus_gas",
                "Edificios": 15,
                "Potencia existente": 40.0,
                "Unidad de potencia": "kW",
            },
            {"Nombre": "Gasóleo", "Edificios": 10},
        ],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception, at.exception
    assert "Los subtipos suman 25 de 25 edificios" in _texts(at)
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    entity = api.load_consumptions(scenario).entities[0]
    assert [(s.id, s.name, s.units) for s in entity.subtypes] == [
        ("gas_natural", "Gas natural", 15),
        ("gasoleo", "Gasóleo", 10),
    ]
    gas, oil = entity.subtypes
    assert (gas.heating, gas.fuel_bus, gas.existing_power) == ("gas_boiler", "bus_gas", 0.04)
    assert (oil.heating, oil.fuel_bus, oil.existing_power) == (None, None, None)
    assert "caldera_residencial_a_gas_natural" in api.load_diagram(scenario).managed_equipment
    # a second save without edits keeps the subtypes as they are (the table round-trips)
    at = _app(root, "consumos")
    assert next(t for t in at.toggle if t.label == "Dividir en subtipos").value
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    assert api.load_consumptions(scenario).entities[0].subtypes == entity.subtypes


def test_consumos_subtype_sum_mismatch_blocks_save_with_message(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SPEC)
    before = api.dump_consumptions(api.load_consumptions(scenario))
    at = _app(root, "consumos")
    assert "Los subtipos suman 25 de 25 edificios" in _texts(at)
    units = next(n for n in at.number_input if n.label == "Número de edificios")
    units.set_value(30).run()
    assert not at.exception, at.exception
    assert "Los subtipos suman 25 de 30 edificios" in _texts(at)  # follows the new N
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    errors = " ".join(e.value for e in at.error)
    assert "Los subtipos suman 25 de 30 edificios" in errors
    assert "corrige los edificios de los subtipos o el número de edificios" in errors
    assert api.dump_consumptions(api.load_consumptions(scenario)) == before  # nothing saved


def _split_toggle(at: AppTest) -> Any:
    return next(t for t in at.toggle if t.label == "Dividir en subtipos")


def test_consumos_split_on_without_rows_is_not_left_pending(tmp_path: Path) -> None:
    root, _scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "consumos")
    _split_toggle(at).set_value(True).run()
    assert not at.exception, at.exception
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    label = at.expander[0].label
    assert "cambios sin guardar" not in label and "guardado y aplicado" in label


def test_consumos_split_on_warns_about_designed_equipment(tmp_path: Path) -> None:
    root, _scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "consumos")
    assert "hay que reconectar al bus de cada subtipo" not in _texts(at)
    _split_toggle(at).set_value(True).run()
    assert not at.exception, at.exception
    assert "hay que reconectar al bus de cada subtipo en «Diseño»" in _texts(at)


def test_consumos_split_off_warns_before_deleting_subtypes(tmp_path: Path) -> None:
    root, _scenario = designed_project(tmp_path, spec=SUBTYPE_SPEC)
    at = _app(root, "consumos")
    assert "se eliminarán los subtipos" not in _texts(at)
    _split_toggle(at).set_value(False).run()
    assert not at.exception, at.exception
    assert "Al guardar se eliminarán los subtipos y sus calderas automáticas" in _texts(at)


def test_consumos_subtype_names_colliding_as_circuits_are_refused_in_view(
    tmp_path: Path,
) -> None:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SPEC)
    before = api.dump_consumptions(api.load_consumptions(scenario))
    at = _app(root, "consumos")
    at.session_state[_subtype_editor_key(at)] = {
        "edited_rows": {1: {"Nombre": "gas-natural"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    errors = " ".join(e.value for e in at.error)
    assert "«Gas natural» y «gas-natural»" in errors
    assert api.dump_consumptions(api.load_consumptions(scenario)) == before
    assert not at.warning or "guardado, pero" not in " ".join(w.value for w in at.warning)


def test_consumos_banner_says_not_saved_when_the_spec_is_rejected(tmp_path: Path) -> None:
    root, _scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    message = {"what": "Entidad «X»", "problems": ["entities.0: mal"], "written": False}
    at = _app(root, "consumos", consumption_message=message)
    assert not at.exception, at.exception
    shown = " ".join([e.value for e in at.error] + [w.value for w in at.warning])
    assert "Entidad «X»: no guardado" in shown and "guardado, pero" not in shown


def test_apply_consumptions_checked_tells_rejected_from_written(tmp_path: Path) -> None:
    _root, scenario = designed_project(tmp_path, spec=SUBTYPE_SPEC)
    path = scenario.parent / "consumptions" / f"{scenario.stem}.yaml"
    before = path.read_text(encoding="utf-8")
    bad = copy.deepcopy(SUBTYPE_SPEC)
    bad["entities"][0]["subtypes"][1]["name"] = "gas-natural"  # same circuit as «Gas natural»
    result = api.apply_consumptions_checked(scenario, bad)
    assert result.problems and not result.written
    assert path.read_text(encoding="utf-8") == before
    incomplete = copy.deepcopy(SUBTYPE_SPEC)
    incomplete["entities"][0]["consumptions"][0]["profile"] = "no_existe"
    result = api.apply_consumptions_checked(scenario, incomplete)
    assert result.problems and result.written


def test_consumos_fuel_column_defaults_to_the_only_fuel_bus(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SPEC)
    at = _app(root, "consumos")
    editor = next(e for e in at.data_editor if str(e.key).endswith("-subtypes"))
    columns = json.loads(editor.proto.columns)
    assert "default" not in columns["Combustible"]  # no fuel bus yet: nothing proposed
    _with_gas_supply(scenario)
    at = _app(root, "consumos")
    editor = next(e for e in at.data_editor if str(e.key).endswith("-subtypes"))
    columns = json.loads(editor.proto.columns)
    assert columns["Combustible"]["default"] == "bus_gas"


def test_consumos_without_subtypes_unchanged(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    path = scenario.parent / "consumptions" / f"{scenario.stem}.yaml"
    assert path.is_file()
    before = api.dump_consumptions(api.load_consumptions(scenario))
    at = _app(root, "consumos")
    assert not [e for e in at.data_editor if str(e.key).endswith("-subtypes")]  # hidden
    assert "Los subtipos suman" not in _texts(at)
    _button(at, "Guardar entidad").click().run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    assert api.dump_consumptions(api.load_consumptions(scenario)) == before
    assert "subtypes" not in path.read_text(encoding="utf-8")
    assert "guardado y aplicado" in " ".join(s.value for s in at.success)


def test_design_page_merges_and_dissolves_buses(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path)
    group = next(b for b in api.load_diagram(scenario).buses() if b.startswith("grupo_"))
    at = _app(root, "diseno")
    _button(at, "Disolver").click().run()
    assert not at.exception, at.exception
    diagram = api.load_diagram(scenario)
    assert not dg.is_group(diagram, group)
    assert len([c for c in diagram.buses().values() if c == "heat_lt"]) == 2


def test_design_page_dissolves_a_recreated_group_again(tmp_path: Path) -> None:
    """Every manual click is a new action: dissolving a group with the same id twice works."""
    root, scenario = designed_project(tmp_path)
    group = next(b for b in api.load_diagram(scenario).buses() if b.startswith("grupo_"))
    at = _app(root, "diseno")
    _button(at, "Disolver").click().run()
    assert not at.exception, at.exception
    at.multiselect(key="cell-network:cells").set_value(["residencial_a", "servicios"]).run()
    _button(at, "Conectar a la red de calor").click().run()
    assert not at.exception, at.exception
    assert dg.is_group(api.load_diagram(scenario), group)  # the same id comes back
    _button(at, "Disolver").click().run()
    assert not at.exception, at.exception
    assert not dg.is_group(api.load_diagram(scenario), group)


SECTOR_SPEC = copy.deepcopy(GUIDED_SPEC)
SECTOR_SPEC["entities"][0] |= {"sector": "domestico", "building_type": "unifamiliar"}


def test_design_top_level_shows_the_cells_and_the_heat_network(tmp_path: Path) -> None:
    root, _scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "diseno")
    assert not at.exception, at.exception
    labels = [t.label for t in at.tabs]
    assert {"Conexiones", "Series de suministro", "Catálogo de tecnologías"} <= set(labels)
    assert "Celdas" not in labels
    assert "design_scope" not in at.session_state
    assert not [s for s in at.selectbox if s.label == "Equipo"]  # no add form at the top
    assert any(m.label == "Celdas conectadas" for m in at.multiselect)
    assert not [b for b in at.button if b.label == "Volver"]


def test_design_top_level_opens_a_cell_without_the_canvas(tmp_path: Path) -> None:
    """Keyboard alternative to clicking a cell: a list of the cells and «Abrir»."""
    root, _scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "diseno")
    assert not at.exception, at.exception
    table = next(d for d in at.dataframe if "Celda" in d.value.columns)
    assert list(table.value.columns) == ["Celda", "Edificios", "Equipos", "Estado"]
    assert "Residencial A" in list(table.value["Celda"])
    chooser = at.selectbox(key="design-open:cell")
    assert chooser.options[-1] == "Comunes y externos"
    chooser.set_value("residencial_a").run()
    _button(at, "Abrir").click().run()
    assert not at.exception, at.exception
    assert at.session_state["design_scope"] == "residencial_a"
    assert [b for b in at.button if b.label == "Volver"]


def test_design_cell_level_adds_equipment_to_the_cell(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "diseno", design_scope="residencial_a")
    assert not at.exception, at.exception
    assert any("Región › Doméstico › **Residencial A**" in m.value for m in at.markdown)
    assert [s.key for s in at.selectbox if s.label == "Equipo"] == ["cell-add:residencial_a:preset"]
    at.selectbox(key="cell-add:residencial_a:preset").set_value("heat_pump").run()
    _button(at, "Añadir a «Residencial A»").click().run()
    assert not at.exception, at.exception
    tagged = [
        b for b in api.load_diagram(scenario).blocks if b.data.get("entity") == "residencial_a"
    ]
    assert [b.kind for b in tagged] == ["heat_pump"]
    # the selector only offers the blocks of this cell, and the new one is selected
    selector = at.selectbox(key="diagram_selected")
    assert selector.value == tagged[0].id
    owners = api.cell_owners(scenario, api.load_diagram(scenario))
    assert len(selector.options) == sum(o == "residencial_a" for o in owners.values())
    _button(at, "Volver").click().run()
    assert not at.exception, at.exception
    assert at.session_state["diagram_selected"] is None  # the selection does not leak
    assert not [b for b in at.button if b.label == "Volver"]


def test_design_block_added_from_the_canvas_is_born_in_its_cell(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    pending = {"preset": "electric_heater", "index": None}
    at = _app(root, "diseno", design_scope="residencial_a", diagram_pending_add=pending)
    assert not at.exception, at.exception
    capacity = next(c for c in at.checkbox if c.label == "Se puede invertir")
    capacity.check().run()
    maximum = next(n for n in at.number_input if n.label.startswith("Máximo nuevo"))
    maximum.set_value(1.0).run()
    _button(at, "Añadir al diagrama").click().run()
    assert not at.exception, at.exception
    diagram = api.load_diagram(scenario)
    heaters = [b for b in diagram.blocks if b.kind == "electric_heater"]
    born = [b for b in heaters if b.data.get("entity") == "residencial_a"]
    assert len(born) == 1, [b.data for b in heaters]
    assert born[0].data.get("output")  # connected to the heat bus of the cell


def test_design_scope_of_a_deleted_entity_falls_back_to_the_top(tmp_path: Path) -> None:
    root, _scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "diseno", design_scope="ya_no_existe", diagram_selected="ya_no_existe")
    assert not at.exception, at.exception
    assert "design_scope" not in at.session_state
    assert not [b for b in at.button if b.label == "Volver"]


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


def test_results_and_comparison_show_solutions_per_building(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, periods=48, spec=SECTOR_SPEC)
    summary = api.run_scenario(scenario)
    assert str(summary.status) == "succeeded", summary.message
    at = _app(root, "resultados")
    assert not at.exception, at.exception
    assert "Soluciones por edificio" in [s.value for s in at.subheader]
    at = _app(root, "comparar")
    assert not at.exception, at.exception
    assert "Por celda" in [t.label for t in at.tabs]


SUBTYPE_SECTOR_SPEC = copy.deepcopy(SUBTYPE_SPEC)


def _subtype_bus(scenario: Path, subtype_id: str) -> str:
    entity = api.load_consumptions(scenario).entities[0]
    subtype = next(s for s in entity.subtypes if s.id == subtype_id)
    bus = subtypes.resolve_bus(api.load_diagram(scenario), subtypes.heat_bus_id(entity, subtype))
    assert bus is not None
    return bus


def _peak(scenario: Path, subtype_id: str) -> float:
    profiles = api.load_profiles(scenario.parent.parent)
    spec = api.load_consumptions(scenario)
    return subtypes.peak_heat_mw(spec, profiles, "residencial_a", subtype_id)


def _mw(value: Any) -> float:
    return float(str(value).removesuffix(" MW"))


def test_diseno_add_equipment_to_subtype(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    at = _app(root, "diseno", design_scope="residencial_a")
    assert not at.exception, at.exception
    chooser = at.selectbox(key="cell-add:residencial_a:subtype")
    assert chooser.options == ["Todo el tipo", "Gas natural", "Gasóleo"] and chooser.value is None
    at.selectbox(key="cell-add:residencial_a:preset").set_value("heat_pump").run()
    at.selectbox(key="cell-add:residencial_a:subtype").set_value("gasoleo").run()
    assert not at.exception, at.exception
    _button(at, "Añadir a «Residencial A»").click().run()
    assert not at.exception, at.exception
    diagram = api.load_diagram(scenario)
    (pump,) = [b for b in diagram.blocks if b.kind == "heat_pump"]
    assert (pump.data["entity"], pump.data["subtype"]) == ("residencial_a", "gasoleo")
    assert pump.data["output"] == _subtype_bus(scenario, "gasoleo")
    assert pump.data["capacity"]["invest"] is True
    assert _mw(pump.data["capacity"]["max"]) == pytest.approx(_peak(scenario, "gasoleo"), rel=1e-6)
    # the cell shows the new line with the name of its subtype
    tables = " ".join(str(d.value.to_dict()) for d in at.dataframe)
    assert "Gasóleo" in tables


def _add_pump_to_subtype(scenario: Path, subtype_id: str) -> str:
    diagram = api.load_diagram(scenario)
    ports = {
        port: options[0]
        for port, options in api.cell_port_options(
            scenario, diagram, "residencial_a", "heat_pump", subtype_id=subtype_id
        ).items()
        if options
    }
    diagram, pump = api.add_cell_block(
        scenario, diagram, "residencial_a", "heat_pump", ports, subtype_id=subtype_id
    )
    assert api.save_diagram(scenario, diagram)[0]
    return pump


def test_renaming_a_subtype_carries_the_subtype_tag_of_its_equipment(tmp_path: Path) -> None:
    _root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    pump = _add_pump_to_subtype(scenario, "gasoleo")
    spec = copy.deepcopy(SUBTYPE_SECTOR_SPEC)
    spec["entities"][0]["subtypes"][1]["name"] = "Propano"  # id kept: a rename
    assert api.apply_consumptions(scenario, spec) == []
    entity = api.load_consumptions(scenario).entities[0]
    assert [s.id for s in entity.subtypes] == ["gas_natural", "propano"]
    data = api.load_diagram(scenario).block(pump).data
    assert (data["entity"], data["subtype"]) == ("residencial_a", "propano")
    assert data["output"] == _subtype_bus(scenario, "propano")
    cell = next(c for c in api.design_cells(scenario) if c.key == "residencial_a")
    (line,) = [ln for ln in cell.equipment if pump in ln.components]
    assert (line.subtype_id, line.subtype) == ("propano", "Propano")


def test_renaming_an_entity_and_its_subtype_in_one_save_keeps_the_tags(tmp_path: Path) -> None:
    _root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    pump = _add_pump_to_subtype(scenario, "gasoleo")
    spec = copy.deepcopy(SUBTYPE_SECTOR_SPEC)
    spec["entities"][0]["name"] = "Unifamiliares"
    spec["entities"][0]["subtypes"][1]["name"] = "Propano"
    assert api.apply_consumptions(scenario, spec) == []
    entity = api.load_consumptions(scenario).entities[0]
    data = api.load_diagram(scenario).block(pump).data
    assert (data["entity"], data["subtype"]) == (entity.id, "propano")
    assert entity.id != "residencial_a"


def test_diseno_add_equipment_without_subtypes_has_no_subtype_choice(tmp_path: Path) -> None:
    root, _scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "diseno", design_scope="residencial_a")
    assert not at.exception, at.exception
    assert not [s for s in at.selectbox if str(s.key).endswith(":subtype")]


def _managed_boiler_project(tmp_path: Path) -> tuple[Path, Path, str]:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    _with_gas_supply(scenario)
    spec = copy.deepcopy(SUBTYPE_SECTOR_SPEC)
    spec["entities"][0]["subtypes"][0].update(heating="gas_boiler", fuel_bus="bus_gas")
    assert api.apply_consumptions(scenario, spec) == []
    (boiler,) = api.load_diagram(scenario).managed_equipment
    return root, scenario, boiler


def test_diseno_managed_boiler_cannot_be_saved_or_deleted(tmp_path: Path) -> None:
    root, scenario, boiler = _managed_boiler_project(tmp_path)
    before = api.load_diagram(scenario).block(boiler).data
    at = _app(root, "diseno", design_scope="residencial_a", diagram_selected=boiler)
    assert not at.exception, at.exception
    labels = [b.label for b in at.button]
    assert "Guardar bloque" not in labels and "Eliminar bloque" not in labels
    assert "se genera desde los subtipos y se edita o elimina en el paso «Consumos»" in _texts(at)
    # a pending deletion (Supr on the canvas) is refused, nothing is deleted
    at = _app(root, "diseno", design_scope="residencial_a", diagram_pending_delete=boiler)
    assert not at.exception, at.exception
    assert "Eliminar" not in [b.label for b in at.button]
    assert "se genera desde los subtipos" in " ".join(i.value for i in at.info)
    assert "diagram_pending_delete" not in at.session_state
    assert api.load_diagram(scenario).block(boiler).data == before


def test_diseno_canvas_drop_into_a_subtype(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    pending = {"preset": "heat_pump", "index": None}
    at = _app(root, "diseno", design_scope="residencial_a", diagram_pending_add=pending)
    assert not at.exception, at.exception
    at.selectbox(key="add:actual.yaml:residencial_a:heat_pump:subtype").set_value("gasoleo").run()
    assert not at.exception, at.exception
    # the screen shows what the block will be connected to: the subtype's heat bus
    port = at.selectbox(key="add:actual.yaml:residencial_a:heat_pump:gasoleo:output")
    assert port.value == _subtype_bus(scenario, "gasoleo")
    _button(at, "Añadir al diagrama").click().run()
    assert not at.exception, at.exception
    (pump,) = [b for b in api.load_diagram(scenario).blocks if b.kind == "heat_pump"]
    assert (pump.data["entity"], pump.data["subtype"]) == ("residencial_a", "gasoleo")
    assert pump.data["output"] == _subtype_bus(scenario, "gasoleo")
    assert _mw(pump.data["capacity"]["max"]) == pytest.approx(_peak(scenario, "gasoleo"), rel=1e-6)


def test_cell_tables_average_subtype_lines_over_their_buildings() -> None:
    cells_view = importlib.import_module("cells_view")
    info = cl.EntityInfo(
        "A",
        "A",
        "domestico",
        "unifamiliar",
        100,
        None,
        {},
        (cl.SubtypeInfo("gas", "Gas natural", 60), cl.SubtypeInfo("oil", "Propano", 40)),
    )
    components = [{"id": "b", "type": "boiler", "entity": "A", "output": "h", "subtype": "oil"}]
    sizes = {"b": cl.Sizing(0.0, 4.0, 8.0, "MW")}
    (cell, _common) = cl.build_cells(
        [info], components, sizes, {"b": "Caldera"}, carriers={"h": "heat_lt"}
    )
    design = cells_view.cell_table(cell)
    row = design.iloc[-1]
    assert row["Equipo"] == "Caldera · Propano (máx. 200 kW por edificio)"  # 8 MW / 40
    assert row["Media por edificio"] == cells_view.power_text(0.1)  # 4 MW / 40
    result = cells_view.result_table(cell).iloc[0]
    assert result["Media por edificio"] == cells_view.power_text(0.1)


def test_diseno_managed_boiler_connections_are_refused(tmp_path: Path) -> None:
    root, scenario, boiler = _managed_boiler_project(tmp_path)
    before = api.load_diagram(scenario).block(boiler).data
    at = _app(root, "diseno", design_scope="residencial_a")
    assert not at.exception, at.exception
    target = next(iter(api.load_diagram(scenario).buses()))
    at.session_state["diagram:src:actual.yaml"] = boiler
    at.session_state["diagram:dst:actual.yaml"] = target
    at.run()
    _button(at, "Conectar").click().run()
    assert not at.exception, at.exception
    assert "sus conexiones se editan en el paso «Consumos»" in " ".join(i.value for i in at.info)
    assert api.load_diagram(scenario).block(boiler).data == before


def test_diseno_managed_demand_can_be_reconnected(tmp_path: Path) -> None:
    """Only the managed equipment is locked: a demand generated from Consumos keeps being
    reconnectable by hand (saving Consumos respects a split network)."""
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    diagram, bus = dg.add_block(api.load_diagram(scenario), "bus_heat")
    # the cell's own heat bus: one of its demands is moved there first
    diagram = dg.connect(diagram, "dem_residencial_a_calefaccion_gas_natural", bus)
    assert api.save_diagram(scenario, diagram)[0]
    demand = "dem_residencial_a_calefaccion_gasoleo"
    assert demand in diagram.managed
    at = _app(root, "diseno", design_scope="residencial_a")
    assert not at.exception, at.exception
    at.session_state["diagram:src:actual.yaml"] = demand
    at.session_state["diagram:dst:actual.yaml"] = bus
    at.run()
    _button(at, "Conectar").click().run()
    assert not at.exception, at.exception
    assert "se genera desde" not in " ".join(i.value for i in at.info)
    assert api.load_diagram(scenario).block(demand).data["bus"] == bus


def test_diseno_side_panel_subtype_change_moves_the_heat_port(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    diagram = api.load_diagram(scenario)
    for group in list(diagram.groups):  # each subtype on its own heat bus again
        diagram = dg.split_group(diagram, group)
    assert api.save_diagram(scenario, diagram)[0]
    assert _subtype_bus(scenario, "gasoleo") != _subtype_bus(scenario, "gas_natural")
    pump = _add_pump_to_subtype(scenario, "gasoleo")
    assert api.load_diagram(scenario).block(pump).data["output"] == _subtype_bus(
        scenario, "gasoleo"
    )
    at = _app(root, "diseno", design_scope="residencial_a", diagram_selected=pump)
    assert not at.exception, at.exception
    (subtype,) = _panel_subtype(at)
    subtype.set_value("gas_natural").run()
    _button(at, "Guardar bloque").click().run()
    assert not at.exception, at.exception
    data = api.load_diagram(scenario).block(pump).data
    assert data["subtype"] == "gas_natural"
    assert data["output"] == _subtype_bus(scenario, "gas_natural")
    assert data["input"]  # the other ports keep their bus


def _panel_subtype(at: AppTest) -> list[Any]:
    return [s for s in at.selectbox if str(s.key).startswith("block:") and s.label == "Subtipo"]


def test_diseno_side_panel_subtype_follows_the_cell(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SUBTYPE_SECTOR_SPEC)
    diagram, pump = dg.add_block(api.load_diagram(scenario), "heat_pump")
    diagram.block(pump).data.update(entity="residencial_a", subtype="gasoleo")
    assert api.save_diagram(scenario, diagram)[0]
    at = _app(root, "diseno", design_scope="residencial_a", diagram_selected=pump)
    assert not at.exception, at.exception
    (subtype,) = _panel_subtype(at)
    assert subtype.value == "gasoleo"
    next(s for s in at.selectbox if s.label == "Celda").set_value("servicios").run()
    assert not at.exception, at.exception
    assert not _panel_subtype(at)  # Servicios has none
    _button(at, "Guardar bloque").click().run()
    assert not at.exception, at.exception
    data = api.load_diagram(scenario).block(pump).data
    assert data["entity"] == "servicios" and "subtype" not in data
