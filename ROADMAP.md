# ROADMAP — milp_energy

Cada fase termina con su *Definition of Done* (DoD) cumplida y los tests en verde. No se empieza una fase sin cerrar la anterior, salvo que se indique otra cosa.

## Fase 0 — Bootstrap  ✅ completada 2026-11-27

Resultado: Python 3.12.16, `oemof.solph` 0.6.7, Pyomo 6.11, `highspy` 1.16 y pandas 3.1. La prueba de humo (`tests/integration/test_smoke_solph_highs.py`) y el test de arquitectura pasan; ruff y mypy estricto están limpios.

- `git init`, `.gitignore`, `pyproject.toml` con `uv`, estructura `src/milp_energy/`, `tests/`, `app/`.
- Dependencias fijadas: comprobar la última versión estable de `oemof.solph` compatible con Python 3.12 y `highspy`, y fijarla en `uv.lock`.
- `ruff`, `mypy`, `pytest`, `pre-commit` configurados. Test de arquitectura de imports.
- Prueba de humo: un modelo solph mínimo (1 bus, 1 fuente, 1 demanda) resuelto con HiGHS desde pytest.

**DoD:** `uv sync; uv run pytest; uv run ruff check .; uv run mypy src` pasan en Windows.

## Fase 1 — Dominio, unidades e importación de datos  ✅ completada 2026-11-27

Resultado: 151 tests, cobertura del 98 % en `src/`. `milp-energy validate` e `import-ts` funcionan. Decisiones tomadas: el catálogo por defecto va dentro del paquete (`catalog: default`); `domain` puede importar `units`; la CHP usa `output_el` y `output_heat`; modo estricto o programático de unidades (`DATA_SCHEMA.md` §1).

- `domain/`: modelos pydantic de `Scenario`, `Bus`, todos los tipos de componente del MVP y `Catalog`.
- `units/`: parseo de cadenas con unidad y conversión a unidades internas.
- `io/`: carga y guardado de YAML; importación CSV/Excel → Parquet + `.meta.yaml` (DST, 8784, NaN, formato europeo).
- `catalog/`: carga, fusión con overrides y anualización (P-ANN).
- `validation/`: comprobaciones de topología, rangos, series y holgura (ver `VALIDATION_PLAN.md` §5, paso 1).
- Catálogo inicial `src/milp_energy/catalog/data/technologies.yaml` con todas las tecnologías del MVP (valores provisionales con `source`).

**DoD:** tests unitarios con cobertura ≥ 85 % en estos módulos; `milp-energy validate` funciona sobre un YAML de ejemplo.

## Fase 2 — Compilador y resolución  ✅

- `compiler/build.py`: un *builder* por tipo de componente, tope de CO₂ (`_add_co2_cap`) y holguras.
- `solve/`: HiGHS y Gurobi, opciones, `.lp`, log, estados de terminación, reintento con holgura.
- `RawResults` independiente de solph.
- `results/checks.py`: V-BAL, V-STO, V-CYC, V-CAP, V-OBJ y V-CO2.
- Casos de referencia RC-1 a RC-12.

**DoD:** todos los RC pasan; revisión del agente `milp-formulation-reviewer` sin hallazgos bloqueantes.

## Fase 3 — Resultados, KPIs, CLI y registro de ejecuciones  ✅

- `results/kpis.py` (K-*), persistencia completa de `results/<run_id>/` y `results.xlsx`.
- Pendientes de la revisión de la Fase 2, ya resueltos: V-SLACK y estado `succeeded_with_slack`, O-FOM-EX prorrateado, V-CONV y V-FIX, y los avisos de Pyomo en `raw.messages`.
- Arranque MIP redondeado desde la relajación LP (S-WARM) y estado `succeeded_suboptimal`.
- `jobs/`: proceso hijo, `runs.sqlite`, cancelación y timeout.
- `cli.py`: `init`, `import-ts`, `validate`, `run`, `list-runs` y `export`.
- Proyectos demo `projects/demo_building` y `projects/demo_district` con datos sintéticos (retirados el 2026-11-30; los sustituye el ejemplo «Gorbeialdea», `examples/gorbeialdea`).

**DoD:** el demo de distrito se resuelve en menos de 10 min con gap ≤ 1 % y genera todos los ficheros de `DATA_SCHEMA.md` §6. **Primera entrega usable (solo CLI).** Cumplido: 466 s y gap 0,006 % con S-WARM (`uv run pytest -m benchmark`).

## Fase 4 — UI Streamlit  ✅ completada 2026-11-27

- Las 7 páginas de `ARCHITECTURE.md` §5 y los gráficos de `viz/` (Sankey, despacho apilado, estado de carga, capacidades, costes, heatmaps).
- Log en vivo y cancelación desde la UI.

Avance:
- [x] Estructura (`app/streamlit_app.py` con `st.navigation`, selector de proyecto, `ui_state.py`).
- [x] **Ejecutar** (UC-5): validar, lanzar en segundo plano (`jobs/`), log en vivo, cancelar e historial.
- [x] **Resultados** (UC-6, UC-8, UC-9): KPIs, capacidades, costes, despacho semanal por bus, estado de carga, holguras por hora y descargas.
- [x] **Proyecto** (UC-1): crear un proyecto o un escenario desde plantilla (edificio, distrito o vacío) y ver escenarios y series.
- [x] **Series** (UC-2): importar CSV o Excel con conversión de unidades y validación, guardar en Parquet, asignar a un escenario, tabla de columnas y heatmap día × hora.
- [x] **Escenario** (UC-3, UC-4): datos generales (economía, tope y precio de CO₂, solver, series), buses, componentes (añadir, editar y eliminar, con formularios generados a partir del esquema), topología (Graphviz) y editor YAML. Guarda solo si el esquema es válido.
- [x] **Catálogo**: tabla de tecnologías con coste anualizado (P-ANN) y aviso de valores provisionales; copia del catálogo del paquete en el proyecto (`catalog.yaml`), que se edita (añadir, editar y eliminar tecnologías, o YAML). No deja eliminar ni renombrar una tecnología que use un escenario.
- [x] **Comparar** (UC-7, parte de la Fase 5): tabla de KPIs de hasta 8 ejecuciones, coste de abatimiento K-ABAT frente a una referencia, coste frente a emisiones, costes por tipo, capacidades y un KPI a elegir; descarga en CSV.
- [x] **Sankey** en Resultados (pestaña «Flujos»): energía anual por flujo en MWh/a, coloreada por vector; los almacenamientos se separan en carga y descarga, y las holguras aparecen como nodos «no físicos».

**DoD:** UC-1 a UC-9 se completan solo desde la UI (criterio de aceptación 3 del PRD). Cumplido salvo la parte de UC-7 que es de la Fase 5: crear variantes y barridos (comparar ejecuciones ya está en la página Comparar).

## Fase 5 — Escenarios, variantes y barridos  ✅ completada 2026-11-27

- Overrides por ruta, barridos en lote, página de comparación y coste de abatimiento entre escenarios.
- Tests de propiedades PR-1 a PR-4.

Avance:
- [x] Variantes (`scenarios/variants/`) y barridos (`scenarios/sweeps/`) con overrides por ruta (`scenarios/overrides.py`). Se resuelven al cargar, así que validar, ejecutar en segundo plano y la CLI (`run --point`, `sweep`) los tratan como escenarios.
- [x] UI: pestañas Variantes y Barridos en Escenario, lanzamiento de barridos en Ejecutar y selección de un barrido en Comparar. El coste de abatimiento K-ABAT ya estaba en Comparar.
- [x] La cola de ejecuciones avanza sola (`JobManager.start_polling`), sin depender de la página abierta.
- [x] PR-1 a PR-4 con hypothesis (`tests/reference_cases/test_pr_properties.py`).
- [x] DoD sobre el demo de distrito.

**DoD:** un barrido de 5 precios de CO₂ sobre el demo de distrito se lanza y compara desde la UI. **MVP completo.** Cumplido: se crea en Escenario › Barridos, se lanza en Ejecutar (5 ejecuciones en cola, de unos 6-7 min cada una) y se compara en Comparar. Con 0, 50, 100, 150 y 200 EUR/t, las emisiones bajan de 2318 a 1280 tCO₂/a, el coste sin CO₂ sube de 1,137 a 1,208 M EUR/a, el coste de abatimiento medio frente a 0 EUR/t va de 23 a 69 EUR/t, y todos los gaps quedan por debajo del 0,03 %.

## Reestructuración de la UI  ✅ completada 2026-11-28 (ADR 0007; el orden de pasos y Entradas los sustituye ADR 0008)

- Pasos encadenados con bloqueo: Proyecto → Entradas → Escenario → Ejecutar → Resultados / Comparar (`api.step_states`). Estado `pendiente | incompleto | completo` con lo que falta, aviso de qué fichero cambió y navegación con los pasos bloqueados deshabilitados.
- **Entradas** fusiona Series y Catálogo, sin perder funcionalidad.
- **Escenario**: General, Diagrama, Variantes, Barridos y YAML. Buses, Componentes y Topología se sustituyen por un editor de diagrama de 3 columnas (`scenarios/diagram.py` + `app/components/flow_editor`) que genera el mismo YAML.
- Valores por defecto centralizados en `defaults.py` y botón «Restaurar valores por defecto» por paso. Escenario por defecto `community` (FV individual y comunal, batería, bomba de calor y caldera), que se resuelve sin tocar nada (`tests/integration/test_default_flow.py`).

## Rediseño del flujo de trabajo (v0.2)  ✅ completado 2026-11-28 (ADR 0008)

- Asistente: Inicio → Mis proyectos → Proyecto → Escenarios → Consumos → Diseño → Restricciones → Variabilidad → Ejecutar → Resultados → Comparar escenarios, con bloqueo por pasos, «Anterior»/«Siguiente», estado de guardado y recuperación tras recargar (`?proyecto=`).
- `project.yaml` esquema 2 (duración, escenario actual, escenarios) y `workspace.py` (crear, copiar de referencia, duplicar, eliminar, migrar).
- Consumos por entidades × unidades iguales con perfiles normalizados → demandas horarias generadas; importación de las demandas de escenarios anteriores.
- Agrupación y disolución de vectores en el diagrama (sin pérdida de datos).
- Formulación: P-ANN-PRJ (duración del proyecto), C-BUDGET, C-SS y C-CO2-RED, con V-BUDGET, V-SS, K-INV y RC-13 a RC-15.
- Variabilidad de un parámetro × porcentaje, resultados por separado y comparación con el resultado base.

En `main`: commit `ebb2bcf` (382 tests en verde; benchmarks de 8760 h no ejecutados tras el cambio).

Pendiente de este bloque (próximos pasos sugeridos):
- Ejecutar `uv run pytest -m benchmark`: P-ANN-PRJ cambia el coste anualizado si el proyecto tiene duración.
- Editar el horizonte desde la UI (hoy fijo en 8760 h: exigiría recortar o regenerar series).
- Restricción de límite de costes de operación y, si se quiere, autoconsumo mínimo (no lineal con la definición de K-SC).
- Probar a mano el arrastre y el menú contextual del diagrama en otros navegadores (`AppTest` no ejecuta el JS).
- [x] Proyecto de ejemplo «Gorbeialdea» (actual y cuatro relatos a 2050) con las curvas `sector_uso`: `examples/gorbeialdea/build_project.py` lo genera en `projects/gorbeialdea`.

## Correcciones del flujo guiado  ✅ completado 2026-11-28 (ADR 0009)

- Ids de entidades y consumos derivados de los nombres, con propagación del renombrado (corrige los buses `bus_residencial_unifamiliar_*`).
- Un bus por entidad y vector; sin «agrupación» en Consumos (la unión se hace en Diseño); migración de proyectos al abrirlos.
- Guardado visible por entidad (verde / ámbar) y perfiles quitados solo en el escenario y sus copias.
- Paso «Parámetros generales» antes de Consumos; Restricciones con «Sin restricciones» explícito.
- Especificaciones obligatorias al añadir una tecnología; unidades nunca escritas; validación obligatoria antes de lanzar.
- Estado de cada paso al final de la página y plegado.

## Niveles edificio y región (v0.3)  ✅ completado 2026-12-01 (ADR 0011); celdas en Conexiones 2026-12-02 (ADR 0012)

- «Escala» fuera de Parámetros generales; sector, tipo de edificio, número de edificios y cubierta por entidad en Consumos; circuitos por consumo y red eléctrica común `bus_electricidad`.
- Equipos con `entity` (celda) o comunes; celdas por sector como nivel superior del diagrama de Conexiones con zoom a cada celda (ADR 0012), «Soluciones por edificio» en Resultados y capacidades por celda en Comparar; P-ROOF para la FV de cubierta; `entities.json` en cada ejecución.
- Ejemplo Gorbeialdea por tipo de edificio (10 tipos y transporte) y proyectos de referencia con sector.
- Subtipos de edificio dentro de un tipo (2026-12-02, ADR 0013): editor «Dividir en subtipos» en Consumos, bus de calor y porción de la demanda por subtipo (`consumptions.flatten`), caldera existente gestionada por subtipo (`fuel_bus`, potencia = punta del subtipo), equipos por subtipo en Diseño (máximo = punta del subtipo) y líneas por subtipo en Diseño y Resultados; test de extremo a extremo con todas las V-*.

Pendiente de este bloque:
- Coste y tiempo de R2 (red de calor) del ejemplo.
- `pending_moves` obsoletos tras A→B→A mientras el guardado está incompleto.
- Faltan tests de un hermano agrupado con `split_group`.
- Equipo común conectado al bus de una entidad borrada.
- Los presets sin vector esperado ofrecen todos los buses.
- Comparar «Por celda» solo está probado con una ejecución.
- «Fusionar todos los buses de un vector» solo existe en el diagrama plano de respaldo: no hay vía para fusionar vectores no calor entre celdas (ADR 0012).
- Con una sola entidad, el bus eléctrico común pertenece a esa entidad y la red genera un enlace entidad → común.
- Conexiones por niveles: el lienzo se verificó en Chrome sin interfaz sobre una página estática; falta comprobar en un navegador real el flujo de Streamlit (navegación entre niveles, foco para Esc tras el rerun, primera entrada en una celda y diálogos).
- Enfoque B (autoconsumo y compra por tipo de edificio), si se necesita.
- Subtipos (ADR 0013): demanda propia por edificio en cada subtipo; datos reales de edificios por combustible en Gorbeialdea (hoy, reparto proporcional al consumo); filas por subtipo en la tabla de consumos; conservar los casos de variabilidad de la caldera gestionada al renombrar un subtipo; aviso al apagar «Dividir en subtipos» y mensaje claro cuando `parse_spec` rechaza el guardado; verificar en un navegador real el bloqueo de conexiones de bloques gestionados.

## Fase 6+ — Post-MVP (orden por decidir)

- Días tipo con `tsam` y almacenamiento estacional entre periodos.
- Multinodo (NTC) y redes de calor.
- Multiperiodo de inversión 2025–2050 con catálogo por año.
- Vectores: H₂, biomasa, movilidad eléctrica (V2G), CCS.
- Tarifas con término de potencia (periodos P1–P6).
- Multiobjetivo con ε-restricción (frontera de Pareto coste–CO₂).
- Conectores de datos (PVGIS, renewables.ninja, ENTSO-E, ESIOS, `demandlib`).
- Escala regional o nacional (reevaluar ADR 0001 si hace falta linopy).
- Informe HTML o PDF y precios sombra (LP con las enteras fijadas).
