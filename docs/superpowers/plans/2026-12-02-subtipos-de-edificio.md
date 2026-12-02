# Subtipos de edificio dentro de un tipo — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que un tipo de edificio (entidad de Consumos) pueda tener subtipos con su número de edificios y su sistema de calefacción existente, y que cada subtipo tenga su propio bus de calor, su porción de la demanda y su caldera existente, para que el optimizador decida por subtipo.

**Architecture:** Un campo opcional `Entity.subtypes` y una función pura `flatten(spec)` que reparte los consumos de calor en uno por subtipo (con circuito = subtipo). Todo lo que hoy lee los consumos (series, diagrama, celdas) lee la vista aplanada, así que el compilador y el optimizador no cambian. Una sincronía crea las calderas existentes automáticas, gestionadas desde Consumos. La UI añade un editor de subtipos y la agrupación visual dentro de la celda.

**Tech Stack:** Python 3.12, pydantic v2, Streamlit, pytest, ruff, mypy estricto en `src/`.

**Spec:** `docs/superpowers/specs/2026-12-02-subtipos-de-edificio-design.md`

## Global Constraints

- No se toca `compiler/`, `solve/` ni `docs/MATH_FORMULATION.md`. Solo `compiler/` importa solph.
- La UI solo llama a `milp_energy.api`; `viz/` puro; sin lógica de modelado en `app/`.
- Un tipo sin subtipos produce exactamente los mismos ids de demanda, buses y series que hoy (test de regresión obligatorio).
- La suma de edificios de los subtipos debe ser exactamente `Entity.units`. Electricidad y frío no se reparten; solo los consumos de vector `heat_lt`.
- Un consumo de calor con `circuit` propio en un tipo con subtipos es un error de validación accionable.
- Id de demanda de subtipo: `<id del consumo>_<id del subtipo>`; `Subtype.id` se deriva del nombre con `unique_slug` y se conserva al renombrar (`assign_ids`/`Renames`).
- Equipo existente automático: bloque gestionado desde Consumos (bloqueado en Diseño), tipo `boiler`, con `entity` y `subtype`; potencia existente por defecto = punta de calor horaria del subtipo; `existing_power` la fija.
- Combustible: ver «Ruling» del plan abajo (campo `fuel_bus` opcional); sin combustible el bloque queda como borrador con el problema visible.
- Ruling del plan (refina la decisión 4 de la spec): el catálogo no declara el vector del combustible de cada caldera, así que `Subtype.fuel_bus: Identifier | None` elige el bus de combustible (los buses alimentados por un bloque `commodity`); la UI lo propone y, si solo hay uno, lo preselecciona. Sin `fuel_bus` el equipo queda en borrador.
- `ruff check`, `ruff format --check`, `mypy src`, `pytest -m "not slow"` en verde; textos de UI en español, código y docstrings en inglés; errores acumulados y accionables (entidad, campo, valor esperado).
- Commits locales en `v0.3` (sin push); el hook de pre-commit necesita el venv en el PATH.

## Review Focus

- Tipo sin subtipos: ids, series y diagrama idénticos a los de antes (regresión).
- Suma de edificios de subtipos ≠ N, subtipo con 0 edificios, nombres de subtipo repetidos o vacíos.
- Consumo de calor con `circuit` en un tipo con subtipos; entidad de transporte con subtipos (no permitido).
- Renombrar un subtipo conserva su bus, su demanda, sus series y sus casos de variabilidad; borrarlo elimina su bus, demanda y caldera automática y deja los equipos manuales en borrador.
- `fuel_bus` ausente o apuntando a un bus que ya no existe: borrador con mensaje, nunca excepción.
- Perfil con punta nula o energía anual 0: potencia existente 0, sin división por cero.
- Proyectos antiguos con circuitos escritos a mano (como Gorbeialdea) se abren y se ejecutan igual.
- Ejecución de extremo a extremo de un caso pequeño con dos subtipos: balances y comprobaciones V-* en verde y suma de las demandas de los subtipos = demanda del tipo.

---

## File Structure

- `src/milp_energy/scenarios/consumptions.py` (modificar): `Subtype`, `Entity.subtypes`, validaciones, `flatten`, `assign_ids` con subtipos.
- `src/milp_energy/domain/components.py` (modificar): etiqueta `subtype` junto a `entity` (línea ~130).
- `src/milp_energy/scenarios/subtypes.py` (crear): punta de calor, calderas existentes automáticas, gestión y limpieza.
- `src/milp_energy/scenarios/diagram.py` / `workspace.py` (modificar): lista de bloques gestionados de equipo y su persistencia; `save_consumptions` aplica flatten y sincroniza subtipos.
- `src/milp_energy/scenarios/cells.py`, `results/cells.py`, `api.py` (modificar): lectores sobre la vista aplanada y detalle por subtipo.
- `app/views/consumos.py` (modificar): editor de subtipos. `app/views/diseno.py`, `src/milp_energy/viz/diagram.py` (modificar): agrupación por subtipo y alta de equipos en un subtipo.
- `tests/unit/test_subtypes.py` (crear), `tests/unit/test_cells.py`, `tests/unit/test_viz.py`, `tests/integration/` (modificar/crear).
- `docs/adr/0013-subtipos-de-edificio.md` (crear), `docs/DATA_SCHEMA.md`, `docs/ARCHITECTURE.md`, `CLAUDE.md`, `ROADMAP.md`.

---

### Task 1: Modelo de subtipos, validación y reparto (`flatten`)

**Files:**
- Modify: `src/milp_energy/scenarios/consumptions.py`, `src/milp_energy/domain/components.py`
- Test: `tests/unit/test_subtypes.py`

**Interfaces:**
- Produces:
  - `class Subtype(_Model)`: `id: Identifier`, `name: str` (min 1), `units: int` (≥ 1), `heating: str | None` (tecnología de caldera del catálogo), `fuel_bus: Identifier | None`, `existing_power: Power | None` (en el YAML con unidad, como los demás).
  - `Entity.subtypes: list[Subtype] = []`, con validador: nombres únicos; suma de `units` igual a `Entity.units` cuando hay subtipos; no permitido con `sector == transporte`.
  - `flatten(spec: ConsumptionSpec) -> ConsumptionSpec`: sin subtipos; para cada entidad con subtipos, cada consumo de vector `heat_lt` se sustituye por uno por subtipo (`id = f"{c.id}_{s.id}"`, `name = f"{c.name} · {s.name}"`, `circuit = s.name`, `annual = c.annual * s.units / entity.units`, mismo `profile`); los demás consumos y las entidades sin subtipos quedan idénticos.
  - `subtype_problems(spec: ConsumptionSpec) -> list[str]`: mensajes accionables (suma ≠ N, consumo de calor con `circuit`, nombres repetidos, transporte); `spec_problems` los incluye.
  - `Component.subtype: Identifier | None = None` (domain), ignorado por el compilador como `entity`.
  - `assign_ids` asigna `Subtype.id` con `unique_slug` dentro de la entidad y conserva el id al renombrar; `Renames.subtypes: dict[tuple[str, str], tuple[str, str]]` (id viejo → nuevo, por entidad).

- [ ] **Step 1: Write the failing tests** en `tests/unit/test_subtypes.py`: `test_flatten_without_subtypes_is_identity` (spec con una entidad sin subtipos → misma lista de `(entidad, consumo, id)` y mismos `annual`), `test_flatten_splits_heat_by_units` (N=100, subtipos 60/40 → dos consumos de calor con `annual` = 0,6 y 0,4 del original, `circuit` = nombre del subtipo, electricidad intacta), `test_flatten_preserves_total_heat_demand` (Σ annual × N de los subtipos = annual × N del tipo), `test_subtype_units_must_sum_to_entity_units`, `test_heat_consumption_with_circuit_rejected_with_subtypes`, `test_transport_with_subtypes_rejected`, `test_subtype_ids_follow_names_and_survive_rename`, `test_component_accepts_subtype_tag`.
- [ ] **Step 2:** `uv run pytest tests/unit/test_subtypes.py -v` → FAIL.
- [ ] **Step 3: Implement** los tipos y funciones de Interfaces en `consumptions.py` y el campo en `domain/components.py`; `dump_spec`/`parse_spec` los leen y escriben sin `None`.
- [ ] **Step 4:** PASS; `uv run pytest tests/unit` completo, `mypy src` y `ruff` limpios.

### Task 2: Todo lo que lee los consumos lee la vista aplanada

**Files:**
- Modify: `src/milp_energy/workspace.py`, `src/milp_energy/scenarios/cells.py`, `src/milp_energy/api.py`, y los lectores de `ConsumptionSpec` que se encuentren con `Grep "load_consumptions|spec\\.items|\\.consumptions"` en `src/` y `app/`
- Test: `tests/unit/test_subtypes.py`, `tests/unit/test_cells.py`

**Interfaces:**
- Consumes: `flatten`, `subtype_problems` (Task 1).
- Produces: `workspace.load_effective_consumptions(scenario_path: Path) -> cs.ConsumptionSpec` (= `flatten(load_consumptions(...))`); `save_consumptions` escribe el spec CRUDO (con subtipos) y genera series, demandas y `sync_diagram` desde el aplanado; `write_demand_series`, `entity_snapshot`/`entity_states`, `cells.block_owners`, `cells.cell_buses`, `cells.EntityInfo` y `api.design_cells` usan la vista aplanada para demandas y buses, y `EntityInfo` cuenta subtipos. El editor de Consumos sigue leyendo el spec crudo.

- [ ] **Step 1: Failing tests:** `test_sync_diagram_creates_one_heat_bus_and_demand_per_subtype` (ids `bus_<entidad>_heat_lt_<circuit_key(subtipo)>`, `dem_<entidad>_<consumo>_<subtipo>`), `test_save_consumptions_with_subtypes_writes_demand_series_per_subtype`, `test_demand_total_equals_type_total`, `test_spec_without_subtypes_produces_same_ids_as_before` (regresión: comparar con el resultado de un spec idéntico guardado antes de este cambio), `test_block_owners_assigns_subtype_buses_to_the_entity`.
- [ ] **Step 2:** ejecutar → FAIL.
- [ ] **Step 3: Implement** el cambio de lectores; `rename_ids` y variabilidad siguen el `Renames` de subtipos como con los consumos.
- [ ] **Step 4:** PASS; suite unitaria completa verde.

### Task 3: Caldera existente automática por subtipo

**Files:**
- Create: `src/milp_energy/scenarios/subtypes.py`
- Modify: `src/milp_energy/workspace.py` (`save_consumptions`), `src/milp_energy/scenarios/diagram.py` (lista de bloques gestionados de equipo y su persistencia en el fichero de disposición), `src/milp_energy/viz/diagram.py` (`locked` también para equipo gestionado)
- Test: `tests/unit/test_subtypes.py`

**Interfaces:**
- Produces:
  - `peak_heat_mw(spec: cs.ConsumptionSpec, profiles: pd.DataFrame, entity_id: str, subtype_id: str, *, dt_h: float = 1.0) -> float`: punta horaria (MW) de los consumos de calor de ese subtipo (perfil normalizado × energía anual × edificios del subtipo ÷ `dt_h`); 0 si no hay consumo o la energía es 0.
  - `sync_existing_equipment(diagram: dg.Diagram, raw_spec: cs.ConsumptionSpec, profiles: pd.DataFrame) -> dg.Diagram`: por cada subtipo con `heating`, crea o actualiza el bloque `type: boiler`, `technology = heating`, `entity`, `subtype`, `capacity.existing = existing_power o peak_heat_mw`, `output` = bus de calor del subtipo, `input = fuel_bus` si existe en el diagrama; sin `fuel_bus` válido queda sin `input` (borrador). Registra el id en los bloques gestionados; elimina los gestionados de subtipos borrados o sin `heating`. Los equipos manuales de un subtipo borrado no se tocan (quedan en borrador por perder su bus).
  - Id del bloque: `caldera_<id de entidad>_<id de subtipo>` (acortado/hasheado como `own_bus_id` si pasa de 64).

- [ ] **Step 1: Failing tests:** `test_peak_heat_mw_matches_profile_peak`, `test_peak_heat_zero_when_no_energy`, `test_sync_creates_boiler_connected_to_subtype_bus_and_fuel`, `test_sync_without_fuel_bus_leaves_draft`, `test_sync_override_existing_power_wins`, `test_sync_recomputes_auto_power_when_units_change`, `test_delete_subtype_removes_managed_boiler_and_keeps_manual_blocks`, `test_managed_boiler_is_locked_in_view`.
- [ ] **Step 2:** ejecutar → FAIL.
- [ ] **Step 3: Implement** el módulo y su llamada desde `save_consumptions` tras `sync_diagram`; una sola fuente de verdad para los gestionados (lista en el diagrama, persistida).
- [ ] **Step 4:** PASS; `ruff`, `mypy` y suite unitaria verdes.

### Task 4: Editor de subtipos en Consumos

**Files:**
- Modify: `app/views/consumos.py` (`entity_editor`, `apply`), `src/milp_energy/api.py` (opciones de caldera y de combustible para la UI)
- Test: `tests/integration/test_ui_workflow.py` (AppTest)

**Interfaces:**
- Consumes: Task 1-3.
- Produces: `api.subtype_options(scenario_path: Path) -> SubtypeOptions` con `boilers: dict[str, str]` (tecnología → nombre, categoría `boiler` del catálogo del proyecto) y `fuel_buses: dict[str, str]` (bus alimentado por un bloque `commodity` → etiqueta). Dentro de cada entidad no de transporte, un bloque «Subtipos» (opcional) con `st.data_editor` (columnas: Nombre, Sistema existente, Combustible, Edificios, Potencia existente (opcional)), aviso en vivo «Los subtipos suman X de N edificios» y bloqueo del guardado si no coincide.

- [ ] **Step 1: Failing AppTest:** `test_consumos_subtype_table_saves_into_spec`, `test_consumos_subtype_sum_mismatch_blocks_save_with_message`, `test_consumos_without_subtypes_unchanged`.
- [ ] **Step 2:** ejecutar → FAIL.
- [ ] **Step 3: Implement** el editor siguiendo los patrones de `entity_editor` (claves con digest, `rows → dict`, mensajes en español).
- [ ] **Step 4:** PASS; `ruff`, `mypy` y `pytest -m "not slow"` verdes.

### Task 5: Diseño, celdas y resultados por subtipo

**Files:**
- Modify: `src/milp_energy/scenarios/cells.py` (`add_to_cell` con `subtype`, líneas por subtipo en `Cell`), `src/milp_energy/viz/diagram.py` (rotulado y agrupación visual por subtipo en el nivel celda), `app/views/diseno.py` (alta de equipo eligiendo subtipo), `src/milp_energy/results/cells.py`, `app/cells_view.py`
- Test: `tests/unit/test_cells.py`, `tests/unit/test_viz.py`, `tests/integration/test_ui_workflow.py`

**Interfaces:**
- Produces: `cells.add_to_cell(diagram, spec, entity_id, preset, ports, *, subtype_id: str | None = None)` que etiqueta `entity` y `subtype`, conecta por defecto al bus de calor del subtipo y fija el máximo por defecto del equipo de calor a la punta de calor del subtipo; `Cell.equipment` conserva su forma y gana `CellLine.subtype: str | None`; `viz.diagram_view` en nivel celda añade a cada bloque `subtype` (id, nombre) y subtítulo con el nombre del subtipo; `api.cell_port_options` lista primero los buses del subtipo; resultados por celda con detalle por subtipo agrupando por la etiqueta (ejecuciones sin ella, solo por tipo).

- [ ] **Step 1: Failing tests:** `test_add_to_cell_with_subtype_tags_and_defaults_max_to_peak`, `test_cell_lines_split_by_subtype`, `test_diagram_view_cell_level_labels_subtype_blocks`, `test_results_cells_group_by_subtype_and_old_runs_fall_back_to_type`, AppTest `test_diseno_add_equipment_to_subtype`.
- [ ] **Step 2:** ejecutar → FAIL.
- [ ] **Step 3: Implement.** Agrupación visual dentro de la celda: etiqueta por subtipo en los bloques y en el subtítulo (no hace falta un nuevo tipo de bloque del lienzo).
- [ ] **Step 4:** PASS; suite completa verde.

### Task 6: Extremo a extremo, documentación y verificación en navegador

**Files:**
- Create: `tests/integration/test_subtypes_end_to_end.py`, `docs/adr/0013-subtipos-de-edificio.md`
- Modify: `docs/DATA_SCHEMA.md` (campo `subtypes`, etiqueta `subtype`), `docs/ARCHITECTURE.md`, `CLAUDE.md`, `ROADMAP.md`

- [ ] **Step 1: Test de extremo a extremo** (`@pytest.mark.solver`): proyecto pequeño de 48 h con un tipo (N = 10) y dos subtipos 6/4 con calderas existentes y una bomba de calor invertible; resuelve con `mip_gap=0`, ejecuta las comprobaciones V-* (`results.assert_energy_balance`), comprueba que Σ demanda de calor de los subtipos = demanda del tipo y que la caldera automática de cada subtipo tiene `existing` = su punta.
- [ ] **Step 2:** ejecutar y verificar que pasa; documentar en el ADR 0013 la decisión (enfoque A, `fuel_bus`, gestionados, resultados por etiqueta) y los pendientes (demanda propia por subtipo; Gorbeialdea sin convertir).
- [ ] **Step 3:** Verificación en navegador con la app (`/run-app`) sobre un proyecto con subtipos: crear subtipos en Consumos, ver los buses en Diseño > celda, ejecutar y mirar resultados por subtipo. Informar de lo verificado y de lo no verificado.
- [ ] **Step 4:** `docs-sync` revisa que CLAUDE.md, ROADMAP y docs reflejen el código; `ruff`, `mypy src` y `pytest` en verde.
