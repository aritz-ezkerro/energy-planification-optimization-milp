"""Pure cell model (v0.3): sections, per-building figures, design sizes and P-ROOF."""

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

from milp_energy import api
from milp_energy.results import cells as rc
from milp_energy.scenarios import cells as cl
from milp_energy.scenarios import consumptions as cs
from milp_energy.scenarios import diagram as dg


def test_p_roof_limit() -> None:
    assert cl.roof_pv_limit_mw(338968.02) == pytest.approx(33.896802)
    assert cl.roof_pv_limit_mw(338968.02) / 3880 * 1000 == pytest.approx(8.736, abs=1e-3)


def test_cells_are_grouped_by_sector_with_common_last() -> None:
    entities = [
        cl.EntityInfo("ligero", "Ligero", "transporte", None, 1, None, {"electricity": 100.0}),
        cl.EntityInfo(
            "unifamiliar",
            "Unifamiliar",
            "domestico",
            "unifamiliar",
            3880,
            338968.02,
            {"heat_lt": 3880.0},
        ),
        cl.EntityInfo("viejo", "Viejo", None, None, 2, None, {}),
    ]
    components = [
        {
            "id": "bdc",
            "type": "heat_pump",
            "entity": "unifamiliar",
            "input": "bus_electricidad",
            "output": "bus_unifamiliar_heat_lt",
        },
        {"id": "red", "type": "grid_import", "bus": "bus_electricidad"},
    ]
    sizes = {"bdc": cl.Sizing(0.0, 77.6, None, "MW"), "red": cl.Sizing(0.0, 200.0, None, "MW")}
    carriers = {"bus_electricidad": "electricity", "bus_unifamiliar_heat_lt": "heat_lt"}
    cells = cl.build_cells(
        entities, components, sizes, {"bdc": "Bomba de calor"}, carriers=carriers
    )
    assert [k for k, _, _ in cl.sections(cells)] == [
        "domestico",
        "transporte",
        "sin_clasificar",
        "comunes",
    ]
    uni = next(c for c in cells if c.key == "unifamiliar")
    (line,) = uni.equipment
    assert (line.label, line.carrier) == ("Bomba de calor", "heat_lt")
    assert uni.per_building(line.total) == pytest.approx(0.02)
    assert uni.units is not None
    assert uni.per_building(line.total) * uni.units == pytest.approx(line.total)
    assert uni.demand[0].total == pytest.approx(3880.0)
    assert (uni.demand[0].label, uni.demand[0].unit) == ("Consumo calor", "MWh/a")
    assert next(c for c in cells if c.key == "ligero").per_building(1.0) is None
    assert cells[-1].key == "comunes" and cells[-1].units is None


def test_same_technology_lines_are_added_and_unknown_tags_are_unclassified() -> None:
    components = [{"id": f"pv{i}", "type": "renewable", "entity": "x", "bus": "b"} for i in (1, 2)]
    sizes = {str(c["id"]): cl.Sizing(0.0, 1.5, 4.0, "MW") for c in components}
    names = {"pv1": "FV cubierta", "pv2": "FV cubierta"}
    (cell, _) = cl.build_cells([], components, sizes, names, carriers={"b": "electricity"})
    assert (cell.section, cell.name) == ("sin_clasificar", "x")
    assert cell.equipment[0].total == pytest.approx(3.0)
    assert cell.equipment[0].maximum == pytest.approx(8.0)
    assert cell.equipment[0].components == ("pv1", "pv2")


def test_min_total_hides_small_equipment_and_demands_are_not_equipment() -> None:
    entity = cl.EntityInfo("a", "A", "servicios", "oficina", 1, None, {"cold": 0.5})
    components = [
        {"id": "d", "type": "demand", "entity": "a", "bus": "b"},
        {"id": "k", "type": "chp", "entity": "a", "input": "g", "output_el": "b"},
        {"id": "z", "type": "boiler", "entity": "a", "input": "g", "output": "b"},
    ]
    sizes = {"k": cl.Sizing(0.0, 2.0, None, "MW"), "z": cl.Sizing(0.0, 0.0, 1.0, "MW")}
    (cell, common) = cl.build_cells(
        [entity],
        components,
        sizes,
        {},
        carriers={"b": "electricity", "g": "natural_gas"},
        networks={"a": ("Gas natural",)},
        min_total=1.0,
    )
    assert [(line.label, line.carrier) for line in cell.equipment] == [("k", "electricity")]
    assert cell.demand[0].total == pytest.approx(0.5)
    assert cell.networks == ("Gas natural",) and common.networks == ()
    assert not common.equipment


def test_design_sizes_reads_existing_and_maximum() -> None:
    sizes = cl.design_sizes(
        [
            {
                "id": "c",
                "type": "boiler",
                "technology": "gas_boiler",
                "input": "g",
                "output": "h",
                "capacity": {"existing": "2 MW", "invest": True, "max": "3 MW"},
            },
            {
                "id": "s",
                "type": "storage",
                "technology": "li_ion",
                "bus": "e",
                "capacity": {"invest": True, "max_energy": "10 MWh"},
            },
            {
                "id": "r",
                "type": "grid_import",
                "bus": "e",
                "price": "1 EUR/MWh",
                "max_power": "4 MW",
            },
            {"id": "bare", "type": "grid_export", "bus": "e", "price": 1},
            {"id": "d", "type": "demand", "bus": "e", "profile": "ts:d"},
        ]
    )
    assert sizes == {
        "c": cl.Sizing(2.0, 2.0, 5.0, "MW"),
        "s": cl.Sizing(0.0, 0.0, 10.0, "MWh"),
        "r": cl.Sizing(4.0, 4.0, None, "MW"),
    }


def test_entity_info_snapshot_round_trip() -> None:
    entity = cs.Entity(
        id="a",
        name="A",
        units=3,
        sector=cs.Sector.DOMESTIC,
        building_type=cs.BuildingType.SINGLE_FAMILY,
        roof_area_m2=120.0,
        consumptions=[
            cs.Consumption(id=i, name=i, carrier="heat_lt", annual=2.0, profile="p")
            for i in ("x", "y")
        ],
    )
    info = cl.EntityInfo.from_entity(entity)
    assert info.annual_mwh == {"heat_lt": 12.0}
    assert (info.section, info.units) == ("domestico", 3)
    snapshot = info.to_snapshot()
    assert snapshot["roof_area_m2"] == 120.0 and snapshot["annual_MWh"] == {"heat_lt": 12.0}
    assert cl.EntityInfo.from_snapshot(snapshot) == info


@pytest.mark.parametrize("module", ["cells", "consumptions"])
def test_either_module_can_be_imported_first(module: str) -> None:
    code = f"import milp_energy.scenarios.{module}"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_run_cells_and_compare_cells() -> None:
    scenario = {
        "buses": [{"id": "e", "carrier": "electricity"}, {"id": "h", "carrier": "heat_lt"}],
        "components": [
            {
                "id": "bdc",
                "type": "heat_pump",
                "entity": "uni",
                "technology": "hp",
                "input": "e",
                "output": "h",
            }
        ],
    }
    caps = pd.DataFrame(
        [
            {
                "component_id": "bdc",
                "flow_id": "bdc->h",
                "unit": "MW",
                "existing": 0.0,
                "new": 77.6,
                "total": 77.6,
                "installed": True,
            }
        ]
    )
    entity = {
        "id": "uni",
        "name": "Unifamiliar",
        "sector": "domestico",
        "building_type": "unifamiliar",
        "units": 3880,
        "roof_area_m2": None,
        "annual_MWh": {},
    }
    cells = rc.run_cells(
        scenario=scenario,
        capacities=caps,
        technologies={"bdc": {"name": "Bomba de calor"}},
        entities=[entity],
    )
    uni = cells[0]
    assert uni.equipment[0].total == pytest.approx(77.6)
    assert uni.per_building(uni.equipment[0].total) == pytest.approx(0.02)
    table = rc.compare_cells({"a": cells, "b": cells[1:]})
    assert list(table.columns) == ["section", "cell", "equipment", "unit", "a", "b"]
    row = table[table["cell"] == "Unifamiliar"].iloc[0]
    assert row["section"] == "Doméstico" and row["a"] == pytest.approx(77.6) and pd.isna(row["b"])


def test_grid_without_connection_limit_has_no_size() -> None:
    sizes = cl.design_sizes([{"id": "g", "type": "grid_import", "bus": "e", "price": "1 EUR/MWh"}])
    assert sizes == {}


# --- block owners and links between cells -----------------------------------------------------


def _owner_fixture() -> tuple[dg.Diagram, cs.ConsumptionSpec]:
    def entity(eid: str) -> dict[str, object]:
        return {
            "id": eid,
            "name": eid,
            "consumptions": [
                {
                    "id": "elec",
                    "name": "Elec",
                    "carrier": "electricity",
                    "annual": "1 MWh",
                    "profile": "p",
                },
                {
                    "id": "heat",
                    "name": "Heat",
                    "carrier": "heat_lt",
                    "annual": "1 MWh",
                    "profile": "p",
                },
            ],
        }

    spec, problems = cs.parse_spec({"entities": [entity("A"), entity("B"), entity("E")]})
    assert spec is not None, problems
    blocks = [
        dg.Block("bus_electricidad", "bus", {"id": "bus_electricidad", "carrier": "electricity"}),
        dg.Block("heat_A", "bus", {"id": "heat_A", "carrier": "heat_lt"}),
        dg.Block("heat_B", "bus", {"id": "heat_B", "carrier": "heat_lt"}),
        dg.Block("heat_net", "bus", {"id": "heat_net", "carrier": "heat_lt"}),
    ]
    for ent, heat in (("A", "heat_A"), ("B", "heat_B")):
        for cons, bus in (("elec", "bus_electricidad"), ("heat", heat)):
            did = f"dem_{ent}_{cons}"
            blocks.append(dg.Block(did, "demand", {"id": did, "type": "demand", "bus": bus}))
    # a heat group joining the heat buses of B and the network; E has no demand blocks
    blocks.append(
        dg.Block("boiler_A", "converter", {"id": "boiler_A", "output": "heat_A", "entity": "A"})
    )
    blocks.append(
        dg.Block("boiler_A2", "converter", {"id": "boiler_A2", "output": "heat_A", "entity": "A"})
    )
    blocks.append(
        dg.Block("pv_A", "pv", {"id": "pv_A", "output_el": "bus_electricidad", "entity": "A"})
    )
    blocks.append(dg.Block("pv_x", "pv", {"id": "pv_x", "output_el": "heat_A", "entity": "zzz"}))
    blocks.append(dg.Block("grid", "grid_import", {"id": "grid", "bus": "bus_electricidad"}))
    diagram = dg.Diagram(blocks=blocks, groups={"heat_net": {"members": [], "links": {}}})
    return diagram, spec


def test_block_owners_tagged_component() -> None:
    diagram, spec = _owner_fixture()
    owners = cl.block_owners(diagram, spec)
    assert owners["boiler_A"] == "A"
    assert owners["grid"] == cl.COMMON


def test_block_owners_shared_bus_is_common() -> None:
    diagram, spec = _owner_fixture()
    owners = cl.block_owners(diagram, spec)
    assert owners["bus_electricidad"] == cl.COMMON
    assert owners["heat_net"] == cl.COMMON  # a group
    assert owners["heat_A"] == "A"
    assert owners["dem_B_heat"] == "B"


def test_block_owners_unknown_entity_tag_is_common() -> None:
    diagram, spec = _owner_fixture()
    assert cl.block_owners(diagram, spec)["pv_x"] == cl.COMMON


def test_cell_links_equipment_to_common_bus() -> None:
    diagram, spec = _owner_fixture()
    links = cl.cell_links(diagram, cl.block_owners(diagram, spec))
    assert cl.CellLink("A", cl.COMMON, "electricity") in links


def test_cell_links_dedup() -> None:
    diagram, spec = _owner_fixture()
    diagram.blocks.append(
        dg.Block("pv_A2", "pv", {"id": "pv_A2", "output_el": "bus_electricidad", "entity": "A"})
    )
    links = cl.cell_links(diagram, cl.block_owners(diagram, spec))
    assert links.count(cl.CellLink("A", cl.COMMON, "electricity")) == 1
    assert len(links) == len(set(links))


def test_cell_links_empty_entity_has_none() -> None:
    diagram, spec = _owner_fixture()
    links = cl.cell_links(diagram, cl.block_owners(diagram, spec))
    # the fixture does produce links (A and B reach the common electricity bus) ...
    assert cl.CellLink("A", cl.COMMON, "electricity") in links
    assert cl.CellLink("B", cl.COMMON, "electricity") in links
    # ... but none of them involves E, which has no blocks at all
    assert all("E" not in (link.source, link.target) for link in links)


def _two_circuit_fixture() -> tuple[dg.Diagram, cs.ConsumptionSpec]:
    """Entity A with two heat circuits on their own buses and a boiler on each."""
    consumption = {"carrier": "heat_lt", "annual": "1 MWh", "profile": "p"}
    spec, problems = cs.parse_spec(
        {
            "entities": [
                {
                    "id": "A",
                    "name": "A",
                    "consumptions": [
                        {"id": "c1", "name": "C1", **consumption},
                        {"id": "c2", "name": "C2", **consumption},
                    ],
                },
                {"id": "B", "name": "B", "consumptions": []},
            ]
        }
    )
    assert spec is not None, problems
    entity = spec.entity("A")
    assert entity is not None
    blocks = []
    for n, consumption_spec in enumerate(entity.consumptions, start=1):
        bus = f"bus_A_heat_lt_{n}"
        blocks.append(dg.Block(bus, "bus", {"id": bus, "carrier": "heat_lt"}))
        did = cs.demand_id(entity, consumption_spec)
        blocks.append(dg.Block(did, "demand", {"id": did, "type": "demand", "bus": bus}))
        boiler = f"boiler_{n}"
        blocks.append(dg.Block(boiler, "converter", {"id": boiler, "output": bus, "entity": "A"}))
    return dg.Diagram(blocks=blocks, groups={}), spec


def test_block_owners_group_of_one_entity_stays_in_its_cell() -> None:
    """Merging two buses of one cell keeps the group (and its boilers' links) in the cell."""
    diagram, spec = _two_circuit_fixture()
    merged, group = dg.merge_buses(diagram, "bus_A_heat_lt_2", "bus_A_heat_lt_1")
    owners = cl.block_owners(merged, spec)
    assert owners[group] == "A"
    assert cl.cell_links(merged, owners) == []


def test_block_owners_heat_network_of_one_entity_stays_in_its_cell() -> None:
    diagram, spec = _two_circuit_fixture()
    merged, group = cl.connect_heat_network(diagram, spec, ["A", "B"], "Red")
    assert cl.block_owners(merged, spec)[group] == "A"


def test_block_owners_group_of_several_entities_is_common() -> None:
    diagram, spec = _owner_fixture()
    merged, group = dg.merge_buses(diagram, "heat_B", "heat_A")
    owners = cl.block_owners(merged, spec)
    assert owners[group] == cl.COMMON
    assert cl.CellLink("A", cl.COMMON, "heat_lt") in cl.cell_links(merged, owners)


def test_design_cells_unknown_tag_is_common_like_its_owner() -> None:
    """In the design an unknown entity tag gives no card: the equipment is common, as in
    :func:`block_owners` (results keep their «Sin clasificar» card)."""
    components = [{"id": "pv1", "type": "renewable", "entity": "zzz", "bus": "b"}]
    sizes = {"pv1": cl.Sizing(0.0, 1.5, None, "MW")}
    cells = cl.build_cells(
        [], components, sizes, {}, carriers={"b": "electricity"}, unknown_tags_common=True
    )
    assert [c.key for c in cells] == [cl.COMMON]
    assert cells[0].equipment[0].components == ("pv1",)


def test_api_design_cells_folds_unknown_tags_into_common(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    diagram, spec = _owner_fixture()
    scenario = _write_consumptions(tmp_path, spec.model_dump(mode="json"))
    seen: dict[str, object] = {}
    real = cl.build_cells

    def spy(*args: object, **kwargs: object) -> list[cl.Cell]:
        seen.update(kwargs)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cl, "build_cells", spy)
    keys = [c.key for c in api.design_cells(scenario, diagram)]
    assert seen.get("unknown_tags_common") is True
    assert "zzz" not in keys and cl.block_owners(diagram, spec)["pv_x"] == cl.COMMON


def _write_consumptions(tmp_path: Path, spec_raw: object | None, text: str | None = None) -> Path:
    scenario = tmp_path / "scenarios" / "base.yaml"
    path = tmp_path / "scenarios" / cs.CONSUMPTIONS_DIR / "base.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(text if text is not None else yaml.safe_dump(spec_raw), encoding="utf-8")
    return scenario


def test_api_cell_owners_broken_consumptions_raises(tmp_path: Path) -> None:
    scenario = _write_consumptions(tmp_path, None, "entities: [oops\n")
    with pytest.raises(api.MilpEnergyError, match="Consumos"):
        api.cell_owners(scenario, dg.Diagram(blocks=[], groups={}))


def test_api_cell_owners_matches_block_owners(tmp_path: Path) -> None:
    diagram, spec = _owner_fixture()
    scenario = _write_consumptions(tmp_path, spec.model_dump(mode="json"))
    owners = api.cell_owners(scenario, diagram)
    assert owners == cl.block_owners(diagram, spec)
    links = api.cell_links(diagram, owners)
    assert api.CellLink("A", cl.COMMON, "electricity") in links


def _subtype_fixture() -> tuple[dg.Diagram, cs.ConsumptionSpec]:
    """Entity A (raw spec, two subtypes) with the split heat demands on their subtype buses."""
    spec, problems = cs.parse_spec(
        {
            "entities": [
                {
                    "id": "A",
                    "name": "A",
                    "units": 3,
                    "consumptions": [
                        {
                            "id": "heat",
                            "name": "Heat",
                            "carrier": "heat_lt",
                            "annual": "1 MWh",
                            "profile": "p",
                        }
                    ],
                    "subtypes": [
                        {"id": "gas", "name": "Gas", "units": 2},
                        {"id": "oil", "name": "Oil", "units": 1},
                    ],
                },
                {"id": "B", "name": "B", "consumptions": []},
            ]
        }
    )
    assert spec is not None, problems
    blocks = []
    for sub in ("gas", "oil"):
        bus, did = f"bus_A_heat_lt_{sub}", f"dem_A_heat_{sub}"
        blocks.append(dg.Block(bus, "bus", {"id": bus, "carrier": "heat_lt"}))
        blocks.append(dg.Block(did, "demand", {"id": did, "type": "demand", "bus": bus}))
    return dg.Diagram(blocks=blocks, groups={}), spec


def test_block_owners_assigns_subtype_buses_to_the_entity() -> None:
    diagram, spec = _subtype_fixture()
    owners = cl.block_owners(diagram, spec)  # the raw spec: flattened inside
    assert owners["bus_A_heat_lt_gas"] == owners["bus_A_heat_lt_oil"] == "A"
    assert owners["dem_A_heat_gas"] == owners["dem_A_heat_oil"] == "A"
    assert cl.cell_buses(diagram, spec, "A") == {
        "heat_lt": ["bus_A_heat_lt_gas", "bus_A_heat_lt_oil"]
    }
    merged, group = cl.connect_heat_network(diagram, spec, ["A"], "Red A")
    assert cl.block_owners(merged, spec)[group] == "A"
    assert cl.cell_networks(merged, spec) == {"A": ("Red A",)}


def test_entity_info_counts_subtypes_without_changing_totals() -> None:
    _, spec = _subtype_fixture()
    entity = spec.entity("A")
    assert entity is not None
    info = cl.EntityInfo.from_entity(entity)
    flat = cl.EntityInfo.from_entity(cs.flatten(spec).entities[0])
    assert info.annual_mwh == pytest.approx(flat.annual_mwh) == {"heat_lt": 3.0}
    assert [(s.id, s.name, s.units) for s in info.subtypes] == [
        ("gas", "Gas", 2),
        ("oil", "Oil", 1),
    ]
    plain = cl.EntityInfo.from_entity(cs.Entity(id="x", name="X"))
    assert plain.subtypes == () and "subtypes" not in plain.to_snapshot()
