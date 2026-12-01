"""Building and region levels (v0.3): circuits, the common electricity bus and cells by
sector."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from milp_energy import api
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios import variability as vb
from tests.conftest import designed_project


def _consumption(cid: str, name: str, carrier: str, annual: str, profile: str) -> dict[str, Any]:
    return {"id": cid, "name": name, "carrier": carrier, "annual": annual, "profile": profile}


def _project(tmp_path: Path) -> tuple[Path, Path]:
    root = api.create_blank_project(tmp_path, name="Gorbeia", description="", lifetime_years=20)
    return root, api.scenario_file(root, "actual")


def _cells() -> dict[str, Any]:
    """Three cells: single-family and office (electricity and heating) and multi-family."""
    return {
        "entities": [
            {
                "id": "unifamiliar",
                "name": "Unifamiliar",
                "sector": "domestico",
                "building_type": "unifamiliar",
                "units": 10,
                "roof_area_m2": "338968.02 m**2",
                "consumptions": [
                    _consumption(
                        "electricidad",
                        "Electricidad",
                        "electricity",
                        "3 MWh",
                        "unifamiliar_electricidad",
                    ),
                    _consumption(
                        "calefaccion", "Calefacción", "heat_lt", "8 MWh", "unifamiliar_calefaccion"
                    ),
                ],
            },
            {
                "id": "oficina",
                "name": "Oficina",
                "sector": "servicios",
                "building_type": "oficina",
                "units": 2,
                "consumptions": [
                    _consumption(
                        "electricidad",
                        "Electricidad",
                        "electricity",
                        "20 MWh",
                        "oficina_electricidad",
                    ),
                    _consumption(
                        "calefaccion", "Calefacción", "heat_lt", "30 MWh", "oficina_calefaccion"
                    ),
                ],
            },
            {
                "id": "multifamiliar",
                "name": "Multifamiliar",
                "sector": "domestico",
                "building_type": "multifamiliar",
                "units": 4,
                "consumptions": [
                    _consumption(
                        "calefaccion",
                        "Calefacción",
                        "heat_lt",
                        "6 MWh",
                        "multifamiliar_calefaccion",
                    ),
                ],
            },
        ]
    }


def test_new_electricity_consumptions_share_one_common_bus(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    bus = {b.id: b.data["bus"] for b in d.blocks if b.kind == "demand"}
    assert (
        bus["dem_unifamiliar_electricidad"] == bus["dem_oficina_electricidad"] == "bus_electricidad"
    )
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt"
    assert d.labels["bus_electricidad"] == "Electricidad (red común)"


def test_circuits_split_buses_and_are_never_merged_by_a_rename(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    spec = _cells()
    spec["entities"][0]["consumptions"] += [
        _consumption("acs", "ACS", "heat_lt", "2 MWh", "unifamiliar_acs")
    ]
    assert api.apply_consumptions(scenario, spec) == []  # one heat bus, no circuits
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    heat = [c for c in saved["entities"][0]["consumptions"] if c["carrier"] == "heat_lt"]
    heat[0]["circuit"], heat[1]["circuit"] = "Gas natural", "Gasóleo C"
    assert api.apply_consumptions(scenario, saved) == []
    bus = {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt_gas_natural"
    assert bus["dem_unifamiliar_acs"] == "bus_unifamiliar_heat_lt_gasoleo_c"


def _demand_buses(scenario: Path) -> dict[str, Any]:
    return {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}


def _with_acs(tmp_path: Path) -> Path:
    _, scenario = _project(tmp_path)
    spec = _cells()
    spec["entities"][0]["consumptions"].append(
        _consumption("acs", "ACS", "heat_lt", "2 MWh", "unifamiliar_acs")
    )
    assert api.apply_consumptions(scenario, spec) == []
    return scenario


def test_circuit_change_saved_while_incomplete_applies_on_the_next_save(
    tmp_path: Path,
) -> None:
    scenario = _with_acs(tmp_path)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["consumptions"][2]["circuit"] = "Gas natural"
    saved["entities"][1]["consumptions"][0]["profile"] = "no_existe"
    assert api.apply_consumptions(scenario, saved) != []  # written, not applied
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][1]["consumptions"][0]["profile"] = "oficina_electricidad"
    assert api.apply_consumptions(scenario, saved) == []
    bus = _demand_buses(scenario)
    assert bus["dem_unifamiliar_acs"] == "bus_unifamiliar_heat_lt_gas_natural"
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt"
    assert api.load_diagram(scenario).pending_moves == []


def test_long_circuit_ids_stay_different_after_an_entity_rename(tmp_path: Path) -> None:
    scenario = _with_acs(tmp_path)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    heat = saved["entities"][0]["consumptions"]
    heat[1]["circuit"], heat[2]["circuit"] = "Calefaccion central norte", "Calefaccion central sur"
    assert api.apply_consumptions(scenario, saved) == []
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["name"] = "Unifamiliar adosada del barrio antiguo de Gorbeia"
    assert api.apply_consumptions(scenario, saved) == []
    bus = {k: v for k, v in _demand_buses(scenario).items() if "adosada" in k}
    heat_buses = [v for k, v in bus.items() if not k.endswith("electricidad")]
    assert len(heat_buses) == 2 and len(set(heat_buses)) == 2
    assert all(len(b) <= 64 for b in heat_buses)


def test_circuit_names_with_the_same_slug_share_a_bus_and_the_first_label(
    tmp_path: Path,
) -> None:
    scenario = _with_acs(tmp_path)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    heat = saved["entities"][0]["consumptions"]
    heat[1]["circuit"], heat[2]["circuit"] = "Gas natural", "gas-natural"
    assert api.apply_consumptions(scenario, saved) == []
    bus = _demand_buses(scenario)
    assert bus["dem_unifamiliar_calefaccion"] == bus["dem_unifamiliar_acs"]
    label = api.load_diagram(scenario).labels[bus["dem_unifamiliar_acs"]]
    assert label == "Unifamiliar · calor · Gas natural"


def test_existing_separate_electricity_buses_are_kept(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    d.blocks.append(
        dg.Block(
            "bus_oficina_electricity",
            dg.BUS_KIND,
            {"id": "bus_oficina_electricity", "carrier": "electricity"},
        )
    )
    d.block("dem_oficina_electricidad").data["bus"] = "bus_oficina_electricity"
    assert api.save_diagram(scenario, d)[0]
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][1]["consumptions"].append(
        _consumption("clima", "Climatización", "electricity", "5 MWh", "oficina_electricidad")
    )
    assert api.apply_consumptions(scenario, saved) == []
    bus = {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}
    assert (
        bus["dem_oficina_electricidad"]
        == bus["dem_oficina_climatizacion"]
        == "bus_oficina_electricity"
    )
    stamp = api.ws.consumptions_path(scenario).stat().st_mtime_ns
    api.migrate_project(root)
    assert api.ws.consumptions_path(scenario).stat().st_mtime_ns == stamp


def test_renaming_an_entity_retags_its_equipment(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d, hp = dg.add_block(api.load_diagram(scenario), "heat_pump")
    d.block(hp).data["entity"] = "unifamiliar"
    assert api.save_diagram(scenario, d)[0]
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["name"] = "Vivienda unifamiliar"
    assert api.apply_consumptions(scenario, saved) == []
    assert api.load_diagram(scenario).block(hp).data["entity"] == "vivienda_unifamiliar"


def _add_cases(scenario: Path, *parameters: str) -> None:
    cases = [vb.VariabilityCase(parameter=p, percent=10) for p in parameters]
    api.ws.save_variability(scenario, vb.VariabilitySpec(cases=cases))


def _twins(tmp_path: Path) -> tuple[Path, str, str]:
    """Two entities named «Unifamiliar», each with its own heat pump."""
    _, scenario = _project(tmp_path)
    spec = _cells()
    spec["entities"][1]["name"] = spec["entities"][0]["name"]  # «Unifamiliar» twice
    assert api.apply_consumptions(scenario, spec) == []
    d = api.load_diagram(scenario)
    d, first = dg.add_block(d, "heat_pump")
    d.block(first).data["entity"] = "unifamiliar"
    d, second = dg.add_block(d, "heat_pump")
    d.block(second).data["entity"] = "unifamiliar_2"
    assert api.save_diagram(scenario, d)[0]
    return scenario, first, second


def test_deleting_an_entity_deletes_only_its_equipment(tmp_path: Path) -> None:
    scenario, first, second = _twins(tmp_path)
    assert api.entity_blocks(scenario, "unifamiliar") != []
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    del saved["entities"][0]
    assert api.apply_consumptions(scenario, saved) == []
    d = api.load_diagram(scenario)
    assert not d.has(first)
    assert d.block(second).data["entity"] == "unifamiliar"
    assert len([b for b in d.blocks if b.kind == "demand"]) == 3


def test_deleting_an_entity_in_an_incomplete_save(tmp_path: Path) -> None:
    scenario, first, second = _twins(tmp_path)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    del saved["entities"][0]
    saved["entities"][1]["consumptions"][0]["profile"] = "no_existe"
    assert api.apply_consumptions(scenario, saved) != []  # written, not applied
    d = api.load_diagram(scenario)
    assert not d.has(first)
    assert d.block(second).data["entity"] == "unifamiliar"
    assert len([b for b in d.blocks if b.kind == "demand"]) == 3
    assert not d.has("bus_unifamiliar_2_heat_lt")
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][1]["consumptions"][0]["profile"] = "multifamiliar_calefaccion"
    assert api.apply_consumptions(scenario, saved) == []
    table = api.ws.scenario_series(scenario)
    assert table is not None
    assert {c for c in table.data.columns if c.startswith("dem_")} == {
        "dem_unifamiliar_electricidad",
        "dem_unifamiliar_calefaccion",
        "dem_multifamiliar_calefaccion",
    }
    # the surviving twin keeps its own energy (office: 30 MWh x 2), not the deleted one's
    assert table.data["dem_unifamiliar_calefaccion"].sum() == pytest.approx(60)


@pytest.mark.solver
@pytest.mark.slow
def test_run_keeps_a_snapshot_of_the_entities(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, periods=48)
    summary = api.run_scenario(scenario)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["units"] = 99
    api.apply_consumptions(scenario, saved)
    entities = api.load_run(root, summary.run_id).entities
    assert entities[0]["id"] == "residencial_a" and entities[0]["units"] == 25
    assert entities[0]["annual_MWh"]["heat_lt"] == pytest.approx(9 * 25)


def test_derived_runs_have_the_entities_of_their_origin(
    tmp_path: Path,
) -> None:
    _, scenario = designed_project(tmp_path, periods=48)
    case = api.ws.case_file(scenario, "caso")
    assert api.ws.origin_scenario(case) == scenario
    assert api.ws.origin_scenario(scenario) == scenario
    assert api.ws.entity_snapshot(case) == api.ws.entity_snapshot(scenario) != []
    assert api.ws.entity_snapshot(scenario.parent / "variants" / "otra.yaml") == []


def test_heat_pump_added_to_a_cell_connects_to_its_buses(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    options = api.cell_port_options(scenario, d, "unifamiliar", "heat_pump")
    assert options == {"input": ["bus_electricidad"], "output": ["bus_unifamiliar_heat_lt"]}
    d, block = api.add_cell_block(
        scenario, d, "unifamiliar", "heat_pump", {k: v[0] for k, v in options.items()}
    )
    data = d.block(block).data
    assert (data["entity"], data["input"], data["output"]) == (
        "unifamiliar",
        "bus_electricidad",
        "bus_unifamiliar_heat_lt",
    )
    assert api.save_diagram(scenario, d)[0]
    uni = next(c for c in api.design_cells(scenario) if c.key == "unifamiliar")
    assert [line.components for line in uni.equipment] == [(block,)]


def test_roof_pv_of_a_cell_takes_the_p_roof_limit(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d, block = api.add_cell_block(
        scenario, api.load_diagram(scenario), "unifamiliar", "pv", {"bus": "bus_electricidad"}
    )
    assert d.block(block).data["capacity"] == {"invest": True, "max": "33.896802 MW"}
    d, common = api.add_cell_block(scenario, d, None, "pv", {"bus": "bus_electricidad"})
    assert "entity" not in d.block(common).data


def test_heat_network_merges_the_heat_buses_of_its_cells(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d, group = api.connect_heat_network(
        scenario, api.load_diagram(scenario), ["unifamiliar", "multifamiliar"], "Red de calor"
    )
    assert sorted(dg.group_members(d, group)) == [
        "bus_multifamiliar_heat_lt",
        "bus_unifamiliar_heat_lt",
    ]
    assert d.labels[group] == "Red de calor"
    with pytest.raises(dg.DiagramError):
        api.connect_heat_network(scenario, d, ["unifamiliar"], "Otra")


@pytest.mark.solver
@pytest.mark.slow
def test_old_project_opens_runs_and_shows_cells(tmp_path: Path) -> None:
    root = tmp_path / "antiguo"
    api.create_project(root, template="building", name="antiguo")
    (root / "project.yaml").write_text("name: antiguo\nscale: building\n", encoding="utf-8")
    scenario = root / "scenarios" / "base.yaml"
    raw = api.load_scenario_raw(scenario)
    raw |= {"scale": "building", "time": {**raw["time"], "periods": 48}}
    scenario.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    api.migrate_project(root)
    api.ensure_consumptions(scenario)
    summary = api.run_scenario(scenario)
    assert str(summary.status) == "succeeded", summary.message
    cells = api.run_cells(api.load_run(root, summary.run_id))
    assert {c.section for c in cells} <= {"sin_clasificar", "comunes"}
    assert next(c for c in cells if c.key == "comunes").equipment


def _twin_spec() -> dict[str, Any]:
    return {
        "entities": [
            {
                "id": eid,
                "name": name,
                "consumptions": [
                    _consumption(
                        "electricidad",
                        "Electricidad",
                        "electricity",
                        "3 MWh",
                        "unifamiliar_electricidad",
                    )
                ],
            }
            for eid, name in (("residencial", "Residencial"), ("residencial_2", "Residencial 2"))
        ]
    }


def test_deleting_an_entity_drops_its_variability_cases(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _twin_spec()) == []
    _add_cases(
        scenario,
        "entity:residencial",
        "consumption:residencial/electricidad",
        "entity:residencial_2",
        "consumption:residencial_2/electricidad",
    )
    # delete «Residencial»; «Residencial 2» is renamed and takes its id
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"] = saved["entities"][1:]
    saved["entities"][0]["name"] = "Residencial"
    assert api.apply_consumptions(scenario, saved) == []
    parameters = [c.parameter for c in api.load_variability(scenario).cases]
    assert parameters == ["entity:residencial", "consumption:residencial/electricidad"]


def test_deleting_a_consumption_or_equipment_drops_its_variability_cases(
    tmp_path: Path,
) -> None:
    _, scenario = designed_project(tmp_path, periods=48)
    _add_cases(scenario, "consumption:servicios/calor", "entity:residencial_a")
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"] = [e for e in saved["entities"] if e["id"] != "servicios"]
    assert api.apply_consumptions(scenario, saved) == []
    parameters = [c.parameter for c in api.load_variability(scenario).cases]
    assert parameters == ["entity:residencial_a"]


def test_block_added_to_a_cell_without_entity_is_not_tagged(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d, block = api.add_cell_block(
        scenario, api.load_diagram(scenario), "no_existe", "pv", {"bus": "bus_electricidad"}
    )
    assert "entity" not in d.block(block).data


def test_heat_network_without_a_name_gets_the_default_one(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d, group = api.connect_heat_network(
        scenario, api.load_diagram(scenario), ["unifamiliar", "multifamiliar"], "  "
    )
    assert d.labels[group] == "Red de calor"


def test_design_cells_reports_broken_consumptions_clearly(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    api.ws.consumptions_path(scenario).write_text("entities: [oops\n", encoding="utf-8")
    with pytest.raises(api.MilpEnergyError, match="Consumos"):
        api.design_cells(scenario)
