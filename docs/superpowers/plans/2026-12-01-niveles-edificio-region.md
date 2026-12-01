# Niveles edificio y región (v0.3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Distinguir los equipos de cada tipo de edificio («celda», agrupada por sector) de los comunes y externos, en Consumos, Diseño, Resultados, Comparar escenarios y el ejemplo Gorbeialdea, sin tocar el optimizador.

**Architecture:** Enfoque A de la especificación. Cada entidad de consumo gana `sector`, `building_type` y `roof_area_m2`; cada componente gana una etiqueta opcional `entity` que el compilador ignora y que viaja en `scenario.resolved.yaml`. Un módulo puro nuevo, `scenarios/cells.py`, agrupa los componentes en celdas y secciones, calcula P-ROOF y edita el diagrama por celdas; `results/cells.py` hace lo mismo con los resultados de una ejecución. La UI solo llama a `milp_energy.api`. Los consumos eléctricos nuevos van a un bus común (`bus_electricidad`), y el campo `circuit` permite varios buses del mismo vector en una entidad.

**Tech Stack:** Python 3.12, pydantic v2, pandas, Streamlit (AppTest en los tests de UI), pytest. Sin cambios en `compiler/` ni en `solve/`.

**Spec:** `docs/superpowers/specs/2026-12-01-niveles-edificio-region-design.md` (aprobada, incluida la red de calor de biogás de R1 y R3).

## Global Constraints

- Sectores (clave → etiqueta): `domestico` Doméstico, `servicios` Servicios, `industria` Industria, `transporte` Transporte. Sin sector: sección «Sin clasificar» (`sin_clasificar`). Lo común: sección «Comunes y externos» (`comunes`), siempre la última.
- Tipos de edificio: `unifamiliar`, `multifamiliar`, `oficina`, `docencia`, `restaurante`, `residencia`, `comercio`, `hotel`, `salud`, `industrial`, `otro`.
- `roof_area_m2` es el total del tipo (no por edificio). Se escribe con unidad: `"338968.02 m**2"`.
- `units` se muestra como «Número de edificios»; solo multiplica la demanda; `annual` sigue siendo por edificio.
- Transporte no tiene `building_type` ni `roof_area_m2` y no se muestra con «× N».
- P-ROOF: límite de FV de cubierta de una celda = A · ρ · u, con ρ = 0,2 kWp/m² y u = 0,5. En MW: `A * 0.2 * 0.5 / 1000`.
- Componente sin `entity` = común. El compilador ignora `entity`; ninguna restricción ni término nuevo (no hay C-* ni O-* nuevos).
- Consumo eléctrico sin circuito creado de nuevo → bus común `bus_electricidad`, etiqueta «Electricidad (red común)». Calor y frío: un bus por entidad y vector (`bus_<entidad>_<vector>`, ADR 0009) o por circuito (`bus_<entidad>_<vector>_<slug(circuito)>`).
- Los proyectos existentes no se reagrupan al abrirlos: una demanda ya colocada conserva su bus.
- `scale`: se quita de la UI y deja de escribirse; `Scenario` lo acepta (opcional) y lo ignora.
- En cada celda: media por edificio = total ÷ N, y media × N = total. Lo común y el transporte solo muestran el total.
- Gorbeialdea, escenario actual: misma demanda anual por sector y combustible y mismas emisiones, 87 255 tCO₂/a.
- Gorbeialdea: la suma de los límites de FV de cubierta es ≈ 80,0 MW (800 014,86 m² × 0,1 kWp/m²).
- Gorbeialdea R1–R4: óptimos, sin holgura, pocos minutos cada uno, sin binarias por celda.
- Versión de la app: 0.3 (`pyproject.toml` 0.3.0).

## Review Focus

1. **Borrar o renombrar una entidad reasigna mal sus equipos.** Con dos entidades de nombre parecido (`residencial`, `residencial_2`), borrar la primera renombra la segunda a `residencial`; los equipos de la borrada deben desaparecer y los de la otra seguirla. Test: `test_deleting_an_entity_deletes_only_its_equipment` (Task 3).
2. **Dar circuitos a consumos existentes los junta en un bus.** El renombrado de buses de `assign_ids` no debe mover dos circuitos distintos al mismo bus. Test: `test_circuits_split_buses_and_are_never_merged_by_a_rename` (Task 2).
3. **Un proyecto antiguo cambia al abrirlo o deja de ejecutarse.** Las redes eléctricas separadas se conservan y `migrate_project` no reescribe consumos sin campos nuevos; un proyecto con `scale` se abre y se ejecuta. Tests: `test_existing_separate_electricity_buses_are_kept` (Task 2) y `test_old_project_opens_runs_and_shows_cells` (Task 8).
4. **Los resultados cambian al editar los consumos después de ejecutar.** La ejecución guarda una copia de las entidades. Test: `test_run_keeps_a_snapshot_of_the_entities` (Task 3).
5. **El ejemplo cambia la energía o el CO₂ del escenario actual.** Test: `test_build_gorbeialdea` y `test_gorbeialdea_current_emissions` (Task 10).

---

## Fase 1. Datos y Consumos

### Task 1: Campos nuevos del dominio y `scale` fuera de la interfaz

Modelo sugerido: sonnet

**Files:**
- Modify: `src/milp_energy/domain/quantities.py:97` (alias `Area`), `src/milp_energy/domain/components.py:125-127` (`_ComponentBase.entity`), `src/milp_energy/domain/scenario.py:131` (`scale` opcional)
- Modify: `src/milp_energy/scenarios/consumptions.py:57-85` (`Sector`, `BuildingType`, `Consumption.circuit`, campos de `Entity`), `:352-366` (`annual_energy`)
- Modify: `src/milp_energy/workspace.py:104,277,368`, `src/milp_energy/api.py:166-194,592-626,1385-1397`, `src/milp_energy/scenarios/templates.py:156,169,210`, `src/milp_energy/defaults.py:25`
- Modify: `app/views/parametros.py:61-79,107-108` (quitar el selector «Escala»)
- Modify: `tests/snapshots/community_base.yaml:24` (quitar `scale`), `tests/integration/test_ui_project_series.py:39` (quitar la aserción de `info.scale`)
- Test: `tests/unit/test_levels.py` (nuevo)

**Interfaces:**
- Produces: `Area = Annotated[float, _parser("m**2"), _serializer("m**2"), Field(ge=0)]`.
- Produces: `class Sector(StrEnum)` con los cuatro sectores y `class BuildingType(StrEnum)` con los once tipos, en `scenarios/consumptions.py`.
- Produces: `Entity.sector: Sector | None = None`, `Entity.building_type: BuildingType | None = None`, `Entity.roof_area_m2: Area | None = None`; validador: con `sector == "transporte"`, `building_type` y `roof_area_m2` deben ser `None` (mensaje que nombre la entidad y los dos campos).
- Produces: `Consumption.circuit: str | None = Field(default=None, min_length=1)`.
- Produces: `_ComponentBase.entity: Identifier | None = None` (todos los tipos de componente). `api.COMPONENT_FIELDS[kind]` pasa a incluir `"entity"`.
- Produces: `Scenario.scale: Scale | None = None`. `ProjectSettings` y `ProjectInfo` pierden `scale`; `defaults.PROJECT_SCALE` desaparece; ninguna plantilla, esqueleto ni `restore_default_project` escribe `scale`.
- Produces: `cs.annual_energy(spec)` añade las columnas `entity_id`, `sector`, `building_type`, `circuit` (las existentes no cambian).

- [ ] **Step 1: Escribir los tests que fallan** en `tests/unit/test_levels.py`:

```python
def test_entity_accepts_sector_type_roof_and_circuit() -> None:
    raw = {"entities": [{
        "id": "unifamiliar", "name": "Unifamiliar", "sector": "domestico",
        "building_type": "unifamiliar", "units": 3880, "roof_area_m2": "338968.02 m**2",
        "consumptions": [{"id": "calefaccion_gas", "name": "Calefacción gas", "carrier": "heat_lt",
                          "circuit": "Gas natural", "annual": "1.2 MWh",
                          "profile": "unifamiliar_calefaccion"}]}]}
    spec, problems = cs.parse_spec(raw)
    assert problems == [] and spec is not None
    entity = spec.entities[0]
    assert entity.sector == "domestico" and entity.roof_area_m2 == pytest.approx(338968.02)
    assert entity.consumptions[0].circuit == "Gas natural"
    assert cs.parse_spec(cs.dump_spec(spec))[0] == spec
    row = cs.annual_energy(spec).iloc[0]
    assert (row.sector, row.circuit, row.annual_total_MWh) == ("domestico", "Gas natural", pytest.approx(1.2 * 3880))

def test_transport_has_no_building_type_or_roof() -> None:
    _, problems = cs.parse_spec({"entities": [{"id": "ligero", "name": "Ligero",
                                               "sector": "transporte", "building_type": "oficina"}]})
    assert any("building_type" in p for p in problems)

def test_old_consumption_files_dump_without_new_fields() -> None:
    spec, _ = cs.parse_spec({"entities": [{"id": "a", "name": "A", "units": 2, "consumptions": []}]})
    dumped = cs.dump_spec(spec)["entities"][0]
    assert not {"sector", "building_type", "roof_area_m2"} & set(dumped)

def test_entity_tag_and_legacy_scale_are_accepted(project_scenario: Path) -> None:
    raw = yaml.safe_load(project_scenario.read_text(encoding="utf-8"))
    assert raw["scale"] == "district"            # legacy key still in the fixture
    raw["components"][0]["entity"] = "unifamiliar"
    project_scenario.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    assert api.validate_scenario_file(project_scenario).errors == []

def test_new_projects_do_not_write_scale(tmp_path: Path) -> None:
    root = api.create_blank_project(tmp_path, name="P", lifetime_years=20)
    assert "scale" not in (root / "project.yaml").read_text(encoding="utf-8")
    assert "scale" not in api.load_scenario_raw(api.scenario_file(root, "actual"))
    assert "scale" not in template_scenario("community")
```

- [ ] **Step 2: Ejecutar y ver que fallan:** `uv run --no-sync pytest tests/unit/test_levels.py -q`
- [ ] **Step 3: Implementar** los campos y la retirada de `scale` descritos en *Interfaces*. En `parametros.py`, el `digest` de la clave del formulario deja de incluir `raw.get('scale')` y el guardado deja de escribir `new["scale"]`; los dos parámetros que quedan (tasa de descuento, horizonte) pasan a dos columnas. En `diseno.py`, `field_widget` no debe mostrar `entity` como texto libre: hasta la Task 7, exclúyelo de `values` en `block_form` (línea 445) igual que los puertos.
- [ ] **Step 4: Ejecutar y ver que pasan:** `uv run --no-sync pytest tests/unit/test_levels.py tests/unit/test_diagram.py tests/unit/test_domain.py tests/unit/test_templates.py tests/integration/test_ui_project_series.py -q`; después `uv run --no-sync ruff check . ; uv run --no-sync mypy src`.
- [ ] **Step 5: Commit:** `git add -A src app tests ; uv run --no-sync git commit -m "Datos v0.3: sector, tipo, cubierta, circuito y etiqueta de celda; scale fuera de la interfaz" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"`

### Task 2: Buses por circuito y red eléctrica común

Modelo sugerido: opus

**Files:**
- Modify: `src/milp_energy/scenarios/consumptions.py:175-207` (ids y etiquetas de bus), `:213-276` (`Renames`, `assign_ids`), `:372-437` (`sync_diagram`, `_bus_for`)
- Modify: `src/milp_energy/workspace.py:715-747` (`save_consumptions` pasa `moved`)
- Modify: `tests/integration/test_flow_corrections.py:24-185` (adaptar a la red común; ver Step 1)
- Test: `tests/integration/test_levels.py` (nuevo)

**Interfaces:**
- Produces: `COMMON_ELECTRICITY_BUS = "bus_electricidad"`, `COMMON_ELECTRICITY_LABEL = "Electricidad (red común)"`.
- Produces: `own_bus_id(entity: Entity, carrier: str, circuit: str | None = None) -> str` → `bus_<entity.id>_<carrier>` o `bus_<entity.id>_<carrier>_<slug(circuit)>`, recortado a 64.
- Produces: `bus_label(entity: Entity, carrier: str, circuit: str | None = None) -> str` → «Unifamiliar · calor» o «Unifamiliar · calor · Gas natural».
- Produces: `default_bus_id(entity: Entity, consumption: Consumption) -> str` → `COMMON_ELECTRICITY_BUS` si el vector es electricidad y no hay circuito; si no, `own_bus_id(entity, carrier, consumption.circuit)`.
- Produces: `Renames.moved: set[str]` (ids de demanda cuyo vector o circuito cambió); `assign_ids` no genera renombrado de bus para esos consumos (igual que hoy con el cambio de vector) y calcula los buses antiguos y nuevos con su circuito.
- Produces: `sync_diagram(diagram: dg.Diagram, spec: ConsumptionSpec, *, moved: Collection[str] = ()) -> dg.Diagram`. Regla de colocación de una demanda nueva o movida: (1) el bus de otra demanda ya colocada de la misma entidad, vector y circuito que no esté en `moved`; (2) si no, `_bus_for(new, block_id, default_bus_id(e, c), carrier)`. Una demanda existente no movida conserva su bus como hoy. Etiquetas: `bus_label` para cada (vector, circuito) propio y `COMMON_ELECTRICITY_LABEL` para el bus común.

- [ ] **Step 1: Escribir los tests que fallan** en `tests/integration/test_levels.py` (helpers `_consumption` y `_project` iguales que en `test_flow_corrections.py:16-18,62-64`; `_cells()` devuelve, en este orden, `unifamiliar` (doméstico, tipo unifamiliar, 10 edificios, `roof_area_m2: "338968.02 m**2"`, «Electricidad» 3 MWh y «Calefacción» 8 MWh), `oficina` (servicios, tipo oficina, 2 edificios, «Electricidad» 20 MWh y «Calefacción» 30 MWh) y `multifamiliar` (doméstico, tipo multifamiliar, 4 edificios, «Calefacción» 6 MWh), con los perfiles `unifamiliar_*`, `oficina_*` y `multifamiliar_*`; las Tasks 3 y 6 reutilizan estos helpers):

```python
def test_new_electricity_consumptions_share_one_common_bus(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    bus = {b.id: b.data["bus"] for b in d.blocks if b.kind == "demand"}
    assert bus["dem_unifamiliar_electricidad"] == bus["dem_oficina_electricidad"] == "bus_electricidad"
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt"
    assert d.labels["bus_electricidad"] == "Electricidad (red común)"

def test_circuits_split_buses_and_are_never_merged_by_a_rename(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    spec = _cells()
    spec["entities"][0]["consumptions"] += [
        _consumption("acs", "ACS", "heat_lt", "2 MWh", "unifamiliar_acs")]
    assert api.apply_consumptions(scenario, spec) == []      # one heat bus, no circuits
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    heat = [c for c in saved["entities"][0]["consumptions"] if c["carrier"] == "heat_lt"]
    heat[0]["circuit"], heat[1]["circuit"] = "Gas natural", "Gasóleo C"
    assert api.apply_consumptions(scenario, saved) == []
    bus = {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt_gas_natural"
    assert bus["dem_unifamiliar_acs"] == "bus_unifamiliar_heat_lt_gasoleo_c"

def test_existing_separate_electricity_buses_are_kept(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    d.blocks.append(dg.Block("bus_oficina_electricity", dg.BUS_KIND,
                             {"id": "bus_oficina_electricity", "carrier": "electricity"}))
    d.block("dem_oficina_electricidad").data["bus"] = "bus_oficina_electricity"
    assert api.save_diagram(scenario, d)[0]
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][1]["consumptions"].append(
        _consumption("clima", "Climatización", "electricity", "5 MWh", "oficina_electricidad"))
    assert api.apply_consumptions(scenario, saved) == []
    bus = {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}
    assert bus["dem_oficina_electricidad"] == bus["dem_oficina_climatizacion"] == "bus_oficina_electricity"
    stamp = api.ws.consumptions_path(scenario).stat().st_mtime_ns
    api.migrate_project(root)
    assert api.ws.consumptions_path(scenario).stat().st_mtime_ns == stamp
```

  Adaptar `test_flow_corrections.py` a la red común: añadir a la segunda entidad de `_two_entities()` el consumo `_consumption("calor", "calor", "heat_lt", "5 MWh", "unifamiliar_calefaccion")`; en `test_renamed_entities_…` los buses esperados pasan a `["bus_electricidad", "bus_residencial_heat_lt", "bus_servicios_heat_lt"]`, `demands["dem_servicios_electricidad"] == "bus_electricidad"` y la etiqueta comprobada es `diagram.labels["bus_servicios_heat_lt"] == "Servicios · calor"`; `test_renaming_keeps_a_merge_of_buses` y `test_new_consumption_joins_the_group_of_its_entity_bus` fusionan los buses `heat_lt` en vez de los eléctricos (miembros esperados `["bus_residencial_unifamiliar_heat_lt", "bus_servicios_heat_lt"]`, demanda restaurada `dem_servicios_calor`, consumo nuevo de calor «Suelo radiante» → `dem_residencial_unifamiliar_suelo_radiante` en el grupo); en `test_migration_…` los buses esperados ganan `"bus_residencial_unifamiliar_heat_lt"` (la migración heredada conserva los buses eléctricos por entidad).
- [ ] **Step 2: Ejecutar y ver que fallan:** `uv run --no-sync pytest tests/integration/test_levels.py tests/integration/test_flow_corrections.py -q`
- [ ] **Step 3: Implementar** según *Interfaces*. `legacy_bus_id` no cambia; su renombrado apunta a `own_bus_id(new_entity, carrier, circuit)`, de modo que un proyecto anterior a ADR 0009 conserva buses eléctricos por entidad.
- [ ] **Step 4: Ejecutar y ver que pasan** (mismo comando más `tests/integration/test_ui_workflow.py -m "not slow"`), y `ruff check` y `mypy src`.
- [ ] **Step 5: Commit:** `"Consumos v0.3: circuitos y red eléctrica común para los consumos nuevos"` (con la línea Co-Authored-By).

### Task 3: Etiquetas que siguen a la entidad y copia de las entidades en cada ejecución

Modelo sugerido: sonnet

**Files:**
- Create: `src/milp_energy/scenarios/cells.py` (de momento solo `retag_blocks` y `entity_blocks`)
- Modify: `src/milp_energy/workspace.py:715-747` (`save_consumptions`), y funciones nuevas `origin_scenario`, `entity_snapshot`
- Modify: `src/milp_energy/results/export.py:22-23` (constante `ENTITIES`), `src/milp_energy/api.py:265-331` (`run_scenario`), `:479-520` (`RunData`, `load_run`), aliases de `:1433-1475`
- Modify: `tests/conftest.py` (recibe `GUIDED_SPEC` y `designed_project` desde `tests/integration/test_ui_workflow.py:17-86`, con un parámetro nuevo `spec`), `tests/integration/test_ui_workflow.py` (los importa con `from tests.conftest import …`)
- Test: `tests/integration/test_levels.py`

**Interfaces:**
- Produces (`scenarios/cells.py`): `retag_blocks(diagram: dg.Diagram, renames: Mapping[str, str], removed: Collection[str]) -> dg.Diagram`: borra primero los bloques cuya `entity` está en `removed` y después cambia `entity` según `renames` (ids antiguos). `entity_blocks(diagram: dg.Diagram, entity_id: str) -> list[str]`: ids de los bloques con esa etiqueta.
- Produces (`workspace.save_consumptions`): `removed = {e.id for e in previous.entities} - {e.id for e in parsed.entities}` (ids **antes** de `assign_ids`; la UI conserva el id antiguo de cada entidad). Si hay `renames.entities` o `removed`, el diagrama devuelto pasa por `retag_blocks`, también cuando la especificación tiene problemas.
- Produces: `ws.origin_scenario(scenario_path: Path) -> Path` (un caso de variabilidad `scenarios/variability/<id>/<caso>.yaml` → `scenarios/<id>.yaml`; cualquier otro, el mismo) y `ws.entity_snapshot(scenario_path: Path) -> list[dict[str, Any]]` con, por entidad, `id, name, sector, building_type, units, roof_area_m2, annual_MWh` (`{carrier: MWh/a total}`); lista vacía si no hay consumos.
- Produces: `ENTITIES = "entities.json"`; `run_scenario` crea `run_dir` y escribe `{"entities": ws.entity_snapshot(scenario_path)}` antes de resolver. `RunData.entities: list[dict[str, Any]] = field(default_factory=list)`, leído por `load_run` (vacío en ejecuciones antiguas).
- Produces: `api.entity_blocks(scenario_path: Path, entity_id: str) -> list[str]` (nombres visibles de los equipos, para el diálogo de borrado).
- Produces: `designed_project(base: Path, *, periods: int = 8760, spec: dict[str, Any] | None = None) -> tuple[Path, Path]` en `tests/conftest.py`.

- [ ] **Step 1: Escribir los tests que fallan:**

```python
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

def test_deleting_an_entity_deletes_only_its_equipment(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    spec = _cells()
    spec["entities"][1]["name"] = spec["entities"][0]["name"]      # «Unifamiliar» twice
    assert api.apply_consumptions(scenario, spec) == []
    d = api.load_diagram(scenario)
    d, first = dg.add_block(d, "heat_pump"); d.block(first).data["entity"] = "unifamiliar"
    d, second = dg.add_block(d, "heat_pump"); d.block(second).data["entity"] = "unifamiliar_2"
    assert api.save_diagram(scenario, d)[0]
    assert api.entity_blocks(scenario, "unifamiliar") != []
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    del saved["entities"][0]
    assert api.apply_consumptions(scenario, saved) == []
    d = api.load_diagram(scenario)
    assert not d.has(first)
    assert d.block(second).data["entity"] == "unifamiliar"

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
```

- [ ] **Step 2: Ejecutar y ver que fallan:** `uv run --no-sync pytest tests/integration/test_levels.py -q`
- [ ] **Step 3: Implementar** según *Interfaces*. En `save_consumptions`, borra los equipos y las demandas de las entidades eliminadas **antes** de `dg.rename_ids`: `rename_ids` conserva el primero de dos ids iguales, y la demanda renombrada de `unifamiliar_2` chocaría con la de la `unifamiliar` borrada. Añade al test de borrado `assert len([b for b in d.blocks if b.kind == "demand"]) == 3` (las dos de la entidad borrada desaparecen). Para los barridos y variantes (`scenarios/variants|sweeps`) `entity_snapshot` devuelve `[]`: sus equipos se verán como comunes o «Sin clasificar».
- [ ] **Step 4: Ejecutar y ver que pasan:** `uv run --no-sync pytest tests/integration/test_levels.py tests/integration/test_ui_workflow.py tests/unit/test_architecture.py -q`, `ruff check`, `mypy src`.
- [ ] **Step 5: Commit:** `"Equipos etiquetados por entidad: renombrar, borrar y copia en cada ejecución"`.

### Task 4: Paso «Consumos»: sector, tipo, edificios, cubierta y circuito

Modelo sugerido: sonnet

**Files:**
- Modify: `app/views/consumos.py:34-35` (columna «Circuito»), `:82-134` (filas ↔ consumos), `:137-172` (`pending_edits`, `entity_title`), `:175-246` (`entity_editor`), `:249-269` (`confirm_delete`), `:282-309` (lista agrupada y formulario nuevo)
- Modify: `src/milp_energy/api.py` aliases (`SECTORS`, `SECTOR_LABELS`, `BUILDING_TYPE_LABELS`, definidos en `scenarios/cells.py`)
- Test: `tests/integration/test_ui_workflow.py`

**Interfaces:**
- Consumes: `Entity.sector/building_type/roof_area_m2`, `Consumption.circuit` (Task 1); `api.entity_blocks` (Task 3).
- Produces (`scenarios/cells.py`): `SECTORS: tuple[str, ...]`, `SECTOR_LABELS: dict[str, str]` (incluye `sin_clasificar` y `comunes`), `UNCLASSIFIED = "sin_clasificar"`, `COMMON = "comunes"`, `BUILDING_TYPE_LABELS: dict[str, str]` (once tipos, etiqueta en español con mayúscula).
- Produces (UI): en cada entidad, selectores «Sector» (con «Sin clasificar» = `None`) y «Tipo de edificio» (oculto si el sector es transporte), «Número de edificios» (oculto y fijado a 1 en transporte) y «Cubierta (m², total del tipo)» (vacío = `None`, se guarda como `"<valor> m**2"`). Columna opcional «Circuito» en la tabla. Lista con un `st.subheader` por sección en el orden de `SECTORS`, después «Sin clasificar». El diálogo de borrado lista `api.entity_blocks(...)` con el texto «Se borrarán también sus equipos: …».

- [ ] **Step 1: Escribir el test que falla:**

```python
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
```

- [ ] **Step 2: Ejecutar y ver que falla:** `uv run --no-sync pytest tests/integration/test_ui_workflow.py -k "consumption" -q`
- [ ] **Step 3: Implementar.** Carga el skill `developing-with-streamlit` antes de tocar la vista. El texto introductorio pasa de «unidades» a «edificios» y explica que el nivel (edificio o común) sale de aquí.
- [ ] **Step 4: Ejecutar y ver que pasa** (`-k "consumption or pages_render"`), `ruff check`, `mypy src`.
- [ ] **Step 5: Commit:** `"Consumos: sector, tipo de edificio, número de edificios, cubierta y circuito"`.

---

## Fase 2. Diseño por celdas

### Task 5: Modelo de celdas y P-ROOF

Modelo sugerido: sonnet

**Files:**
- Modify: `src/milp_energy/scenarios/cells.py` (modelo puro de celdas)
- Modify: `src/milp_energy/defaults.py` (sección nueva «Cubierta»), `docs/MATH_FORMULATION.md` §6 (fila P-ROOF)
- Test: `tests/unit/test_cells.py` (nuevo)

**Interfaces:**
- Produces (`defaults.py`): `ROOF_PV_DENSITY_KWP_PER_M2: Final = 0.2` y `ROOF_PV_USABLE_SHARE: Final = 0.5`, con su fuente (supuestos del ejemplo Gorbeialdea).
- Produces: `roof_pv_limit_mw(roof_area_m2: float) -> float` (P-ROOF, en MW).
- Produces: `class Sizing(NamedTuple): existing: float; total: float; maximum: float | None; unit: str` (`"MW"`, `"MWh"`).
- Produces: `@dataclass(frozen=True) class EntityInfo` con `id, name, sector: str | None, building_type: str | None, units: int, roof_area_m2: float | None, annual_mwh: dict[str, float]`; `from_entity(cls, entity: Entity) -> EntityInfo`, `from_snapshot(cls, data: Mapping[str, Any]) -> EntityInfo`, `to_snapshot(self) -> dict[str, Any]` (Task 3 pasa a usarlo); propiedad `section -> str`.
- Produces: `@dataclass(frozen=True) class CellLine: label: str; carrier: str; unit: str; existing: float; total: float; maximum: float | None; components: tuple[str, ...]`.
- Produces: `@dataclass(frozen=True) class Cell: key: str; name: str; section: str; building_type: str | None; units: int | None; equipment: tuple[CellLine, ...]; demand: tuple[CellLine, ...]; networks: tuple[str, ...] = ()` y `per_building(self, value: float) -> float | None` (`None` si `units is None`).
- Produces: `build_cells(entities: Sequence[EntityInfo], components: Sequence[Mapping[str, Any]], sizes: Mapping[str, Sizing], names: Mapping[str, str], *, carriers: Mapping[str, str], networks: Mapping[str, tuple[str, ...]] | None = None, min_total: float | None = None) -> list[Cell]`. Devuelve las celdas en el orden de `sections`: una por entidad (aunque no tenga equipos) y la celda `comunes` al final con los componentes sin `entity`. Las demandas no son equipos. Las líneas se suman por (nombre, unidad); `carrier` es el del bus de salida (`output_el` en la CHP). Las líneas de consumo salen de `annual_mwh` (etiqueta «Consumo <vector en español>», unidad `"MWh/a"`). `units` vale `None` en transporte y en `comunes`. Un componente etiquetado con una entidad desconocida crea una celda «Sin clasificar» con su id como nombre. `min_total` oculta las líneas con `total < min_total` (resultados).
- Produces: `sections(cells: Sequence[Cell]) -> list[tuple[str, str, list[Cell]]]`: (clave, etiqueta, celdas) en el orden `SECTORS`, `sin_clasificar`, `comunes`, sin secciones vacías salvo `comunes`.
- Produces: `design_sizes(components: Sequence[Mapping[str, Any]]) -> dict[str, Sizing]`: valida cada componente con `TypeAdapter(Component)` en modo estricto (los que no pasan se ignoran); `existing` = capacidad existente, `total` = existente, `maximum` = `capacity.upper_bound` si se invierte; almacenamiento en MWh; red y suministros: `total = max_power or 0`.

- [ ] **Step 1: Escribir los tests que fallan** (`tests/unit/test_cells.py`):

```python
def test_p_roof_limit() -> None:
    assert cl.roof_pv_limit_mw(338968.02) == pytest.approx(33.896802)
    assert cl.roof_pv_limit_mw(338968.02) / 3880 * 1000 == pytest.approx(8.736, abs=1e-3)

def test_cells_are_grouped_by_sector_with_common_last() -> None:
    entities = [
        cl.EntityInfo("ligero", "Ligero", "transporte", None, 1, None, {"electricity": 100.0}),
        cl.EntityInfo("unifamiliar", "Unifamiliar", "domestico", "unifamiliar", 3880, 338968.02,
                      {"heat_lt": 3880.0}),
        cl.EntityInfo("viejo", "Viejo", None, None, 2, None, {}),
    ]
    components = [
        {"id": "bdc", "type": "heat_pump", "entity": "unifamiliar", "input": "bus_electricidad",
         "output": "bus_unifamiliar_heat_lt"},
        {"id": "red", "type": "grid_import", "bus": "bus_electricidad"},
    ]
    sizes = {"bdc": cl.Sizing(0.0, 77.6, None, "MW"), "red": cl.Sizing(0.0, 200.0, None, "MW")}
    carriers = {"bus_electricidad": "electricity", "bus_unifamiliar_heat_lt": "heat_lt"}
    cells = cl.build_cells(entities, components, sizes, {"bdc": "Bomba de calor"}, carriers=carriers)
    assert [k for k, _, _ in cl.sections(cells)] == ["domestico", "transporte", "sin_clasificar", "comunes"]
    uni = next(c for c in cells if c.key == "unifamiliar")
    (line,) = uni.equipment
    assert (line.label, line.carrier) == ("Bomba de calor", "heat_lt")
    assert uni.per_building(line.total) == pytest.approx(0.02)
    assert uni.per_building(line.total) * uni.units == pytest.approx(line.total)
    assert uni.demand[0].total == pytest.approx(3880.0)
    assert next(c for c in cells if c.key == "ligero").per_building(1.0) is None
    assert cells[-1].key == "comunes" and cells[-1].units is None

def test_same_technology_lines_are_added_and_unknown_tags_are_unclassified() -> None:
    components = [{"id": f"pv{i}", "type": "renewable", "entity": "x", "bus": "b"} for i in (1, 2)]
    sizes = {c["id"]: cl.Sizing(0.0, 1.5, 4.0, "MW") for c in components}
    names = {"pv1": "FV cubierta", "pv2": "FV cubierta"}
    (cell, _) = cl.build_cells([], components, sizes, names, carriers={"b": "electricity"})
    assert (cell.section, cell.name) == ("sin_clasificar", "x")
    assert cell.equipment[0].total == pytest.approx(3.0)
    assert cell.equipment[0].maximum == pytest.approx(8.0)

def test_design_sizes_reads_existing_and_maximum() -> None:
    sizes = cl.design_sizes([
        {"id": "c", "type": "boiler", "technology": "gas_boiler", "input": "g", "output": "h",
         "capacity": {"existing": "2 MW", "invest": True, "max": "3 MW"}},
        {"id": "s", "type": "storage", "technology": "li_ion", "bus": "e",
         "capacity": {"invest": True, "max_energy": "10 MWh"}},
    ])
    assert sizes["c"] == cl.Sizing(2.0, 2.0, 5.0, "MW")
    assert sizes["s"] == cl.Sizing(0.0, 0.0, 10.0, "MWh")
```

- [ ] **Step 2: Ejecutar y ver que fallan:** `uv run --no-sync pytest tests/unit/test_cells.py -q`
- [ ] **Step 3: Implementar** y añadir en `MATH_FORMULATION.md` §6 la fila **P-ROOF**: «Límite de FV de cubierta de una celda: $\bar P = A\,\rho\,u$ (A: m² de cubierta del tipo, ρ = 0,2 kWp/m², u = 0,5). Solo propone el `capacity.max` de la FV de cubierta al añadirla a una celda; no entra en el modelo.» `ws.entity_snapshot` (Task 3) pasa a construirse con `EntityInfo.from_entity(e).to_snapshot()`.
- [ ] **Step 4: Ejecutar y ver que pasan** (`tests/unit/test_cells.py tests/integration/test_levels.py tests/unit/test_architecture.py`), `ruff check`, `mypy src`.
- [ ] **Step 5: Commit:** `"Celdas por tipo de edificio y fórmula P-ROOF"`.

### Task 6: Editar el diseño por celdas (puertos, equipos y red de calor común)

Modelo sugerido: sonnet

**Files:**
- Modify: `src/milp_energy/scenarios/cells.py`
- Modify: `src/milp_energy/api.py` (sección «UI support: energy-flow diagram», tras `diagram_report`, `:1362-1371`)
- Test: `tests/integration/test_levels.py`

**Interfaces:**
- Produces: `STORAGE_CARRIER: dict[str, str] = {"battery": "electricity", "heat_storage": "heat_lt"}`, `ROOF_PV_PRESET = "pv"`.
- Produces: `cell_buses(diagram: dg.Diagram, spec: ConsumptionSpec, entity_id: str) -> dict[str, list[str]]`: vector → buses (o grupos) donde están conectadas las demandas de la entidad, sin repetir.
- Produces: `port_options(diagram: dg.Diagram, spec: ConsumptionSpec, entity_id: str | None, preset: str) -> dict[str, list[str]]`: por cada puerto del tipo del preset (`dg.PORTS`), los buses del vector esperado (`dg.EXPECTED_CARRIER`, o `STORAGE_CARRIER` para almacenamiento): primero los de la celda; si la celda no tiene ninguno de ese vector (p. ej. el combustible de una caldera), todos los del diagrama. Para `entity_id=None`, todos.
- Produces: `add_to_cell(diagram: dg.Diagram, spec: ConsumptionSpec, entity_id: str | None, preset: str, ports: Mapping[str, str]) -> tuple[dg.Diagram, str]`: `dg.add_block`, pone `entity` (si no es `None`), conecta cada puerto con `dg.connect` en el sentido de la energía (entrada: bus → bloque; salidas y suministros: bloque → bus; almacenamiento y consumos: bus → bloque). Con `preset == ROOF_PV_PRESET`, `entity_id` y `roof_area_m2`, `capacity = {"invest": True, "max": f"{round(roof_pv_limit_mw(A), 6)} MW"}`. Un puerto sin bus deja el bloque como borrador.
- Produces: `connect_heat_network(diagram: dg.Diagram, spec: ConsumptionSpec, entity_ids: Sequence[str], label: str) -> tuple[dg.Diagram, str]`: fusiona con `dg.merge_buses` los buses `heat_lt` de esas celdas y pone `diagram.labels[group] = label`; `dg.DiagramError` si quedan menos de dos buses distintos.
- Produces: `cell_networks(diagram: dg.Diagram, spec: ConsumptionSpec) -> dict[str, tuple[str, ...]]`: entidad → etiquetas de los grupos `heat_lt` en los que está.
- Produces (api): `design_cells(scenario_path: Path, diagram: dg.Diagram | None = None) -> list[Cell]` (nombres desde `catalog_for_scenario`, después `description`, después el id), `cell_port_options(scenario_path: Path, diagram: dg.Diagram, entity_id: str | None, preset: str) -> dict[str, list[str]]`, `add_cell_block(scenario_path: Path, diagram: dg.Diagram, entity_id: str | None, preset: str, ports: Mapping[str, str]) -> tuple[dg.Diagram, str]`, `connect_heat_network(scenario_path: Path, diagram: dg.Diagram, entity_ids: Sequence[str], label: str) -> tuple[dg.Diagram, str]`, `cell_sections = cl.sections`, y los alias `Cell`, `CellLine`, `roof_pv_limit_mw`.

- [ ] **Step 1: Escribir los tests que fallan** (con `_cells()` de la Task 2):

```python
def test_heat_pump_added_to_a_cell_connects_to_its_buses(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    options = api.cell_port_options(scenario, d, "unifamiliar", "heat_pump")
    assert options == {"input": ["bus_electricidad"], "output": ["bus_unifamiliar_heat_lt"]}
    d, block = api.add_cell_block(scenario, d, "unifamiliar", "heat_pump",
                                  {k: v[0] for k, v in options.items()})
    data = d.block(block).data
    assert (data["entity"], data["input"], data["output"]) == (
        "unifamiliar", "bus_electricidad", "bus_unifamiliar_heat_lt")
    assert api.save_diagram(scenario, d)[0]
    uni = next(c for c in api.design_cells(scenario) if c.key == "unifamiliar")
    assert [line.components for line in uni.equipment] == [(block,)]

def test_roof_pv_of_a_cell_takes_the_p_roof_limit(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d, block = api.add_cell_block(scenario, api.load_diagram(scenario), "unifamiliar", "pv",
                                  {"bus": "bus_electricidad"})
    assert d.block(block).data["capacity"] == {"invest": True, "max": "33.896802 MW"}
    d, common = api.add_cell_block(scenario, d, None, "pv", {"bus": "bus_electricidad"})
    assert "entity" not in d.block(common).data

def test_heat_network_merges_the_heat_buses_of_its_cells(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d, group = api.connect_heat_network(scenario, api.load_diagram(scenario),
                                        ["unifamiliar", "multifamiliar"], "Red de calor")
    assert sorted(dg.group_members(d, group)) == ["bus_multifamiliar_heat_lt", "bus_unifamiliar_heat_lt"]
    assert d.labels[group] == "Red de calor"
    with pytest.raises(dg.DiagramError):
        api.connect_heat_network(scenario, d, ["unifamiliar"], "Otra")
```

- [ ] **Step 2: Ejecutar y ver que fallan:** `uv run --no-sync pytest tests/integration/test_levels.py -k "cell or heat_network" -q`
- [ ] **Step 3: Implementar** según *Interfaces*.
- [ ] **Step 4: Ejecutar y ver que pasan**, `ruff check`, `mypy src`.
- [ ] **Step 5: Commit:** `"Diseño por celdas: añadir equipos, FV de cubierta con P-ROOF y red de calor común"`.

### Task 7: Paso «Diseño»: pestañas «Celdas» y «Conexiones»

Modelo sugerido: sonnet

**Files:**
- Create: `app/cells_view.py` (dibujo de celdas compartido por Diseño y Resultados; sin lógica de modelado)
- Modify: `app/views/diseno.py:126-131` (texto), `:148-152` (pestañas), `:339-350` (`field_widget`), `:445-449` (`block_form`), `:773-774`
- Test: `tests/integration/test_ui_workflow.py`

**Interfaces:**
- Consumes: `api.design_cells`, `api.cell_sections`, `api.cell_port_options`, `api.add_cell_block`, `api.connect_heat_network`, `api.SECTOR_LABELS`.
- Produces (`app/cells_view.py`): `power_text(mw: float) -> str` (kW por debajo de 1 MW; MW si no; MWh igual), `cell_table(cell: api.Cell) -> pd.DataFrame` (columnas «Equipo», «Media por edificio», «Total»; «Media por edificio» vacía si `cell.units is None`; la FV de cubierta añade «(máx. X por edificio)» con `cell.per_building(line.maximum)`), `render_sections(sections: list[tuple[str, str, list[api.Cell]]], *, key: str, add: Callable[[api.Cell], None] | None = None) -> None` (un `st.subheader` por sección, un contenedor con borde por celda con su nombre, «× N edificios» si `units` no es `None`, su tabla y, si `add`, el formulario de añadir; si `cell.networks`, «Conectada a: …»).
- Produces (Diseño): pestañas `["Celdas", "Conexiones", "Series de suministro", "Catálogo de tecnologías"]`; «Conexiones» es el lienzo actual (`diagram_tab`). En cada celda, un expander «Añadir equipo» con un selector «Equipo» (`key=f"cell-add:{cell.key}:preset"`, presets de `defaults.BLOCK_PRESETS` sin buses ni demandas), un selector por puerto solo si `cell_port_options` da más de una opción, y el botón `f"Añadir a «{cell.name}»"`, que llama a `add_cell_block` y a `persist`. En «Comunes y externos», además, un expander «Red de calor común» (multiselección «Celdas conectadas», nombre, botón «Conectar a la red de calor»). En `block_form`, el campo `entity` es un selector «Celda» con «Común» (`None`) y las entidades por nombre.

- [ ] **Step 1: Escribir el test que falla:**

```python
SECTOR_SPEC = copy.deepcopy(GUIDED_SPEC)
SECTOR_SPEC["entities"][0] |= {"sector": "domestico", "building_type": "unifamiliar"}

def test_design_cells_tab_adds_equipment_to_a_cell(tmp_path: Path) -> None:
    root, scenario = designed_project(tmp_path, spec=SECTOR_SPEC)
    at = _app(root, "diseno")
    assert not at.exception, at.exception
    assert {"Doméstico", "Comunes y externos"} <= {s.value for s in at.subheader}
    assert "Conexiones" in [t.label for t in at.tabs]
    at.selectbox(key="cell-add:residencial_a:preset").set_value("heat_pump").run()
    _button(at, "Añadir a «Residencial A»").click().run()
    assert not at.exception, at.exception
    tagged = [b for b in api.load_diagram(scenario).blocks if b.data.get("entity") == "residencial_a"]
    assert [b.kind for b in tagged] == ["heat_pump"]
```

- [ ] **Step 2: Ejecutar y ver que falla:** `uv run --no-sync pytest tests/integration/test_ui_workflow.py -k "design" -q`
- [ ] **Step 3: Implementar.** Carga el skill `developing-with-streamlit`. Estilo de las celdas coherente con las cajas de `results_dashboard.py`. `test_design_page_merges_and_dissolves_buses` debe seguir pasando (el botón «Disolver» vive en «Conexiones»).
- [ ] **Step 4: Ejecutar y ver que pasa** (`-k "design or pages_render"`), `ruff check`, `mypy src`.
- [ ] **Step 5: Commit:** `"Diseño: vista de celdas por sector y lienzo en «Conexiones»"`.

---

## Fase 3. Resultados y comparación

### Task 8: Celdas de una ejecución y tabla por celda entre escenarios

Modelo sugerido: sonnet

**Files:**
- Create: `src/milp_energy/results/cells.py`
- Modify: `src/milp_energy/api.py` (junto a `run_overview`, `:523-538`, y a `compare_runs`, `:1049-1092`)
- Test: `tests/unit/test_cells.py`, `tests/integration/test_levels.py`

**Interfaces:**
- Produces: `installed_sizes(capacities: pd.DataFrame, components: Mapping[str, Mapping[str, Any]]) -> dict[str, Sizing]`: flujo principal como `overview._capacity_rows` (MW; CHP por `output_el`; almacenamiento: energía en MWh); red y suministros: total de su fila en MW; `maximum=None`.
- Produces: `run_cells(*, scenario: Mapping[str, Any], capacities: pd.DataFrame, technologies: Mapping[str, Any], entities: Sequence[Mapping[str, Any]]) -> list[Cell]` (nombres con `overview._component_name`; `min_total=overview.MIN_CAPACITY`).
- Produces: `compare_cells(cells_by_run: Mapping[str, Sequence[Cell]]) -> pd.DataFrame` con columnas `["section", "cell", "equipment", "unit", *run_ids]` (`section` es la etiqueta de la sección; `NaN` donde una ejecución no tiene esa línea), en el orden de las secciones; solo equipos, sin consumos.
- Produces (api): `run_cells(run: RunData) -> list[Cell]` (lee `scenario.resolved.yaml` como `run_overview` y `run.entities`) y `compare_cells(project_root: Path, run_ids: list[str]) -> pd.DataFrame` (omite las ejecuciones sin resultados).

- [ ] **Step 1: Escribir los tests que fallan:**

```python
def test_run_cells_and_compare_cells() -> None:
    scenario = {
        "buses": [{"id": "e", "carrier": "electricity"}, {"id": "h", "carrier": "heat_lt"}],
        "components": [{"id": "bdc", "type": "heat_pump", "entity": "uni", "technology": "hp",
                        "input": "e", "output": "h"}]}
    caps = pd.DataFrame([{"component_id": "bdc", "flow_id": "bdc->h", "unit": "MW",
                          "existing": 0.0, "new": 77.6, "total": 77.6, "installed": True}])
    entity = {"id": "uni", "name": "Unifamiliar", "sector": "domestico",
              "building_type": "unifamiliar", "units": 3880, "roof_area_m2": None, "annual_MWh": {}}
    cells = rc.run_cells(scenario=scenario, capacities=caps,
                         technologies={"bdc": {"name": "Bomba de calor"}}, entities=[entity])
    uni = cells[0]
    assert uni.equipment[0].total == pytest.approx(77.6)
    assert uni.per_building(uni.equipment[0].total) == pytest.approx(0.02)
    table = rc.compare_cells({"a": cells, "b": cells[1:]})
    assert list(table.columns) == ["section", "cell", "equipment", "unit", "a", "b"]
    row = table[table["cell"] == "Unifamiliar"].iloc[0]
    assert row["section"] == "Doméstico" and row["a"] == pytest.approx(77.6) and pd.isna(row["b"])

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
```

- [ ] **Step 2: Ejecutar y ver que fallan:** `uv run --no-sync pytest tests/unit/test_cells.py tests/integration/test_levels.py -k "run_cells or old_project" -q`
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Ejecutar y ver que pasan**, `ruff check`, `mypy src`.
- [ ] **Step 5: Commit:** `"Resultados por celda y comparación de capacidades por celda"`.

### Task 9: «Soluciones por edificio» en Resultados y tabla por celda en Comparar

Modelo sugerido: sonnet

**Files:**
- Modify: `app/run_view.py:92` (apartado tras las cajas de resumen), `app/views/comparar.py:255-268` (pestaña nueva)
- Test: `tests/integration/test_ui_workflow.py:247-267` (`test_results_and_comparison_pages`)

**Interfaces:**
- Consumes: `api.run_cells`, `api.cell_sections`, `api.compare_cells`, `cells_view.render_sections` (sin `add`), `cells_view.power_text`.
- Produces (UI): en `render_run`, justo después de `st.html(overview_html(...))`, `st.subheader("Soluciones por edificio")` y las celdas (existente y nuevo en cada línea; lo común solo con el total). Las cajas y totales actuales no cambian. En Comparar, pestañas `["Coste y emisiones", "Capacidades", "Por celda", "Un KPI"]`; «Por celda» muestra `api.compare_cells` con las columnas de ejecución renombradas con `labels` y una fila de cabecera por sección (o `st.dataframe` con la columna «Sector»).

- [ ] **Step 1: Ampliar el test que falla** (al final de `test_results_and_comparison_pages`, con `designed_project(tmp_path, periods=48, spec=SECTOR_SPEC)`):

```python
    at = _app(root, "resultados")
    assert "Soluciones por edificio" in [s.value for s in at.subheader]
    at = _app(root, "comparar")
    assert not at.exception, at.exception
    assert "Por celda" in [t.label for t in at.tabs]
```

- [ ] **Step 2: Ejecutar y ver que falla:** `uv run --no-sync pytest tests/integration/test_ui_workflow.py -k "results_and_comparison" -q`
- [ ] **Step 3: Implementar** (skill `developing-with-streamlit`).
- [ ] **Step 4: Ejecutar y ver que pasa**, `ruff check`, `mypy src`.
- [ ] **Step 5: Commit:** `"Resultados y Comparar: soluciones por edificio"`.

---

## Fase 4. Ejemplos y documentación

### Task 10: Gorbeialdea por tipo de edificio y proyectos de referencia con sector

Modelo sugerido: opus

**Files:**
- Modify: `examples/gorbeialdea/supuestos.yaml`, `examples/gorbeialdea/build_project.py`, `examples/gorbeialdea/README.md`
- Modify: `src/milp_energy/workspace.py:219-236` (`REFERENCE_SECTORS`), `src/milp_energy/api.py:1545-1552` (`create_from_reference`)
- Regenerate: `projects/gorbeialdea/` (sin `results/`)
- Test: `tests/integration/test_example_gorbeialdea.py`, `tests/integration/test_ui_workflow.py`

**Interfaces:**
- Produces (`supuestos.yaml`): bloque `tipos_edificio` (Encargo) con, por tipo, `sector`, `nombre`, `edificios`, `cubierta_m2`, `curvas`, con los valores de la tabla de la especificación (unifamiliar 3880 / 338968.02, multifamiliar 264 / 24167.18, oficina 147 / 14174.52, docencia 34 / 939.85, restaurante 34 / 4620.74, residencia 21 / 4308.00, comercio 13 / 29647.66, hotel 8 / 2194.49, salud 3 / 398.44, industrial 1050 / 380595.96); `curvas`: cada tipo la suya, comercio → `oficina`, residencia y salud → `hotel`, industrial → `industria`. Comentarios: NC (3159) y Desconocido (2) quedan fuera; Docencia sale a 28 m² por edificio (dato a revisar). `perfiles_calor` pasa a `reparto_calor` (solo cuotas: doméstico 0,75/0,25, servicios 0,80/0,20, industria 1,0; la leña es solo calefacción) y los perfiles se forman como `<curvas>_electricidad|_calefaccion|_acs` (industria: `industria`). `transporte` gana `celda: ligero|pesado`; celdas «Ligero» y «Pesado». `maximos.fv_cubierta` desaparece (lo sustituye P-ROOF por celda).
- Produces (`build_project.py`): `type_shares(a: dict[str, Any], sector: str) -> dict[str, float]` (reparto por m² de cubierta dentro del sector); `current_consumptions(a)` y `future_consumptions(a, sid)` con una entidad por tipo (sector, tipo, `units` = edificios, `roof_area_m2`, `annual` por edificio redondeado a 6 decimales) y por celda de transporte (`sector: transporte`, `units: 1`); en el escenario actual, los consumos de calor y de transporte llevan `circuit` = nombre del combustible. `Design._add(preset, block_id, data, entity: str | None = None)`; `design_current(design) -> dict[tuple[str, str], float]` con clave (entidad, combustible) y la potencia existente = punta del circuito × `margen_calderas_existentes`, redondeada hacia arriba a kW. `split_limit(total_mw: float, peaks: Mapping[str, float]) -> dict[str, float]` reparte un límite de sector entre sus celdas en proporción a la punta de calor de cada celda (la suma no cambia). La electricidad está en `bus_electricidad`. Ids: `bdc_<entidad>`, `caldera_biomasa_<entidad>`, `caldera_<entidad>_<combustible>`, `fv_cubierta_<entidad>` (vía `cells.add_to_cell`, con P-ROOF), `resistencia_industrial`.
- Relatos: R1 celdas con BdC, caldera de biomasa y FV de cubierta; comunes minieólica, biomasa, biogás y batería; biogás (caldera y cogeneración) alimenta una red de calor común de las celdas domésticas creada con `cells.connect_heat_network(..., "Red de calor biogás")`, que conservan sus equipos. R2: red de calor común de las celdas domésticas y de servicios («Red de calor», sin equipos de calor propios), equipos comunes de la red como ahora; la celda industrial con caldera de biomasa y BdC industrial; FV de cubierta por celda; FV en suelo, minieólica y batería comunitaria comunes. R3: BdC por celda (industrial: `hp_industrial`), resistencia en la celda industrial, red de calor de biogás doméstica, FV en suelo, eólica y batería grande comunes. R4: FV de cubierta y BdC por celda, calderas existentes por celda y combustible (salida al bus de calor de la celda), batería de respaldo común (`min_energy` 84 MWh). Límites `bomba_calor` (60 MW por sector) y `caldera` (100 MW por sector) repartidos con `split_limit`.
- Produces: `ws.REFERENCE_SECTORS: dict[str, tuple[str, str]] = {"community": ("domestico", "multifamiliar"), "building": ("servicios", "oficina"), "district": ("servicios", "otro")}`; `api.create_from_reference` asigna ese sector y tipo a las entidades importadas de una plantilla y vuelve a aplicar los consumos.

- [ ] **Step 1: Escribir los tests que fallan.** En `test_build_gorbeialdea`, sustituir las aserciones de R4 (`caldera_industria_gas_natural` → `caldera_industrial_gas_natural`) y añadir:

```python
    table = api.consumption_table(api.load_consumptions(api.scenario_file(root, "actual")))
    heat = table[table["carrier"] == "heat_lt"].groupby(["sector", "circuit"])["annual_total_MWh"].sum()
    assert heat["domestico", "Gas natural"] == pytest.approx(4573, rel=1e-5)
    assert heat["servicios", "Gasóleo C"] == pytest.approx(5817, rel=1e-5)
    assert heat["industria", "Gas natural"] == pytest.approx(54283, rel=1e-5)
    units = table.drop_duplicates("entity_id").set_index("entity_id")["units"]
    assert units["unifamiliar"] == 3880 and units["industrial"] == 1050
    for sid in ("r1", "r4"):
        comps = api.load_scenario_raw(api.scenario_file(root, sid))["components"]
        roof = [c for c in comps if c.get("technology") == "pv_rooftop"]
        assert all(c.get("entity") for c in roof)
        total = sum(float(c["capacity"]["max"].split()[0]) for c in roof)
        assert total == pytest.approx(80.0, rel=1e-3)
    r1 = {c["id"]: c for c in api.load_scenario_raw(api.scenario_file(root, "r1"))["components"]}
    domestic = ("bdc_unifamiliar", "bdc_multifamiliar")
    assert sum(float(r1[i]["capacity"]["max"].split()[0]) for i in domestic) == pytest.approx(60.0)
    for cid, comp in r1.items():
        if comp["type"] in ("storage", "grid_import", "grid_export", "commodity", "chp"):
            assert "entity" not in comp, cid
    assert _script().analytic_current_co2(_script().load_assumptions()) == pytest.approx(87255, abs=1)
```

  Y un test nuevo marcado `solver` y `slow`, `test_gorbeialdea_current_emissions`: construye el proyecto, ejecuta `api.run_scenario` sobre `actual` y comprueba `summary.kpis["K-CO2"]["annualised_t_per_a"] == pytest.approx(87255, rel=1e-3)` y estado `succeeded`. En `test_ui_workflow.py::test_reference_project_is_copied`, añadir `assert api.load_consumptions(api.scenario_file(root, "actual")).entities[0].sector == "domestico"`.
- [ ] **Step 2: Ejecutar y ver que fallan:** `uv run --no-sync pytest tests/integration/test_example_gorbeialdea.py tests/integration/test_ui_workflow.py -k "gorbeialdea or reference" -q`
- [ ] **Step 3: Implementar** y regenerar el proyecto: borra `projects/gorbeialdea` y ejecuta `uv run --no-sync python examples/gorbeialdea/build_project.py --base projects`. Actualiza el `README.md` del ejemplo (celdas, reparto por m², curvas, red de calor de biogás, límites repartidos, dato de Docencia).
- [ ] **Step 4: Ejecutar y ver que pasan.** Verificación manual de aceptación (larga, no es un test): `uv run --no-sync python examples/gorbeialdea/build_project.py --base <scratchpad> --run` y comprobar en el log que `actual` y R1–R4 terminan `succeeded`, con holgura 0 y en pocos minutos cada uno, y que `actual` da 87 255 t/a. Si algún relato no cumple, no lo des por terminado: informa del tiempo y del gap.
- [ ] **Step 5: Commit:** `"Ejemplo Gorbeialdea por tipo de edificio y proyectos de referencia con sector"` (sin `projects/*/results/`).

### Task 11: Documentación, ADR 0011, versión 0.3 y suite completa

Modelo sugerido: sonnet

**Files:**
- Create: `docs/adr/0011-niveles-edificio-region.md`
- Modify: `docs/DATA_SCHEMA.md` §2 (campo `entity` de los componentes; `scale` aceptado e ignorado), §2.0 (`project.yaml` sin `scale`), §2.0.1 (sector, tipo, cubierta, número de edificios, circuito, bus eléctrico común), §2.1 (bloques etiquetados), §6 (`entities.json`); `docs/ARCHITECTURE.md` §1 y §5 (`scenarios/cells.py`, `results/cells.py`, `app/cells_view.py`); `ROADMAP.md`; `CLAUDE.md` («Estado actual» v0.3 y estructura)
- Modify: `pyproject.toml:3` (`version = "0.3.0"`), `uv.lock`
- Test: `tests/integration/test_ui_workflow.py:113-119`

**Interfaces:**
- Produces: ADR 0011 con el contexto, el enfoque A elegido frente a B y C, las consecuencias (autoconsumo solo del conjunto, media por edificio no es un tamaño comercial) y las decisiones de este plan (bus `bus_electricidad`, `circuit`, `entities.json`, `REFERENCE_SECTORS`).

- [ ] **Step 1: Escribir el test que falla:** en `test_home_has_only_the_start_button`, `assert api.app_version() == "0.3"`.
- [ ] **Step 2: Ejecutar y ver que falla:** `uv run --no-sync pytest tests/integration/test_ui_workflow.py -k home -q`
- [ ] **Step 3: Implementar:** subir la versión, `uv lock` y `uv sync --extra ui` (una vez: la versión se lee de los metadatos instalados), y escribir la documentación. Usa el agente `docs-sync` para comprobar que los documentos reflejan el código.
- [ ] **Step 4: Ejecutar todo:** `uv run --no-sync ruff check . ; uv run --no-sync ruff format --check . ; uv run --no-sync mypy src ; uv run --no-sync pytest` (unos 10 minutos). Si algo no pasa, dilo explícitamente.
- [ ] **Step 5: Commit:** `"v0.3: documentación de niveles edificio y región (ADR 0011)"`. No hagas push.
