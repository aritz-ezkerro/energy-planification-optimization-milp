# CLAUDE.md — milp_energy

Aplicación local en Python para optimizar la descarbonización de sistemas energéticos (edificio y distrito) mediante MILP, usando `oemof.solph` como motor de formulación y HiGHS como solver por defecto.

**Estado actual (v0.3, en `main`):** sobre la v0.2, niveles edificio y región (ADR 0011): consumos con sector, tipo de edificio, número de edificios y cubierta; red eléctrica común; equipos de celda (`entity`) o comunes; celdas como nivel superior del diagrama de Conexiones con zoom a cada celda (ADR 0012), «Soluciones por edificio» en Resultados y celdas en Comparar; P-ROOF; ejemplo Gorbeialdea por tipo de edificio; subtipos de edificio dentro de un tipo (ADR 0013: `Entity.subtypes`, bus de calor y porción de demanda por subtipo vía `consumptions.flatten`, la única vista de lectura; caldera existente gestionada por subtipo con `fuel_bus`, bloqueada en Diseño; equipos y resultados por etiqueta `subtype`). Pendientes: coste y tiempo de R2, fusión de vectores no calor entre celdas (solo en el diagrama plano de respaldo), bus eléctrico común de un proyecto con una sola entidad, variabilidad de una entidad borrada y sin agrupación por celdas en variabilidad y barridos; de los subtipos, demanda propia por edificio, el reparto provisional de edificios por combustible en Gorbeialdea «actual» (proporcional al consumo; R1 a R4 sin subtipos) y los menores del ADR 0013. **Base v0.2:** MVP completo (Fases 0 a 5) más el rediseño guiado de ADR 0008 con las correcciones de ADR 0009: Inicio → Mis proyectos → Proyecto → Escenarios → Parámetros generales → Consumos → Diseño → Restricciones → Variabilidad → Ejecutar → Resultados → Comparar escenarios (`workspace.py`, vistas en `app/views/`), con P-ANN-PRJ, C-BUDGET, C-SS y C-CO2-RED (RC-13 a RC-15). Ids de consumos derivados de los nombres, un bus por entidad y vector, unidades elegidas (nunca escritas) y validación obligatoria antes de ejecutar. Siguiente: los pendientes del rediseño y la Fase 6+ (post-MVP, orden por decidir). Consulta `ROADMAP.md`.

<!-- BEGIN RESUMEN: CONTEXTO METODOLÓGICO -->

## Metodología del proyecto

Minimizar el coste total anualizado (inversión + operación + CO₂) de un edificio o distrito con un MILP horario de un año, decidiendo capacidades y despacho, con un tope de CO₂ opcional, y verificar físicamente la solución.

### Secuencia metodológica
1. Sistema y escenario (buses por vector, componentes, horizonte, economía).
2. Datos: series horarias del usuario (o sintéticas en los demos) y catálogo (provisional), en unidades internas.
3. Validación previa (topología, rangos, coherencia, no acotación).
4. Preprocesado: anualidad P-ANN (o P-ANN-PRJ con la duración del proyecto), COP de Carnot P-COP y prorrateo W-PRORATE ($w=|T|\Delta t/8760$).
5. MILP: objetivo O-* y restricciones C-* (`docs/MATH_FORMULATION.md`).
6. Resolución con HiGHS (gap 1 %), con arranque MIP desde la relajación LP (S-WARM); si es infactible, se reintenta con holguras para diagnosticar.
7. Verificación V-* → 8. KPIs K-* (LCOE y LCOH por el método de la energía).
9. Escenarios: variantes y barridos (overrides por ruta sobre un base, resueltos antes de la fase 2) y comparación con K-ABAT.
10. Transversal: casos analíticos RC-1 a RC-15, propiedades PR-1 a PR-4 y benchmarks de los demos.

### Procedimientos y criterios esenciales
- Las fórmulas de `MATH_FORMULATION.md` son la referencia: no se cambian sin actualizar el documento y añadir un RC.
- La duración del proyecto (`project.yaml: lifetime`) se hereda en cada escenario y anualiza con P-ANN-PRJ (reposiciones y valor residual); no es el horizonte simulado.
- Los términos anuales y el tope de CO₂ se multiplican por $w$; `max_startups` pasa a $\lceil w N\rceil$; $u_{-1}=0$.
- La holgura está desactivada por defecto: solo entra al reintentar un modelo infactible (ADR 0006).
- Restricciones opcionales por escenario: C-CO2 (con reducción C-CO2-RED frente al escenario actual), C-BUDGET (inversión inicial) y C-SS (autosuficiencia eléctrica).
- Todas las V-* son fatales salvo V-SLACK, que marca la ejecución como «no física».
- K-COST $= Z -$ O-SLACK $+$ O-FOM-EX; $\sum_b \lambda_b D_b =$ K-COST.
- K-ABAT usa el coste anualizado sin O-CO2, para comparar escenarios con precios de CO₂ distintos.

### Restricciones
Un solo nodo, un año, paso de 1 h y sin clustering. Una inversión no convexa no admite capacidad existente (solph 0.6). El catálogo es provisional.

### Documentación
Consultar `docs/resumen.md` para conocer la metodología completa y actualizada.

<!-- END RESUMEN: CONTEXTO METODOLÓGICO -->

## Documentos de referencia (léelos antes de tocar la zona correspondiente)

| Si vas a tocar... | Lee primero |
|---|---|
| Alcance, requisitos, criterios de aceptación | `PRD.md` |
| Capas, dependencias entre módulos, ejecución en segundo plano | `docs/ARCHITECTURE.md` |
| `compiler/`, restricciones, función objetivo | `docs/MATH_FORMULATION.md` |
| Esquema YAML, series, catálogo, unidades, resultados | `docs/DATA_SCHEMA.md` |
| Tests, casos de referencia, tolerancias | `docs/VALIDATION_PLAN.md` |
| Por qué se eligió X | `docs/adr/` (flujo de la UI y ficheros del proyecto: ADR 0008) |
| Qué hacer a continuación | `ROADMAP.md` |

Si un cambio contradice uno de estos documentos, **actualiza el documento en el mismo cambio** o, si es una decisión nueva, crea un ADR (`docs/adr/NNNN-titulo.md`).

## Stack

- Python 3.12, gestionado con `uv` (`pyproject.toml` + `uv.lock`).
- `oemof.solph` 0.6.x (0.6.7 en `uv.lock`) sobre Pyomo 6.11, con pandas 3.x.
- Solver: HiGHS vía `highspy`. Gurobi opcional si está instalado y licenciado.

### Peculiaridades de solph 0.6 ya verificadas

- HiGHS se resuelve con `solve/warm_start.py::solve_highs`, que llama directamente a `pyomo.contrib.appsi.solvers.Highs` en lugar de a `model.solve(...)`. Así puede pasar a HiGHS una solución inicial (S-WARM). Gurobi sigue usando `model.solve(solver="gurobi")`. **No** uses `"appsi_highs"`: pasa por `SolverFactory(solver_io=...)` y falla.
- `model.solve()` devuelve un objeto `solph.Results`. Estado, objetivo y gap están en `results.solver["optimal" | "termination_condition" | "objective" | "gap"]`, y los flujos en `results["flow"]` (columnas `(nodo_origen, nodo_destino)`). `solph.processing.results` y `Model.results()` están obsoletos: no los uses.
- Si el resultado no es óptimo, `solve()` lanza `RuntimeError` salvo que se pase `allow_nonoptimal=True`. `solve/` lo llama con `allow_nonoptimal=True` y traduce el estado a `SolveStatus`, o a `InfeasibleModelError`.
- `solve/runner.py` lee los resultados directamente de las variables Pyomo de solph, no de `solph.Results`:
  - `model.flow[i, o, t]`;
  - `InvestmentFlowBlock.invest` es la capacidad **nueva**, mientras que `InvestNonConvexFlowBlock.invest` es la capacidad **total**;
  - `storage_content[n, t]` se indexa en `TIMEPOINTS` (0..N), y el instante `t+1` es el final del paso `t`.
- Los bloques de solph pueden existir **vacíos**, sin variables: usa `getattr(block, "status", None)`, nunca `block.status` directamente.
- Opciones de HiGHS (`highs_options` de appsi): `mip_rel_gap`, `time_limit`, `threads` y `log_file`. La salida de consola de HiGHS va al `logging` de Python. Al pasar una solución inicial, las variables sin valor (`None`) se envían como indefinidas y HiGHS completa el resto con un LP.
- `NonConvex` asume la unidad apagada antes de $t=0$ (`initial_status=0`): encenderla en $t=0$ cuenta un arranque.
- `Investment(nonconvex=True)` no admite `existing`, y `InvestNonConvexFlowBlock` ignora `existing`. `validation` lo impide con un error explícito.

### Entorno Windows

- `uv` y `git` se instalaron con winget. Si una terminal abierta antes de la instalación no los encuentra, reiníciala o recarga el PATH: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`.
- `pyproject.toml` declara `tool.uv.required-environments` para Windows x64 porque algunas versiones recientes (p. ej. de `hypothesis`) no publican wheel para esta plataforma.
- `pydantic` v2 (esquemas), `pint` (unidades en la entrada), `pandas` + `pyarrow` (series), `PyYAML`, SQLite (`sqlite3` de la librería estándar).
- `typer` (CLI), `streamlit` (UI), `plotly` (gráficos), `openpyxl` (exportación a Excel).
- Calidad: `pytest`, `hypothesis`, `ruff` (lint + formato), `mypy` (estricto en `src/`), `pre-commit`.

## Comandos (PowerShell, Windows)

```powershell
uv sync --extra ui                        # instalar dependencias (incluye Streamlit y Plotly)
uv run milp-energy version                # versiones de milp-energy, solph, pyomo y highspy
uv run pytest                             # todos los tests
uv run pytest -m "not slow"               # tests rápidos
uv run pytest tests/reference_cases       # casos de referencia analíticos
uv run ruff check . ; uv run ruff format .
uv run mypy src
uv run pytest -m benchmark               # demos de 8760 h (< 10 min, gap <= 1 %)
uv run milp-energy init projects/mi_proyecto --template district   # o building
uv run milp-energy validate projects/mi_proyecto/scenarios/base.yaml
uv run milp-energy run projects/mi_proyecto/scenarios/base.yaml
uv run milp-energy sweep projects/mi_proyecto/scenarios/sweeps/precio_co2.yaml   # todos los puntos
uv run milp-energy list-runs projects/mi_proyecto
uv run milp-energy export <run_id> salida/ --project projects/mi_proyecto --format xlsx
uv run streamlit run app/streamlit_app.py
```

Antes de dar una tarea por terminada: `ruff check`, `mypy src` y `pytest` deben pasar. Si algo no pasa, dilo explícitamente.

## Estructura del repositorio (objetivo)

```
src/milp_energy/
  domain/      # modelos pydantic: Scenario, Bus, componentes, Catalog, TimeSeriesTable. Sin solph.
  units/       # conversión de unidades con pint (solo en la frontera de entrada/salida)
  io/          # carga y guardado de YAML, CSV/Excel y Parquet; normalización de series temporales
  catalog/     # carga y resolución del catálogo tecnológico; anualización; data/technologies.yaml
  validation/  # comprobaciones previas a la optimización (topología, rangos, series)
  compiler/    # dominio -> solph.EnergySystem + restricciones propias. ÚNICO módulo que importa oemof
  solve/       # ejecución del solver, opciones, holguras, diagnóstico
  results/     # comprobaciones V-* (checks.py), KPIs K-* (kpis.py), ficheros y Excel (export.py), celdas de una ejecución (cells.py)
  scenarios/   # plantillas con datos sintéticos (templates.py); overrides y barridos (fase 5); celdas por tipo de edificio (cells.py); subtipos y su caldera gestionada (subtypes.py)
  jobs/        # procesos hijo (manager.py) y registro de ejecuciones runs.sqlite (registry.py)
  viz/         # funciones puras que devuelven figuras Plotly
  workspace.py # ficheros del proyecto del asistente: escenarios, consumos, perfiles, variabilidad (ADR 0008)
  api.py       # fachada de servicios que usan la CLI y la UI
  cli.py       # typer
app/           # Streamlit (solo llama a milp_energy.api); vistas en app/views/ (no pages/)
projects/      # proyectos del usuario: scenarios/, timeseries/, results/
tests/         # unit/, integration/, reference_cases/
docs/
```

## Reglas de arquitectura (no negociables)

1. **Solo `compiler/` importa `oemof.solph`.** `domain/` no sabe nada de solph. `results/` trabaja sobre un objeto de resultados propio que genera `compiler/`/`solve/`.
2. **La UI y la CLI solo llaman a `milp_energy.api`.** No hay lógica de modelado en `app/`.
3. **`viz/` contiene funciones puras:** reciben resultados y devuelven `plotly.graph_objects.Figure`. Sin estado y sin Streamlit.
4. **Unidades internas fijas:** potencia en **MW**, energía en **MWh**, dinero en **EUR**, emisiones en **tCO2eq**, precios en **EUR/MWh**, factores de emisión en **tCO2eq/MWh**, CAPEX en **EUR/MW** (o **EUR/MWh** para la capacidad energética de almacenamiento). Se convierte solo al leer y al exportar o mostrar. Nunca se convierten unidades dentro de `compiler/`.
5. **Paso de tiempo:** 1 h fijo en el MVP y 8760 pasos. Los flujos son potencias medias del paso (MW). Energía = potencia × Δt. Escribe siempre `* dt_h` aunque valga 1, para que el código no se rompa si cambia la resolución.
6. **Cada restricción o término del objetivo tiene un ID** (`C-BAL`, `C-CONV`, `O-CAPEX`...) definido en `docs/MATH_FORMULATION.md`. El código que la implementa lo cita en un comentario (`# C-STO-1`). Una restricción nueva sin entrada en el documento no se acepta.
7. **No uses big-M arbitrarios.** Toda variable de inversión tiene una capacidad máxima finita, y los big-M se derivan de ella.
8. **Reproducibilidad:** cada ejecución guarda `manifest.json` con el hash de las entradas, las versiones (paquete, solph, solver), el estado, el gap y el tiempo, además de `model.lp` y `solver.log`.

## Convenciones de código

- Identificadores, código, docstrings y mensajes de log en **inglés**. Documentación de `docs/` y textos de la UI en **español**.
- Tipado completo y `mypy --strict` en `src/`. Nada de `Any` sin justificar.
- `pathlib.Path`, nunca rutas como cadenas. Nada de rutas absolutas en el código.
- `logging` (módulo `logging`), nunca `print` en `src/`.
- Errores de usuario: excepciones propias en `milp_energy.errors` (`ScenarioValidationError`, `InfeasibleModelError`...) con un mensaje accionable que diga qué componente, qué campo y qué valor esperado.
- Los valores numéricos del catálogo y de los ejemplos llevan unidad explícita y fuente.
- Las magnitudes del dominio se declaran con los alias de `domain/quantities.py` (`Power`, `CostPerPower`, `PriceOrSeries`...), nunca con `float` a secas. El YAML del usuario se valida en modo estricto (`context={"strict_units": True}`); el código Python puede pasar floats en unidades internas (ver `DATA_SCHEMA.md` §1).
- Los errores de entrada se acumulan y se devuelven todos juntos (`ScenarioValidationError.problems`, `ValidationReport.errors`), no uno a uno.
- Ficheros de texto en UTF-8. Los CSV se leen y escriben con `encoding="utf-8"` explícito (estamos en Windows).

## Tests

- Cualquier cambio en `compiler/` o `solve/` necesita un test, y si añade física nueva, un **caso de referencia con solución analítica** en `tests/reference_cases/` (ver `docs/VALIDATION_PLAN.md`).
- Tras cada resolución, en los tests de integración se ejecutan todas las comprobaciones V-* (`results.assert_energy_balance`: balance, almacenamiento, ciclo, capacidad, objetivo recalculado y CO₂). En los casos de referencia lo hace `tests/reference_cases/helpers.solve`.
- Los tests que dependen del solver se marcan con `@pytest.mark.solver`, y los que tardan más de 5 s con `@pytest.mark.slow`.
- Los MILP de los tests se resuelven con `mip_gap=0` o con tolerancias explícitas.

## Qué NO hacer

- No añadir vectores, escalas ni funcionalidades fuera del MVP (multinodo, multiperiodo, clustering, conectores externos) sin que lo pida `ROADMAP.md` o el usuario.
- No meter lógica en Streamlit ni guardar estado del modelo en `st.session_state` más allá de referencias o ids.
- No silenciar avisos del solver ni de pandas. Si un escenario es infactible, no devolver resultados parciales como si fueran válidos.
- No commitear `projects/*/results/`, ficheros `.lp` grandes ni licencias de solvers.

## Agentes y skills del proyecto

- `.claude/agents/milp-formulation-reviewer.md`: revisa (sin editar) cambios en la formulación contra `MATH_FORMULATION.md`, unidades y semántica de solph. Úsalo tras tocar `compiler/`.
- `.claude/agents/validation-engineer.md`: diseña casos de referencia analíticos y escribe tests de validación física.
- `.claude/agents/docs-sync.md`: comprueba que los documentos de `docs/` siguen reflejando el código y los actualiza.
- `.claude/agents/ui-critic.md`: crítico de interfaz; recorre la app en el navegador y en `app/` y propone mejoras priorizadas (sin editar). Úsalo tras cambiar una vista o antes de cerrar un bloque del ROADMAP.
- `.claude/agents/ui-implementer.md`: aplica en `app/` los hallazgos de `ui-critic` (bloqueantes, importantes y menores pequeños), los verifica en el navegador y deja pendiente, con motivo, lo que exige tocar `src/` o un ADR. Úsalo justo después de una revisión de `ui-critic`.
- `.claude/skills/add-component-type/`: lista de pasos para añadir un nuevo tipo de componente o tecnología de principio a fin.
- `.claude/skills/resumen/` (`/resumen`): reconstruye la metodología en `docs/resumen.md` y actualiza el bloque «Metodología del proyecto» de este fichero.
