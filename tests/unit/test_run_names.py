"""Names shown for the components and buses of a run: never an id."""

from milp_energy.results.cells import run_names

SCENARIO = {
    "buses": [
        {"id": "bus_electricidad", "carrier": "electricity"},
        {"id": "bus_glp", "carrier": "natural_gas"},
        {"id": "bus_hotel_heat", "carrier": "heat_lt"},
    ],
    "components": [
        {"id": "red_compra", "type": "grid_import", "bus": "bus_electricidad", "description": ""},
        {"id": "suministro_glp", "type": "commodity", "bus": "bus_glp", "description": "GLP"},
        {"id": "dem_hotel", "type": "demand", "bus": "bus_hotel_heat", "description": "Hotel ACS"},
        {"id": "pv_1", "type": "renewable", "bus": "bus_electricidad"},
        {"id": "pv_2", "type": "renewable", "bus": "bus_electricidad"},
    ],
}


def test_every_id_gets_a_unique_readable_name() -> None:
    names = run_names(SCENARIO, {}, {"bus_glp": "GLP"})
    assert names["red_compra"] == "Compra de la red"
    assert names["suministro_glp"] == "GLP"
    assert names["bus_glp"] == "GLP (bus)"  # same name as its supply, told apart without ids
    assert names["bus_hotel_heat"] == "Bus de calor (Hotel ACS)"
    assert names["bus_electricidad"] == "Bus de electricidad"
    assert {names["pv_1"], names["pv_2"]} == {"Renovable", "Renovable 2"}
    assert len(set(names.values())) == len(names)
    assert not any(i in n for i, n in names.items())


def test_labels_and_technology_names_win_over_fallbacks() -> None:
    technologies = {"pv_1": {"name": "FV en cubierta"}}
    names = run_names(SCENARIO, technologies, {"bus_electricidad": "Electricidad común"})
    assert names["pv_1"] == "FV en cubierta"
    assert names["bus_electricidad"] == "Electricidad común"
