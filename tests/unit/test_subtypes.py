"""Building subtypes inside a building type: model, validation and split (``flatten``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from pydantic import ValidationError

from milp_energy import api
from milp_energy import workspace as ws
from milp_energy.domain import Carrier
from milp_energy.domain.components import Boiler
from milp_energy.scenarios import cells as cl
from milp_energy.scenarios import consumptions as cs
from milp_energy.scenarios import variability as vb


def _consumptions() -> list[cs.Consumption]:
    return [
        cs.Consumption(
            id="calefaccion",
            name="Calefacción",
            carrier=Carrier.HEAT_LT,
            annual=10.0,
            profile="p_calor",
        ),
        cs.Consumption(
            id="electricidad",
            name="Electricidad",
            carrier=Carrier.ELECTRICITY,
            annual=4.0,
            profile="p_elec",
        ),
    ]


def _entity(subtypes: list[cs.Subtype] | None = None, units: int = 100) -> cs.Entity:
    return cs.Entity(
        id="unifamiliar",
        name="Unifamiliar",
        units=units,
        sector=cs.Sector.DOMESTIC,
        building_type=cs.BuildingType.SINGLE_FAMILY,
        consumptions=_consumptions(),
        subtypes=subtypes or [],
    )


def _subtypes() -> list[cs.Subtype]:
    return [
        cs.Subtype(id="gas", name="Gas", units=60, heating="boiler_gas", fuel_bus="bus_gas"),
        cs.Subtype(id="gasoleo", name="Gasóleo", units=40, existing_power=0.5),
    ]


def _rows(spec: cs.ConsumptionSpec) -> list[tuple[str, str, str, float, str | None]]:
    return [(e.id, c.id, cs.demand_id(e, c), c.annual, c.circuit) for e, c in spec.items()]


def test_flatten_without_subtypes_is_identity() -> None:
    spec = cs.ConsumptionSpec(entities=[_entity()])
    flat = cs.flatten(spec)
    assert _rows(flat) == _rows(spec)
    assert flat == spec


def test_flatten_splits_heat_by_units() -> None:
    spec = cs.ConsumptionSpec(entities=[_entity(_subtypes())])
    flat = cs.flatten(spec)
    (entity,) = flat.entities
    assert entity.subtypes == []
    assert entity.units == 100
    by_id = {c.id: c for c in entity.consumptions}
    assert set(by_id) == {"calefaccion_gas", "calefaccion_gasoleo", "electricidad"}
    gas, gasoleo = by_id["calefaccion_gas"], by_id["calefaccion_gasoleo"]
    assert gas.annual == pytest.approx(10.0 * 0.6)
    assert gasoleo.annual == pytest.approx(10.0 * 0.4)
    assert (gas.circuit, gasoleo.circuit) == ("Gas", "Gasóleo")
    assert gas.name == "Calefacción · Gas"
    assert gas.profile == gasoleo.profile == "p_calor"
    assert gas.carrier == Carrier.HEAT_LT
    assert by_id["electricidad"] == _consumptions()[1]
    assert cs.demand_id(entity, gas) == "dem_unifamiliar_calefaccion_gas"


def test_flatten_preserves_total_heat_demand() -> None:
    spec = cs.ConsumptionSpec(entities=[_entity(_subtypes())])
    (entity,) = cs.flatten(spec).entities
    heat = sum(c.annual * entity.units for c in entity.consumptions if c.carrier == "heat_lt")
    assert heat == pytest.approx(10.0 * 100)


def test_subtype_units_must_sum_to_entity_units() -> None:
    with pytest.raises(ValidationError, match="suman 100 y deben sumar 90"):
        _entity(_subtypes(), units=90)
    raw = cs.dump_spec(cs.ConsumptionSpec(entities=[_entity(_subtypes())]))
    raw["entities"][0]["units"] = 90
    spec, problems = cs.parse_spec(raw)
    assert spec is None
    assert any("suman 100" in p and "90" in p for p in problems)
    bad = cs.ConsumptionSpec(entities=[_entity(_subtypes())])
    bad.entities[0].units = 90  # bypasses the validator, as an edit in the UI could
    assert any("suman 100" in p for p in cs.subtype_problems(bad))
    assert any("suman 100" in p for p in cs.spec_problems(bad, None))


def test_heat_consumption_with_circuit_rejected_with_subtypes() -> None:
    entity = _entity(_subtypes())
    entity.consumptions[0].circuit = "Gas natural"
    spec = cs.ConsumptionSpec(entities=[entity])
    problems = cs.subtype_problems(spec)
    assert any("Calefacción" in p and "circuito" in p for p in problems)
    assert any("circuito" in p for p in cs.spec_problems(spec, None))
    # without subtypes a heat circuit is fine
    plain = _entity()
    plain.consumptions[0].circuit = "Gas natural"
    assert cs.subtype_problems(cs.ConsumptionSpec(entities=[plain])) == []


@pytest.mark.parametrize(
    ("first", "second"),
    [("Gas", "Gas"), ("Gas", "gas "), ("Gas-1", "Gas 1"), ("Gas natural", "gas-natural")],
)
def test_subtype_names_must_be_unique_as_circuits(first: str, second: str) -> None:
    twins = [
        cs.Subtype(id="a", name=first, units=50),
        cs.Subtype(id="b", name=second, units=50),
    ]
    with pytest.raises(ValidationError, match="mismo bus de calor"):
        _entity(twins)
    # an in-memory spec that bypassed the validator is reported too, naming both subtypes
    spec = cs.ConsumptionSpec(entities=[_entity(_subtypes())])
    spec.entities[0].subtypes = twins
    problems = cs.subtype_problems(spec)
    assert any(f"«{first}»" in p and f"«{second}»" in p and "Unifamiliar" in p for p in problems)
    assert any("mismo bus de calor" in p for p in cs.spec_problems(spec, None))


def test_different_subtype_names_accepted() -> None:
    entity = _entity(
        [
            cs.Subtype(id="a", name="Gas natural", units=50),
            cs.Subtype(id="b", name="Gasóleo", units=50),
        ]
    )
    assert cs.subtype_problems(cs.ConsumptionSpec(entities=[entity])) == []


def test_transport_with_subtypes_rejected() -> None:
    with pytest.raises(ValidationError, match="transporte"):
        cs.Entity(
            id="flota",
            name="Flota",
            units=2,
            sector=cs.Sector.TRANSPORT,
            subtypes=[cs.Subtype(id="a", name="A", units=2)],
        )


def test_subtype_ids_follow_names_and_survive_rename() -> None:
    subtypes = [
        cs.Subtype(id="s1", name="Caldera de gas natural de condensación, bloque A", units=60),
        cs.Subtype(id="s2", name="Caldera de gas natural de condensación, bloque B", units=40),
    ]
    entity = _entity(subtypes)
    spec, renames = cs.assign_ids(cs.ConsumptionSpec(entities=[entity]))
    base = "caldera_de_gas_natural_de_condensacion_b"  # names cut to 40 characters
    assert [s.id for s in spec.entities[0].subtypes] == [base, f"{base}_2"]
    assert renames.subtypes[("unifamiliar", "s1")] == ("unifamiliar", base)
    assert renames

    before, _ = cs.assign_ids(cs.ConsumptionSpec(entities=[_entity(_subtypes())]))
    assert [s.id for s in before.entities[0].subtypes] == ["gas", "gasoleo"]
    edited = before.model_copy(deep=True)
    edited.entities[0].subtypes[1].name = "Biomasa"  # the UI keeps the old id hidden
    after, renames = cs.assign_ids(edited, before)
    assert [s.id for s in after.entities[0].subtypes] == ["gas", "biomasa"]
    assert renames.subtypes == {("unifamiliar", "gasoleo"): ("unifamiliar", "biomasa")}
    assert (
        renames.demands["dem_unifamiliar_calefaccion_gasoleo"]
        == "dem_unifamiliar_calefaccion_biomasa"
    )
    assert renames.buses["bus_unifamiliar_heat_lt_gasoleo"] == "bus_unifamiliar_heat_lt_biomasa"

    same, renames = cs.assign_ids(before, before)
    assert same == before
    assert renames.subtypes == {} and renames.demands == {}


def test_dump_and_parse_round_trip_with_subtypes() -> None:
    spec = cs.ConsumptionSpec(entities=[_entity(_subtypes())])
    raw = cs.dump_spec(spec)
    gas, gasoleo = raw["entities"][0]["subtypes"]
    assert "existing_power" not in gas
    assert gasoleo["existing_power"] == "0.5 MW"
    assert "heating" not in gasoleo and "fuel_bus" not in gasoleo
    parsed, problems = cs.parse_spec(raw)
    assert problems == []
    assert parsed == spec
    assert "subtypes" not in cs.dump_spec(cs.ConsumptionSpec(entities=[_entity()]))["entities"][0]


def test_component_accepts_subtype_tag() -> None:
    boiler = Boiler(
        id="caldera",
        technology="boiler_gas",
        input="bus_gas",
        output="bus_calor",
        entity="unifamiliar",
        subtype="gas",
    )
    assert boiler.subtype == "gas"
    assert Boiler(id="c", technology="t", input="a", output="b").subtype is None


# --- readers of the consumptions work on the flattened view (Task 2) ---------------------------


def _heat(cid: str, name: str, annual: str, profile: str) -> dict[str, Any]:
    return {"id": cid, "name": name, "carrier": "heat_lt", "annual": annual, "profile": profile}


def _elec(annual: str = "3 MWh") -> dict[str, Any]:
    return {
        "id": "electricidad",
        "name": "Electricidad",
        "carrier": "electricity",
        "annual": annual,
        "profile": "unifamiliar_electricidad",
    }


def _raw_spec(*, subtypes: bool) -> dict[str, Any]:
    """A single-family type of 10 buildings (heating and electricity) and an office."""
    single: dict[str, Any] = {
        "id": "unifamiliar",
        "name": "Unifamiliar",
        "sector": "domestico",
        "building_type": "unifamiliar",
        "units": 10,
        "consumptions": [
            _elec(),
            _heat("calefaccion", "Calefacción", "8 MWh", "unifamiliar_calefaccion"),
        ],
    }
    if subtypes:
        single["subtypes"] = [
            {"id": "gas_natural", "name": "Gas natural", "units": 6},
            {"id": "gasoleo", "name": "Gasóleo", "units": 4},
        ]
    office = {
        "id": "oficina",
        "name": "Oficina",
        "sector": "servicios",
        "building_type": "oficina",
        "units": 2,
        "consumptions": [_heat("calefaccion", "Calefacción", "30 MWh", "oficina_calefaccion")],
    }
    return {"entities": [single, office]}


def _scenario(tmp_path: Path) -> Path:
    root = api.create_blank_project(tmp_path, name="Subtipos", description="", lifetime_years=20)
    return api.scenario_file(root, "actual")


def _demand_buses(scenario: Path) -> dict[str, str]:
    diagram = api.load_diagram(scenario)
    return {b.id: str(b.data["bus"]) for b in diagram.blocks if b.kind == "demand"}


def _series(scenario: Path) -> pd.DataFrame:
    table = ws.scenario_series(scenario)
    assert table is not None
    return table.data


def test_sync_diagram_creates_one_heat_bus_and_demand_per_subtype(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=True)) == []
    buses = _demand_buses(scenario)
    assert buses["dem_unifamiliar_calefaccion_gas_natural"] == "bus_unifamiliar_heat_lt_gas_natural"
    assert buses["dem_unifamiliar_calefaccion_gasoleo"] == "bus_unifamiliar_heat_lt_gasoleo"
    assert "dem_unifamiliar_calefaccion" not in buses
    assert buses["dem_unifamiliar_electricidad"] == "bus_electricidad"  # not split
    assert buses["dem_oficina_calefaccion"] == "bus_oficina_heat_lt"
    labels = api.load_diagram(scenario).labels
    assert labels["bus_unifamiliar_heat_lt_gasoleo"] == "Unifamiliar · calor · Gasóleo"
    # the raw spec (with subtypes) is what is stored; the effective one is flattened
    stored = api.load_consumptions(scenario)
    assert [s.name for s in stored.entities[0].subtypes] == ["Gas natural", "Gasóleo"]
    assert [c.id for c in stored.entities[0].consumptions] == ["electricidad", "calefaccion"]
    effective = ws.load_effective_consumptions(scenario)
    assert effective == cs.flatten(stored)
    assert ws.consumption_problems(scenario) == []
    assert all(state.applied for state in ws.entity_states(scenario).values())


def test_save_consumptions_with_subtypes_writes_demand_series_per_subtype(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=True)) == []
    data = _series(scenario)
    assert {
        "dem_unifamiliar_calefaccion_gas_natural",
        "dem_unifamiliar_calefaccion_gasoleo",
    } <= set(data.columns)
    assert "dem_unifamiliar_calefaccion" not in data.columns
    components = {c["id"]: c for c in api.load_scenario_raw(scenario)["components"]}
    gas = components["dem_unifamiliar_calefaccion_gas_natural"]
    assert gas["profile"] == "ts:dem_unifamiliar_calefaccion_gas_natural"
    # back to no subtypes: the split columns and demands are gone, the type's one is back
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=False)) == []
    data = _series(scenario)
    assert "dem_unifamiliar_calefaccion" in data.columns
    assert not any(c.startswith("dem_unifamiliar_calefaccion_") for c in data.columns)
    assert "bus_unifamiliar_heat_lt_gasoleo" not in api.load_diagram(scenario).buses()


def test_demand_total_equals_type_total(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=False)) == []
    whole = _series(scenario)["dem_unifamiliar_calefaccion"]
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=True)) == []
    data = _series(scenario)
    gas = data["dem_unifamiliar_calefaccion_gas_natural"]
    gasoleo = data["dem_unifamiliar_calefaccion_gasoleo"]
    assert float((gas + gasoleo).sum()) == pytest.approx(float(whole.sum()))
    assert float((gas + gasoleo).sum()) == pytest.approx(8.0 * 10, rel=1e-9)
    assert float(gas.sum()) == pytest.approx(8.0 * 6, rel=1e-9)
    assert (gas + gasoleo).to_numpy() == pytest.approx(whole.to_numpy())


def test_spec_without_subtypes_produces_same_ids_as_before(tmp_path: Path) -> None:
    """Regression: a type without subtypes gives the demand ids, buses and series of v0.3."""
    scenario = _scenario(tmp_path)
    raw = _raw_spec(subtypes=False)
    assert api.apply_consumptions(scenario, raw) == []
    # recorded with the code before subtypes (commit eead053)
    assert _demand_buses(scenario) == {
        "dem_unifamiliar_electricidad": "bus_electricidad",
        "dem_unifamiliar_calefaccion": "bus_unifamiliar_heat_lt",
        "dem_oficina_calefaccion": "bus_oficina_heat_lt",
    }
    assert api.load_diagram(scenario).managed == list(_demand_buses(scenario))
    spec, problems = cs.parse_spec(raw)
    assert spec is not None, problems
    expected = cs.demand_series(
        spec, ws.load_profiles(tmp_path / "Subtipos"), periods=8760, dt_h=1.0
    )
    data = _series(scenario)
    for column in expected.columns:
        assert data[column].to_numpy() == pytest.approx(expected[column].to_numpy())
    assert (
        "subtypes"
        not in yaml.safe_load(ws.consumptions_path(scenario).read_text(encoding="utf-8"))[
            "entities"
        ][0]
    )
    assert ws.load_effective_consumptions(scenario) == api.load_consumptions(scenario)


def test_subtype_rename_keeps_demand_series_and_variability(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=True)) == []
    api.add_variability_case(scenario, "consumption:unifamiliar/calefaccion", 10)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["subtypes"][1]["name"] = "Biomasa"
    assert api.apply_consumptions(scenario, saved) == []
    buses = _demand_buses(scenario)
    assert buses["dem_unifamiliar_calefaccion_biomasa"] == "bus_unifamiliar_heat_lt_biomasa"
    assert "dem_unifamiliar_calefaccion_gasoleo" not in buses
    data = _series(scenario)
    assert "dem_unifamiliar_calefaccion_biomasa" in data.columns
    assert "dem_unifamiliar_calefaccion_gasoleo" not in data.columns
    params = [c.parameter for c in ws.load_variability(scenario).cases]
    assert "consumption:unifamiliar/calefaccion" in params


def test_variability_of_a_split_consumption_scales_every_subtype(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=True)) == []
    params = api.variability_parameters(scenario)
    assert "consumption:unifamiliar/calefaccion" in params  # the user's consumption, not a split
    resolved = vb.apply_case(
        api.load_scenario_raw(scenario),
        vb.VariabilityCase(parameter="consumption:unifamiliar/calefaccion", percent=10),
        consumptions=api.load_consumptions(scenario),
    )
    assert set(resolved.scaled_columns) == {
        "dem_unifamiliar_calefaccion_gas_natural",
        "dem_unifamiliar_calefaccion_gasoleo",
    }
    whole = vb.apply_case(
        api.load_scenario_raw(scenario),
        vb.VariabilityCase(parameter="entity:unifamiliar", percent=10),
        consumptions=api.load_consumptions(scenario),
    )
    assert set(whole.scaled_columns) == {
        "dem_unifamiliar_electricidad",
        "dem_unifamiliar_calefaccion_gas_natural",
        "dem_unifamiliar_calefaccion_gasoleo",
    }


def test_removing_a_subtype_drops_its_demand_bus_and_series(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=True)) == []
    dead = "components[dem_unifamiliar_calefaccion_gasoleo].profile"
    alive = "components[dem_unifamiliar_calefaccion_gas_natural].profile"
    cases = [vb.VariabilityCase(parameter=p, percent=10) for p in (dead, alive)]
    ws.save_variability(scenario, vb.VariabilitySpec(cases=cases))
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["subtypes"] = [saved["entities"][0]["subtypes"][0]]
    saved["entities"][0]["subtypes"][0]["units"] = 10
    assert api.apply_consumptions(scenario, saved) == []
    assert [c.parameter for c in ws.load_variability(scenario).cases] == [alive]
    buses = _demand_buses(scenario)
    assert "dem_unifamiliar_calefaccion_gasoleo" not in buses
    assert "bus_unifamiliar_heat_lt_gasoleo" not in api.load_diagram(scenario).buses()
    assert "dem_unifamiliar_calefaccion_gasoleo" not in _series(scenario).columns
    gas = _series(scenario)["dem_unifamiliar_calefaccion_gas_natural"]
    assert float(gas.sum()) == pytest.approx(80.0, rel=1e-9)


def test_entity_snapshot_and_info_know_the_subtypes(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    assert api.apply_consumptions(scenario, _raw_spec(subtypes=True)) == []
    (single, office) = ws.entity_snapshot(scenario)
    assert single["annual_MWh"] == pytest.approx({"electricity": 30.0, "heat_lt": 80.0})
    assert [(s["id"], s["name"], s["units"]) for s in single["subtypes"]] == [
        ("gas_natural", "Gas natural", 6),
        ("gasoleo", "Gasóleo", 4),
    ]
    assert "subtypes" not in office  # unchanged snapshot without subtypes
    info = cl.EntityInfo.from_snapshot(single)
    assert [(s.id, s.name, s.units) for s in info.subtypes] == [
        ("gas_natural", "Gas natural", 6),
        ("gasoleo", "Gasóleo", 4),
    ]
    assert cl.EntityInfo.from_snapshot(info.to_snapshot()) == info
    cells = api.design_cells(scenario)
    assert {c.key for c in cells} >= {"unifamiliar", "oficina"}
    owners = api.cell_owners(scenario, api.load_diagram(scenario))
    assert owners["bus_unifamiliar_heat_lt_gasoleo"] == "unifamiliar"
    assert owners["dem_unifamiliar_calefaccion_gasoleo"] == "unifamiliar"
    options = api.cell_port_options(
        scenario, api.load_diagram(scenario), "unifamiliar", "heat_pump"
    )
    heat_port = next(v for k, v in options.items() if "bus_unifamiliar_heat_lt_gasoleo" in v)
    assert set(heat_port[:2]) == {
        "bus_unifamiliar_heat_lt_gas_natural",
        "bus_unifamiliar_heat_lt_gasoleo",
    }


def _long_spec(second: str) -> cs.ConsumptionSpec:
    entity = cs.Entity(
        id="residencial_plurifamiliar",
        name="Residencial plurifamiliar",
        units=10,
        consumptions=[
            cs.Consumption(
                id="agua_caliente_sanitaria",
                name="Agua caliente sanitaria",
                carrier=Carrier.HEAT_LT,
                annual=5.0,
                profile="p_calor",
            )
        ],
        subtypes=[
            cs.Subtype(id="gas_natural_a", name="Gas natural A", units=5),
            cs.Subtype(id=cs.slug(second), name=second, units=5),
        ],
    )
    return cs.ConsumptionSpec(entities=[entity])


def test_split_demands_cut_to_the_same_id_are_reported() -> None:
    spec = _long_spec("Gas natural B")
    flat = cs.flatten(spec)
    ids = [cs.demand_id(e, c) for e, c in flat.items()]
    assert ids[0] == ids[1]  # demand_id cuts at 64 characters
    problems = cs.spec_problems(spec, None)
    clash = [p for p in problems if "mismo id de demanda" in p]
    assert len(clash) == 1
    assert "Gas natural A" in clash[0] and "Gas natural B" in clash[0]
    assert "Agua caliente sanitaria" in clash[0] and "acorta" in clash[0]
    short = cs.ConsumptionSpec(entities=[_entity(_subtypes())])
    assert not any("mismo id de demanda" in p for p in cs.spec_problems(short, None))
    other = _long_spec("Biomasa")  # distinct after the cut
    assert not any("mismo id de demanda" in p for p in cs.spec_problems(other, None))
