"""Pure cell model (v0.3): sections, per-building figures, design sizes and P-ROOF."""

import subprocess
import sys

import pytest

from milp_energy.scenarios import cells as cl
from milp_energy.scenarios import consumptions as cs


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
