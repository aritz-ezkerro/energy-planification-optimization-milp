"""Building subtypes inside a building type: model, validation and split (``flatten``)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from milp_energy.domain import Carrier
from milp_energy.domain.components import Boiler
from milp_energy.scenarios import consumptions as cs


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


def test_subtype_names_must_be_unique() -> None:
    twins = [
        cs.Subtype(id="a", name="Gas", units=50),
        cs.Subtype(id="b", name="Gas", units=50),
    ]
    with pytest.raises(ValidationError, match="Gas"):
        _entity(twins)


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
        cs.Subtype(id="s1", name="Caldera de gas", units=60),
        cs.Subtype(id="s2", name="Caldera-de-gas", units=40),
    ]
    entity = _entity(subtypes)
    spec, renames = cs.assign_ids(cs.ConsumptionSpec(entities=[entity]))
    assert [s.id for s in spec.entities[0].subtypes] == ["caldera_de_gas", "caldera_de_gas_2"]
    assert renames.subtypes[("unifamiliar", "s1")] == ("unifamiliar", "caldera_de_gas")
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
