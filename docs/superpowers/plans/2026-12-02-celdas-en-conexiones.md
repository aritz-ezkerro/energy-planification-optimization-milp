# Celdas dentro del diagrama de Conexiones — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sustituir la pestaña «Celdas» de Diseño por un zoom jerárquico dentro de «Conexiones»: nivel superior con un cuadrado por celda (columnas = sectores, más «Región / común») y, al entrar, el lienzo de esa celda con puertos de borde hacia el exterior.

**Architecture:** Dos funciones puras nuevas en `scenarios/cells.py` (propietario de cada bloque y enlaces entre celdas), dos vistas en `viz/diagram.py` (nivel superior y nivel celda con `scope`), dos tipos de bloque y dos acciones en `flow_editor`, y la navegación (`session_state`) en `app/views/diseno.py`. No se toca `compiler/`, `solve/` ni la formulación.

**Tech Stack:** Python 3.12, Streamlit `st.components.v2` (JS/CSS propios), pytest, ruff, mypy estricto en `src/`.

**Spec:** `docs/superpowers/specs/2026-12-02-celdas-en-conexiones-design.md`

## Global Constraints

- La UI solo llama a `milp_energy.api`; `viz/` son funciones puras sin Streamlit; sin lógica de modelado en `app/`.
- Identificadores, docstrings y logs en inglés; textos de la UI y `docs/` en español.
- `mypy --strict` en `src/`; sin `print` en `src/`; `pathlib.Path`; ficheros UTF-8.
- `ruff check`, `mypy src` y `pytest` deben pasar al terminar (si algo no pasa, decirlo).
- No hay commits salvo que el usuario los pida (regla de CLAUDE.md): los pasos de verificación sustituyen al paso «commit».
- La celda sigue siendo la etiqueta `entity` de cada componente; sin `entity` = común (`cells.COMMON`). Sin cambios en el esquema YAML.
- Los presets permitidos por ámbito son los de `ENTITY_PRESETS` (edificio: sin red ni combustibles) y `CELL_PRESETS` (común), de `app/views/diseno.py`.

## Review Focus

- Entidad sin consumos ni equipos: el cuadrado existe, sin enlaces y sin error.
- Bus de calor agrupado (`group`) entre varias celdas: pertenece a «Común» y une los cuadrados que lo tocan.
- Equipo de una celda conectado al bus de otra celda: genera enlace entre ambas.
- Consumos rotos (`api.design_cells` lanza `MilpEnergyError`): se muestra el error y el diagrama plano, sin excepción.
- Estar dentro de una celda cuya entidad se borra o renombra: se vuelve al nivel superior.
- Etiqueta `entity` apuntando a una entidad inexistente: va a «Sin clasificar» y no rompe la vista.
- Transporte y entidades sin sector: se dibujan en su columna, sin «× N».
- Nonce repetido de `enter`/`back`: no navega dos veces.

---

## File Structure

- `src/milp_energy/scenarios/cells.py` (modificar): `block_owners`, `CellLink`, `cell_links`.
- `src/milp_energy/api.py` (modificar): fachada `cell_owners`, `cell_links`.
- `src/milp_energy/viz/diagram.py` (modificar): `cells_view`, `scope` en `diagram_view`.
- `app/components/flow_editor.{py,js,css}` (modificar): bloques `cell` y `port`, acciones `enter`/`back`, clave de `localStorage` por nivel.
- `app/views/diseno.py` (modificar): navegación, ámbito, red de calor arriba, sin pestaña Celdas.
- `tests/unit/test_cells.py`, `tests/unit/test_viz.py` (modificar): pruebas Python.
- `docs/adr/0012-celdas-en-conexiones.md` (crear), `docs/adr/0011-*.md`, `docs/ARCHITECTURE.md`, `CLAUDE.md` (actualizar).

Decisión de plan (simplifica el diseño): los **sectores se dibujan como las columnas** que ya admite la `view` (`columns`), en lugar de crear una primitiva de marco nueva. Cada columna lleva su sector; «Región / común» es la última.

---

### Task 1: Propietario de cada bloque y enlaces entre celdas

**Files:**
- Modify: `src/milp_energy/scenarios/cells.py`
- Test: `tests/unit/test_cells.py`

**Interfaces:**
- Consumes: `cells.cell_buses(diagram, spec, entity_id)`, `cells.COMMON`, `dg.Diagram.edges()`, `Block.data["entity"]`.
- Produces:
  - `block_owners(diagram: dg.Diagram, spec: ConsumptionSpec) -> dict[str, str]`: id de bloque → clave de celda (id de entidad o `COMMON`). Componente: su `entity` si existe en `spec`, si no `COMMON`. Demanda gestionada: la entidad que la genera. Bus: la única entidad cuyas demandas lo tocan; si lo tocan varias o es un grupo, `COMMON`.
  - `@dataclass(frozen=True) class CellLink: source: str; target: str; carrier: str` (claves de celda ordenadas lexicográficamente; sin duplicados).
  - `cell_links(diagram: dg.Diagram, owners: Mapping[str, str]) -> list[CellLink]`: un enlace por par de celdas y vector cuando una arista une bloques con distinto propietario.

- [ ] **Step 1: Write the failing tests** en `tests/unit/test_cells.py`: `test_block_owners_tagged_component`, `test_block_owners_shared_bus_is_common` (el bus eléctrico común y un bus de calor agrupado → `COMMON`), `test_block_owners_unknown_entity_tag_is_common`, `test_cell_links_equipment_to_common_bus` (equipo de la celda A conectado a `bus_electricidad` → un enlace `("A", COMMON, "electricity")`), `test_cell_links_dedup` (dos equipos de A al mismo bus → un solo enlace), `test_cell_links_empty_entity_has_none`. Usar un diagrama construido como en los tests existentes de `test_cells.py`.
- [ ] **Step 2:** `uv run pytest tests/unit/test_cells.py -k "owners or links" -v` → FAIL (funciones no definidas).
- [ ] **Step 3: Implement** las tres piezas en `cells.py` con las firmas de Interfaces; el propietario de un bus sale de `cell_buses` de cada entidad.
- [ ] **Step 4:** el mismo comando → PASS. `uv run mypy src` y `uv run ruff check .` limpios.

### Task 2: Fachada en `api`

**Files:**
- Modify: `src/milp_energy/api.py` (junto a `design_cells`, ~línea 1421)
- Test: `tests/unit/test_cells.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `api.cell_owners(scenario_path: Path, diagram: dg.Diagram) -> dict[str, str]` y `api.cell_links(diagram: dg.Diagram, owners: Mapping[str, str]) -> list[CellLink]` (reexport de `CellLink`). `cell_owners` lanza `MilpEnergyError` con el mismo mensaje que `design_cells` si los consumos están rotos.

- [ ] **Step 1: Failing test** `test_api_cell_owners_broken_consumptions_raises` (consumos ilegibles → `MilpEnergyError`) y `test_api_cell_owners_matches_block_owners`.
- [ ] **Step 2:** ejecutar → FAIL.
- [ ] **Step 3: Implement** reutilizando `ws.load_consumptions` como `cell_port_options`.
- [ ] **Step 4:** PASS; mypy y ruff limpios.

### Task 3: Vista del nivel superior y del nivel celda

**Files:**
- Modify: `src/milp_energy/viz/diagram.py`
- Test: `tests/unit/test_viz.py`

**Interfaces:**
- Consumes: `api.Cell` (campos `key`, `name`, `section`, `units`, `equipment`, `demand`), `CellLink`, `owners`, `DiagramReport.blocks`.
- Produces:
  - `cells_view(cells: Sequence[Cell], links: Sequence[CellLink], owners: Mapping[str, str], report: DiagramReport | None = None, *, dark: bool = False) -> dict[str, Any]`: `view` con una columna por sección (`id` = clave de sección, `label` = etiqueta), un bloque por celda (`id` = `cell:<key>`, `kind` = `"cell"`, `label` = nombre, `subtitle` = «N edificios · M equipos» o solo equipos si `units is None`, `ok` y `problems` agrupando por celda los problemas de `report.blocks` mediante `owners`), aristas entre `cell:<a>` y `cell:<b>` con `carrier` y `color`, `library` vacío, `carriers` y `dark` como en `diagram_view`.
  - `diagram_view(..., scope: str | None = None, owners: Mapping[str, str] | None = None, allowed_presets: frozenset[str] | None = None)`: con `scope` distinto de `None`, solo bloques con `owners[id] == scope` y aristas con ambos extremos dentro; por cada arista que cruza el borde, un bloque `kind="port"`, `id` = `port:<celda_exterior>:<bus_exterior>`, `label` = nombre del bus exterior, `column` = columna de bus, y una arista hacia el bloque interior; `library` filtrado por `allowed_presets` si se da. Sin `scope` el comportamiento actual no cambia.

- [ ] **Step 1: Failing tests** en `tests/unit/test_viz.py`: `test_cells_view_one_block_per_cell_and_common_last`, `test_cells_view_status_groups_problems_by_cell`, `test_cells_view_transport_has_no_building_count`, `test_diagram_view_scope_filters_and_adds_ports`, `test_diagram_view_scope_none_unchanged` (la salida coincide con la de antes), `test_diagram_view_scope_library_filtered`.
- [ ] **Step 2:** `uv run pytest tests/unit/test_viz.py -k "cells_view or scope" -v` → FAIL.
- [ ] **Step 3: Implement** ambas con las firmas de Interfaces; `viz/` no importa Streamlit ni `api` (recibe los datos ya calculados).
- [ ] **Step 4:** PASS; `uv run pytest tests/unit` completo, mypy y ruff limpios.

### Task 4: `flow_editor` — bloques `cell` y `port`, acciones `enter` y `back`

**Files:**
- Modify: `app/components/flow_editor.js`, `app/components/flow_editor.css`, `app/components/flow_editor.py` (docstring + `component_data`)
- Test: `tests/unit/test_flow_editor_component.py` (crear si no existe; comprobar solo el lado Python: `component_data` conserva `kind: "cell"`/`"port"` y claves de iconos)

**Interfaces:**
- Consumes: las `view` de Task 3.
- Produces: acciones `{"op": "enter", "id": str}` (clic o doble clic en un bloque `cell` o `port`; el `id` es el del bloque) y `{"op": "back"}` (tecla Esc con el lienzo enfocado), ambas con `nonce` por el canal existente `emit`. Los bloques `cell` se dibujan como tarjeta ancha (nombre, subtítulo, punto verde/rojo de `ok`), se pueden mover y no se conectan ni borran. Los bloques `port` se dibujan como pastilla de borde con el color de su vector. La clave de `localStorage` es `<storage_key>/<nivel>`; el nivel lo trae la `view` en una clave nueva `level: str` (`"top"` o la clave de celda).

- [ ] **Step 1: Failing test** Python: `component_data` mantiene los bloques `cell`/`port` y la clave `level`.
- [ ] **Step 2:** ejecutar → FAIL.
- [ ] **Step 3: Implement** JS/CSS/py. Reutilizar `placeBlocks`, `dragBlock` y el pintado de aristas; añadir la rama `kind === "cell" | "port"` en el render y en `finishGesture` (clic sin arrastre → `enter`). Documentar `level`, `enter` y `back` en el docstring de `flow_editor.py`.
- [ ] **Step 4:** PASS. Verificación manual en navegador en Task 6.

### Task 5: Navegación y ámbito en Diseño; fuera la pestaña Celdas

**Files:**
- Modify: `app/views/diseno.py` (`diagram_tab` ~733; `handle_action` ~599; `add_dialog` ~528; `add_form` ~798; `heat_network_form` ~831; `cells_tab` ~860; tabs ~151 y ~896)
- Test: `tests/unit/test_app_smoke.py` si existe un patrón de prueba de vistas; si no, comprobación en Task 6.

**Interfaces:**
- Consumes: `api.design_cells`, `api.cell_owners`, `api.cell_links`, `viz.cells_view`, `viz.diagram_view(scope=…)`.
- Produces: `SCOPE_KEY = "design_scope"` en `session_state` (`None` = nivel superior, o clave de celda / `COMMON`). `handle_action` atiende `enter` (fija el ámbito; el `id` `cell:<k>` → `<k>`, `port:<k>:<bus>` → `<k>`) y `back` (vuelve al superior); ambos con el control de nonce existente.

- [ ] **Step 1:** Quitar la pestaña «Celdas» y `cells_tab`; `st.tabs` queda con Conexiones, Series y Catálogo. Mantener `render_sections` solo si aún lo usa Resultados (`app/run_view.py` lo usa: no borrar `cells_view.py`).
- [ ] **Step 2:** En `diagram_tab`: si `SCOPE_KEY` es `None`, montar `flow_editor(viz.cells_view(...))` con `storage_key=<proyecto>/<escenario>/top` y debajo `heat_network_form(diagram)`; si no, rastro «Región › sector › celda» con botón «Volver» y `flow_editor(viz.diagram_view(..., scope=…, owners=…, allowed_presets=ENTITY_PRESETS | CELL_PRESETS según ámbito))`, con el selector y `block_form` actuales.
- [ ] **Step 3:** `add_dialog` recibe el ámbito y llama a `api.add_cell_block(path, diagram, entity, preset, ports)` para que el bloque nuevo nazca con su `entity` (leer el diálogo actual antes de editarlo). El `add_form` por celda se muestra dentro del nivel celda.
- [ ] **Step 4:** Caídas: si `api.design_cells`/`cell_owners` lanzan `MilpEnergyError`, `st.error` y diagrama plano (`flow_editor(viz.diagram_view(...))` sin ámbito); si `SCOPE_KEY` ya no es una celda existente, `session_state.pop(SCOPE_KEY)` y nivel superior.
- [ ] **Step 5:** `uv run ruff check . ; uv run ruff format --check . ; uv run mypy src ; uv run pytest -m "not slow"` → verdes.

### Task 6: Verificación en navegador y revisión

**Files:** ninguno nuevo; correcciones menores en `app/`.

- [ ] **Step 1:** Arrancar la app (skill `run-app`) y abrir `projects/gorbeialdea`. Comprobar: nivel superior con columnas por sector y «Región / común»; clic en un cuadrado entra; puertos de borde llevan a la celda exterior; Esc y «Volver» suben; añadir un equipo dentro de una celda lo etiqueta con su `entity`; red de calor desde el nivel superior; al borrar la entidad dentro de la celda se vuelve arriba.
- [ ] **Step 2:** Lanzar `ui-critic` sobre Diseño y después `ui-implementer` con sus hallazgos bloqueantes e importantes.
- [ ] **Step 3:** Lanzar `docs-sync` (ver Task 7) y comprobar que `ruff`, `mypy src` y `pytest` pasan.

### Task 7: Documentación

**Files:**
- Create: `docs/adr/0012-celdas-en-conexiones.md` (decisión: zoom jerárquico dentro de Conexiones, enfoque A, columnas de sector, puertos de borde)
- Modify: `docs/adr/0011-*.md` (nota: la vista de celdas de Diseño pasa a ADR 0012), `docs/ARCHITECTURE.md` (contrato `view`: `level`, bloques `cell`/`port`, acciones `enter`/`back`), `CLAUDE.md` y `ROADMAP.md` (quitar «bloques añadidos desde el lienzo sin celda» de pendientes si queda resuelto).

- [ ] **Step 1:** Escribir el ADR y actualizar los documentos (agente `docs-sync`).
- [ ] **Step 2:** Revisar que no quedan referencias a la pestaña «Celdas» en `app/`, `docs/` ni `CLAUDE.md`: `Grep "pestaña Celdas|tab_cells"`.
