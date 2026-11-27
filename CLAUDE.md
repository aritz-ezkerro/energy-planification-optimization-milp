# CLAUDE.md — milp_energy

Aplicación local en Python para optimizar la descarbonización de sistemas energéticos (edificio y distrito) mediante MILP, usando `oemof.solph` como motor de formulación y HiGHS como solver por defecto.

**Estado actual:** Fases 0, 1 y 2 completadas (bootstrap; dominio, unidades, catálogo, series y validación; compilador a solph, resolución y comprobaciones V-*). Siguiente: Fase 3 (KPIs, persistencia, CLI y registro de ejecuciones). Consulta `ROADMAP.md`.

## Documentos de referencia (léelos antes de tocar la zona correspondiente)

| Si vas a tocar... | Lee primero |
|---|---|
| Alcance, requisitos, criterios de aceptación | `PRD.md` |
| Capas, dependencias entre módulos, ejecución en segundo plano | `docs/ARCHITECTURE.md` |
| `compiler/`, restricciones, función objetivo | `docs/MATH_FORMULATION.md` |
| Esquema YAML, series, catálogo, unidades, resultados | `docs/DATA_SCHEMA.md` |
| Tests, casos de referencia, tolerancias | `docs/VALIDATION_PLAN.md` |
| Por qué se eligió X | `docs/adr/` |
| Qué hacer a continuación | `ROADMAP.md` |

Si un cambio contradice uno de estos documentos, **actualiza el documento en el mismo cambio** o, si es una decisión nueva, crea un ADR (`docs/adr/NNNN-titulo.md`).

## Stack

- Python 3.12, gestionado con `uv` (`pyproject.toml` + `uv.lock`).
- `oemof.solph` 0.6.x (0.6.7 en `uv.lock`) sobre Pyomo 6.11, con pandas 3.x.
- Solver: HiGHS vía `highspy`. Gurobi opcional si está instalado y licenciado.

### Peculiaridades de solph 0.6 ya verificadas

- HiGHS se invoca con `model.solve(solver="highs")`: solph usa directamente la API appsi de Pyomo. **No** uses `"appsi_highs"`, porque pasa por `SolverFactory(solver_io=...)` y falla.
- `model.solve()` devuelve un objeto `solph.Results`. Estado, objetivo y gap están en `results.solver["optimal" | "termination_condition" | "objective" | "gap"]`, y los flujos en `results["flow"]` (columnas `(nodo_origen, nodo_destino)`). `solph.processing.results` y `Model.results()` están obsoletos: no los uses.
- Si el resultado no es óptimo, `solve()` lanza `RuntimeError` salvo que se pase `allow_nonoptimal=True`. `solve/` lo llama con `allow_nonoptimal=True` y traduce el estado a `SolveStatus`, o a `InfeasibleModelError`.
- `solve/runner.py` lee los resultados directamente de las variables Pyomo de solph, no de `solph.Results`:
  - `model.flow[i, o, t]`;
  - `InvestmentFlowBlock.invest` es la capacidad **nueva**, mientras que `InvestNonConvexFlowBlock.invest` es la capacidad **total**;
  - `storage_content[n, t]` se indexa en `TIMEPOINTS` (0..N), y el instante `t+1` es el final del paso `t`.
- Los bloques de solph pueden existir **vacíos**, sin variables: usa `getattr(block, "status", None)`, nunca `block.status` directamente.
- Opciones de HiGHS vía `cmdline_options`: `mip_rel_gap`, `time_limit`, `threads` y `log_file`. La salida de consola de HiGHS va al `logging` de Python.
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
uv run milp-energy validate projects/demo/scenarios/base.yaml
uv run milp-energy run projects/demo/scenarios/base.yaml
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
  results/     # extracción de resultados, KPIs, comprobaciones de balance, exportación
  scenarios/   # overrides sobre el escenario base y barridos paramétricos
  jobs/        # ejecuciones en segundo plano y registro de ejecuciones en SQLite
  viz/         # funciones puras que devuelven figuras Plotly
  api.py       # fachada de servicios que usan la CLI y la UI
  cli.py       # typer
app/           # Streamlit (solo llama a milp_energy.api)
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
- `.claude/skills/add-component-type/`: lista de pasos para añadir un nuevo tipo de componente o tecnología de principio a fin.
