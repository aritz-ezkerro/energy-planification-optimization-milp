"""Corrections of the guided flow (ADR 0009): ids that follow the names, one bus per entity
and vector, migration of older projects, profiles hidden per scenario, «Parámetros generales»,
«Sin restricciones» and the validation fingerprint."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from milp_energy import api
from milp_energy.scenarios import consumptions as cs
from milp_energy.scenarios import diagram as dg


def _consumption(cid: str, name: str, carrier: str, annual: str, profile: str) -> dict[str, Any]:
    return {"id": cid, "name": name, "carrier": carrier, "annual": annual, "profile": profile}


def _entity(eid: str, name: str, consumptions: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": eid, "name": name, "units": 10, "consumptions": consumptions}


def _two_entities() -> dict[str, Any]:
    """The case of the report: two entities created as «Residencial unifamiliar»."""
    return {
        "entities": [
            _entity(
                "residencial_unifamiliar",
                "Residencial unifamiliar",
                [
                    _consumption(
                        "electricidad",
                        "electricidad",
                        "electricity",
                        "6 MWh",
                        "oficina_electricidad",
                    ),
                    _consumption(
                        "calefaccion", "calefaccion", "heat_lt", "8 MWh", "unifamiliar_calefaccion"
                    ),
                    _consumption("acs", "acs", "heat_lt", "2 MWh", "unifamiliar_acs"),
                ],
            ),
            _entity(
                "residencial_unifamiliar_2",
                "Residencial unifamiliar",
                [
                    _consumption(
                        "electricidad",
                        "electricidad",
                        "electricity",
                        "12 MWh",
                        "oficina_electricidad",
                    ),
                    _consumption("calor", "calor", "heat_lt", "5 MWh", "unifamiliar_calefaccion"),
                ],
            ),
        ]
    }


def _project(tmp_path: Path) -> tuple[Path, Path]:
    root = api.create_blank_project(tmp_path, name="Gorbeia", description="", lifetime_years=20)
    return root, api.scenario_file(root, "actual")


def test_renamed_entities_rename_their_demands_buses_and_series(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    spec = _two_entities()
    assert api.apply_consumptions(scenario, spec) == []
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["name"] = "Residencial"
    saved["entities"][1]["name"] = "Servicios"
    assert api.apply_consumptions(scenario, saved) == []

    ids = [(e.id, [c.id for c in e.consumptions]) for e in api.load_consumptions(scenario).entities]
    assert ids == [
        ("residencial", ["electricidad", "calefaccion", "acs"]),
        ("servicios", ["electricidad", "calor"]),
    ]
    diagram = api.load_diagram(scenario)
    assert sorted(diagram.buses()) == [
        "bus_electricidad",
        "bus_residencial_heat_lt",
        "bus_servicios_heat_lt",
    ]
    assert not any("unifamiliar" in b.id for b in diagram.blocks)
    demands = {b.id: b.data["bus"] for b in diagram.blocks if b.kind == "demand"}
    assert demands["dem_residencial_calefaccion"] == demands["dem_residencial_acs"]
    assert demands["dem_servicios_electricidad"] == "bus_electricidad"
    assert diagram.labels["bus_servicios_heat_lt"] == "Servicios · calor"
    columns = api.scenario_series_columns(scenario) or set()
    assert {c for c in columns if c.startswith("dem_")} == set(demands)
    assert api.consumption_problems(scenario) == []


def test_renaming_keeps_a_merge_of_buses(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _two_entities()) == []
    diagram = api.load_diagram(scenario)
    heat = [b for b, c in diagram.buses().items() if c == "heat_lt"]
    merged, group = dg.merge_buses(diagram, heat[1], heat[0])
    assert api.save_diagram(scenario, merged)[0]

    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][1]["name"] = "Servicios"
    assert api.apply_consumptions(scenario, saved) == []
    diagram = api.load_diagram(scenario)
    assert dg.is_group(diagram, group)
    assert sorted(dg.group_members(diagram, group)) == [
        "bus_residencial_unifamiliar_heat_lt",
        "bus_servicios_heat_lt",
    ]
    restored = dg.split_group(diagram, group)
    assert restored.block("dem_servicios_calor").data["bus"] == "bus_servicios_heat_lt"


def test_new_consumption_joins_the_group_of_its_entity_bus(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _two_entities()) == []
    diagram = api.load_diagram(scenario)
    heat = [b for b, c in diagram.buses().items() if c == "heat_lt"]
    merged, group = dg.merge_buses(diagram, heat[1], heat[0])
    assert api.save_diagram(scenario, merged)[0]
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["consumptions"].append(
        {
            "name": "Suelo radiante",
            "carrier": "heat_lt",
            "annual": "1 MWh",
            "profile": "unifamiliar_calefaccion",
            "id": "nuevo",
        }
    )
    assert api.apply_consumptions(scenario, saved) == []
    diagram = api.load_diagram(scenario)
    assert diagram.block("dem_residencial_unifamiliar_suelo_radiante").data["bus"] == group


def test_migration_moves_old_projects_to_the_new_ids(tmp_path: Path) -> None:
    """A project saved before ADR 0009: free «group», stale ids, one bus per consumption."""
    root, scenario = _project(tmp_path)
    old = _two_entities()
    for e in old["entities"]:
        for c in e["consumptions"]:
            c["group"] = "consumo"
    old["entities"][0]["name"] = "Residencial"
    layout_path = scenario.parent / "consumptions" / f"{scenario.stem}.yaml"
    # write it the old way: no id normalisation, one bus per consumption
    parsed = cs.ConsumptionSpec.model_validate(cs._drop_legacy(old), context=cs.STRICT)
    diagram = api.load_diagram(scenario)
    for e, c in parsed.items():
        bus = cs.legacy_bus_id(e, c)
        if not diagram.has(bus):
            diagram.blocks.append(
                dg.Block(bus, dg.BUS_KIND, {"id": bus, "carrier": str(c.carrier)})
            )
        block = cs.demand_id(e, c)
        diagram.blocks.append(
            dg.Block(
                block,
                "demand",
                {"id": block, "type": "demand", "bus": bus, "profile": f"ts:{block}"},
            )
        )
    diagram.managed = [cs.demand_id(e, c) for e, c in parsed.items()]
    layout_path.parent.mkdir(parents=True, exist_ok=True)
    layout_path.write_text(yaml.safe_dump(old, allow_unicode=True), encoding="utf-8")
    api.ws.write_demand_series(scenario, parsed)
    assert api.save_diagram(scenario, diagram)[0]

    api.migrate_project(root)
    spec_raw = yaml.safe_load(layout_path.read_text(encoding="utf-8"))
    assert all("group" not in c for e in spec_raw["entities"] for c in e["consumptions"])
    assert [e["id"] for e in spec_raw["entities"]] == ["residencial", "residencial_unifamiliar"]
    buses = sorted(api.load_diagram(scenario).buses())
    assert buses == [
        "bus_residencial_electricity",
        "bus_residencial_heat_lt",
        "bus_residencial_unifamiliar_electricity",
        "bus_residencial_unifamiliar_heat_lt",
    ]
    assert api.consumption_problems(scenario) == []
    stamp = layout_path.stat().st_mtime_ns
    api.migrate_project(root)  # idempotent
    assert layout_path.stat().st_mtime_ns == stamp


def test_profiles_are_hidden_per_scenario_and_copied(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _two_entities()) == []
    with pytest.raises(api.MilpEnergyError, match="se usa en"):
        api.set_profile_hidden(scenario, "oficina_electricidad", hidden=True)
    spare = next(
        p
        for p in api.load_profiles(root).columns
        if p not in ("oficina_electricidad", "unifamiliar_calefaccion", "unifamiliar_acs")
    )
    api.set_profile_hidden(scenario, spare, hidden=True)
    assert api.load_consumptions(scenario).hidden_profiles == [spare]
    copy_id = api.create_scenario(root, "Copia", copy_from="actual")
    other_id = api.create_scenario(root, "Otro")
    assert api.load_consumptions(api.scenario_file(root, copy_id)).hidden_profiles == [spare]
    assert spare in api.load_profiles(root).columns  # the library keeps it
    assert not (api.ws.consumptions_path(api.scenario_file(root, other_id))).is_file()
    api.set_profile_hidden(scenario, spare, hidden=False)
    assert api.load_consumptions(scenario).hidden_profiles == []


def test_parameters_step_comes_before_consumptions(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    states = api.step_states(root, scenario)
    assert [k for k, _ in api.STEPS].index("parametros") < [k for k, _ in api.STEPS].index(
        "consumos"
    )
    assert states["parametros"].done and states["consumos"].unlocked
    raw = api.load_scenario_raw(scenario)
    del raw["economics"]["co2_price"]
    saved, _ = api.save_scenario_raw(scenario, raw, allow_empty_system=True)
    assert saved  # no buses yet: allowed for this step only
    assert not api.save_scenario_raw(scenario, raw)[0]
    states = api.step_states(root, scenario)
    assert not states["parametros"].done and not states["consumos"].unlocked
    assert any("CO₂" in m for m in states["parametros"].missing)


def test_constraints_need_a_choice_and_unconstrained_restores(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    state = api.step_states(root, scenario)["restricciones"]
    assert "Sin restricciones" in " ".join(state.missing)
    raw = api.load_scenario_raw(scenario)
    raw["constraints"] = {"co2_cap": "500 t", "max_investment": "1000000 EUR"}
    scenario.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    api.set_unconstrained(root, "actual", on=True)
    assert api.is_unconstrained(root, "actual")
    assert not api.has_constraints(api.load_scenario_raw(scenario))
    assert "Sin restricciones" not in " ".join(
        api.step_states(root, scenario)["restricciones"].missing
    )
    api.set_unconstrained(root, "actual", on=False)
    constraints = api.load_scenario_raw(scenario)["constraints"]
    assert constraints["co2_cap"] == "500 t" and constraints["max_investment"] == "1000000 EUR"


def test_fingerprint_changes_with_the_inputs(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _two_entities()) == []
    before = api.scenario_fingerprint(scenario)
    assert api.scenario_fingerprint(scenario) == before
    spec = api.dump_consumptions(api.load_consumptions(scenario))
    spec["entities"][0]["units"] = 11
    assert api.apply_consumptions(scenario, spec) == []
    assert api.scenario_fingerprint(scenario) != before


def test_path_unit_follows_the_base_scenario(tmp_path: Path) -> None:
    raw = {
        "economics": {"co2_price": "80 EUR/t", "discount_rate": 0.05},
        "components": [{"id": "red", "type": "grid_import", "price": "0.2 EUR/kWh"}],
    }
    assert api.path_unit(raw, "economics.co2_price") == "EUR/t"
    assert api.path_unit(raw, "economics.discount_rate") is None
    assert api.path_unit(raw, "components[red].price") == "EUR/kWh"
    assert api.path_unit(raw, "constraints.co2_cap") == "t"
    assert api.path_unit(raw, "components[red].capacity.max") == "MW"
