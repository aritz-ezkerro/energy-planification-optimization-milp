# Arquitectura — milp_energy

## 1. Visión general

```
               ┌──────────────┐     ┌──────────────┐
               │  Streamlit   │     │   CLI typer  │
               │   (app/)     │     │   (cli.py)   │
               └──────┬───────┘     └──────┬───────┘
                      └─────────┬──────────┘
                                ▼
                      ┌───────────────────┐
                      │  api.py (fachada) │
                      └─────────┬─────────┘
       ┌───────────────┬────────┼───────────┬───────────────┐
       ▼               ▼        ▼           ▼               ▼
   io/ + units/    scenarios/  jobs/     results/          viz/
   (YAML, CSV,     (overrides, (SQLite,  (KPIs, checks,   (Plotly,
    Parquet)        sweeps)    procesos)  export)          puro)
       │               │        │           ▲
       ▼               ▼        ▼           │
   domain/  ──►  validation/ ──► compiler/ ──► solve/ ──► RawResults
   (pydantic)                   (solph)      (HiGHS/Gurobi)
                    catalog/ ───┘
```

Flujo de una ejecución:

1. `io` carga el YAML del escenario y las series; `units` convierte a unidades internas.
2. Si el fichero es una variante o un barrido (tiene `base`), `io` lo resuelve con `scenarios.overrides.resolve_raw`: carga el escenario base, aplica los overrides por ruta (y, en un barrido, el valor del punto elegido) y valida el resultado como un `Scenario` (pydantic) normal.
3. `validation` comprueba topología, rangos y series. Si hay errores, `ScenarioValidationError` con todos los problemas juntos.
4. `compiler` construye el `solph.EnergySystem` y el `solph.Model`, y añade las restricciones propias (p. ej. el tope de CO₂). Devuelve también un `ComponentMap` que traduce los ids de dominio a objetos de solph.
5. `solve` escribe el `.lp`, resuelve, captura el log y comprueba el estado de terminación. Devuelve `RawResults` (flujos, capacidades, estados de carga, binarias, objetivo, gap y estado) en estructuras pandas indexadas por id de dominio, ya sin objetos de solph.
6. `results` calcula los KPIs, ejecuta `assert_energy_balance` y detecta holguras activas. Persiste en `projects/<p>/results/<run_id>/`.
7. `viz` genera las figuras a partir de los resultados persistidos.

## 2. Reglas de dependencia

| Módulo | Puede importar | No puede importar |
|---|---|---|
| `units` | `errors`, pint | todo lo demás del paquete (incluido `domain`) |
| `domain` | stdlib, pydantic, pandas, `units`, `errors` | todo lo demás del paquete, oemof |
| `catalog` | `domain`, `errors` | `compiler`, `solve`, oemof |
| `io` | `domain`, `catalog`, `units`, `scenarios.overrides` (funciones puras sobre dicts) | `compiler`, `solve`, oemof |
| `validation` | `domain`, `catalog` (`io` solo para anotaciones de tipo) | oemof |
| `compiler` | `domain`, `catalog`, **oemof.solph**, pyomo | `results`, `viz`, `app` |
| `solve` | `compiler`, pyomo, highspy | `viz`, `app` |
| `results` | `domain`, `solve` (solo el tipo `RawResults`) | oemof |
| `viz` | `results`, `scenarios.diagram`, `defaults`, plotly | streamlit, oemof |
| `scenarios` | `domain`, `errors`, `defaults` (plantillas, datos sintéticos, variantes, barridos y diagrama) | `io`, `compiler`, `solve`, `results`, `jobs`, oemof |
| `defaults` | stdlib (valores por defecto de la UI y las plantillas) | todo el resto del paquete |
| `jobs` | stdlib (`sqlite3`, `subprocess`) | todo el resto del paquete: lanza `python -m milp_energy.cli` |
| `api` | todo lo anterior | streamlit |
| `app/` | `milp_energy.api`, `milp_energy.viz` | el resto |

Se verificará con un test de arquitectura (`tests/unit/test_architecture.py`) que analiza los imports con `ast`.

## 3. Ejecución en segundo plano (`jobs/`)

- Cada ejecución es un **proceso hijo**: `python -m milp_energy.cli run <scenario.yaml> --run-id <id> [--point <i>]` (`--point` elige el punto de un barrido). Aislar el proceso evita que una fuga de memoria de Pyomo o un cuelgue del solver tumbe la UI, y permite cancelar con `terminate()`.
- `api.submit_run` valida, registra la ejecución como `queued` y la entrega a `jobs.JobManager`. El hijo actualiza el registro (`running` y estado final). El gestor, con `poll()`, arranca las ejecuciones en cola, aplica el timeout (`timeout`), cancela (`cancelled`) y marca como `failed` un hijo que termina sin escribir su estado. La salida del hijo va a `results/<run_id>/process.log`.
- `api.submit_sweep` valida todos los puntos de un barrido y encola una ejecución por punto. Su `variant` en el registro es `<barrido>: <parámetro>=<valor>`, y el manifiesto guarda `sweep_point`.
- `JobManager.start_polling()` llama a `poll()` desde un hilo daemon cada 2 s, con un cerrojo compartido con la UI. Así la cola avanza aunque nadie mire la página Ejecutar; la UI lo arranca al crear el gestor del proyecto.
- La CLI `run` ejecuta en primer plano y también registra la ejecución; `sweep` resuelve todos los puntos de un barrido, uno tras otro. Códigos de salida: 0 `succeeded`, 3 `succeeded_with_slack`, 4 `infeasible`, 5 `failed`, 6 `succeeded_suboptimal`, 1 escenario no válido.
- Registro en `projects/<p>/runs.sqlite`, tabla `runs(run_id, scenario, variant, status, created_at, started_at, finished_at, objective, mip_gap, message, pid)`.
- Estados: `queued → running → (succeeded | succeeded_with_slack | succeeded_suboptimal | infeasible | failed | cancelled | timeout)`. `succeeded_suboptimal` indica una solución válida, que pasa las V-*, pero con la que el solver paró (límite de tiempo) antes de alcanzar `solver.mip_gap`.
- El log del solver se escribe en `results/<run_id>/solver.log`; la UI lo lee de forma incremental.
- Concurrencia: por defecto 1 ejecución a la vez (el solver ya usa varios hilos). Se puede configurar.
- `run_id` = `YYYYMMDD-HHMMSS-<hash8 de las entradas>`.

## 4. Persistencia

```
projects/<proyecto>/
  project.yaml               # nombre, descripción, escala por defecto, catálogo usado
  scenarios/
    base.yaml
    variants/co2_cap_500.yaml   # overrides sobre base
    sweeps/co2_price.yaml       # definición del barrido
    diagrams/base.yaml          # orden de columnas y bloques en borrador del diagrama (DATA_SCHEMA §2.1)
  timeseries/
    base.parquet             # series en unidades internas, índice 0..8759
    base.meta.yaml           # unidad original, fuente y fecha de importación por columna
  results/<run_id>/          # ver DATA_SCHEMA.md §6
  runs.sqlite
  .steps.json                # huellas de los pasos completos de la UI (no versionado)
src/milp_energy/catalog/data/technologies.yaml  # catálogo por defecto ("catalog: default"); un proyecto puede tener su copia
```

Los YAML y las series se pueden versionar con git; `results/` y `runs.sqlite` no.

## 5. UI Streamlit (`app/`)

App de pasos encadenados: cada paso se desbloquea cuando el anterior está completo (ADR 0007).

1. **Proyecto:** crear o abrir proyecto y crear un escenario desde plantilla (comunidad, que es la de por defecto, edificio o distrito).
2. **Entradas:** dos pestañas.
   - *Series temporales:* subir CSV o Excel, previsualizar, validar, ver heatmaps y asignar a un escenario.
   - *Catálogo de tecnologías:* consultar, copiar al proyecto y editar.

   Completo con una demanda (`demand_*`), un recurso (`*_cf`), un precio (`price_*`) y un catálogo con al menos una tecnología.
3. **Escenario:** pestañas General (economía, CO₂ y solver), **Diagrama** (editor de buses, componentes y topología), Variantes, Barridos y YAML. Completo cuando el diagrama no tiene problemas y el escenario pasa la validación.
4. **Ejecutar:** lanzar escenario, variante o barrido; cola, log en vivo y cancelación. Se desbloquea con Escenario completo.
5. **Resultados:** KPIs, capacidades, costes, Sankey, despacho y estado de carga. Diagnóstico de holguras. Se desbloquea con al menos una ejecución terminada.
6. **Comparar:** tabla y gráficos de N ejecuciones. Mismo desbloqueo que Resultados.

`st.session_state` solo guarda ids (proyecto, escenario, run_id, bloque seleccionado). Los datos se leen con `api` y se cachean con `st.cache_data`, usando como clave `run_id` o el hash o la fecha del fichero.

Implementación:
- `app/streamlit_app.py` registra las páginas con `st.navigation(position="hidden")` y dibuja la navegación con `ui_state.step_navigation`. Los pasos bloqueados aparecen deshabilitados, con el tooltip «Completa X para continuar».
- **Pasos:** `api.step_states(proyecto, escenario)` calcula cada paso desde los ficheros: estado `pendiente | incompleto | completo`, lo que falta, si está desbloqueado (`api.STEP_REQUIRES`) y qué fichero cambió desde la última vez que estuvo completo (`<proyecto>/.steps.json`, no versionado).
  - Cada página llama a `ui_state.require_step`, que la detiene si está bloqueada, y a `ui_state.step_banner`, que muestra lo que falta.
- **Valores por defecto:** están todos en `milp_energy/defaults.py`; la UI los lee como `api.defaults`. Cada paso tiene «Restaurar valores por defecto», que pide confirmación (`api.restore_default_project`, `restore_default_series`, `restore_default_catalog` y `restore_default_scenario`).
- **Entradas:** `app/pages/entradas.py` monta las secciones `app/sections/series.py` y `app/sections/catalog.py`, que son las antiguas páginas Series y Catálogo convertidas en funciones `render(project)`.
- **Diagrama:** `scenarios/diagram.py` (puro) convierte escenario ↔ diagrama, aplica las ediciones (`add_block`, `connect`, `disconnect`, `move_block`, `update_block`, `delete_block`) y valida en vivo:
  - todo consumo tiene una fuente en su bus;
  - no hay bloques huérfanos;
  - el vector energético de cada conexión es coherente;
  - ningún bus se queda sin entrada o sin salida;
  - el catálogo y las series referenciadas existen.

  `api.load_diagram`, `api.save_diagram` y `api.diagram_report` hacen de puente con los ficheros. `viz/diagram.py::diagram_view` prepara la vista del editor.
  - El editor es el componente `app/components/flow_editor.py` (`st.components.v2`, JS y CSS en línea, sin dependencias). Emite una acción por gesto y la página la aplica.
  - El formulario del bloque seleccionado edita sus campos: tecnología del catálogo, series `ts:` de Entradas y overrides. Las conexiones solo se editan en el diagrama.
- `app/ui_state.py` concentra el estado compartido:
  - el proyecto y el escenario elegidos;
  - el estado de los pasos, cacheado por fecha de los ficheros;
  - un `JobManager` por proyecto con `st.cache_resource`, que mantiene vivos los procesos hijo entre recargas;
  - `load_run` con `st.cache_data`.
- La página **Ejecutar** lanza un escenario, una variante o un barrido (una ejecución por punto). Refresca la sección «En curso» con un `st.fragment(run_every=3)`; cuando termina una ejecución, fuerza una recarga completa.
- La página **Escenario** incluye las pestañas **Variantes** y **Barridos** del escenario base elegido (`app/derived_ui.py`). Cada variante o barrido es un fichero propio, que se escribe con `api.save_variant` o `api.save_sweep`; las rutas sugeridas salen de `api.override_paths`.
- La página **Comparar** puede marcar de una vez la última ejecución de cada punto de un barrido, en el orden del barrido.
- Las figuras salen de `viz/figures.py`:
  - paleta categórica validada, con pasos claros u oscuros según `st.context.theme`;
  - color fijo por componente según el orden del escenario;
  - como máximo 8 series; el resto se agrupa en «Otros».
- La página **Escenario** edita el YAML en bruto, sin convertir unidades: los campos de cada componente salen del esquema (`api.COMPONENT_FIELDS`) y `api.save_scenario_raw` solo escribe si el esquema es válido. Las claves de los widgets incluyen un hash del contenido, así que se reinician cuando el fichero cambia.
- La pestaña **Catálogo** de Entradas solo lee el catálogo del paquete. Para editar, `api.copy_default_catalog` lo copia a `<proyecto>/catalog.yaml` y apunta a él los escenarios elegidos. `api.save_catalog_raw` solo escribe si el esquema es válido, y la página no deja eliminar ni renombrar una tecnología que use un escenario (`api.catalog_usage`). Los campos de cada categoría están en `api.TECH_FIELDS`.
- La página **Comparar** lee las ejecuciones con `api.compare_runs` (KPIs, capacidades sin las conexiones a red y costes anualizados por tipo) y calcula K-ABAT con `api.abatement_costs`. Admite hasta 8 ejecuciones, una por color de la paleta. Las figuras están en `viz/compare.py`.
- `app/forms.py` reúne los helpers de formularios que comparten Escenario y Catálogo (valor YAML ↔ texto, hash de contenido para las claves, mensaje tras guardar).
- `viz/sankey.py` dibuja el Sankey anual de Resultados a partir de `flows.parquet`. Separa cada almacenamiento en «carga» y «descarga» para evitar ciclos, y repite los prefijos de holgura del compilador, porque `viz` no importa `compiler` (un test comprueba que coinciden).
- `viz/topology.py` devuelve código DOT (Graphviz), y `viz/diagram.py` el diccionario de la vista del editor: son las dos funciones de `viz` que no devuelven una figura de Plotly. El editor reutiliza los colores por vector de la topología.
- `.streamlit/config.toml` desactiva las estadísticas de uso de Streamlit (no salen datos del equipo).
- `tests/unit/test_architecture.py` comprueba que `app/` solo importa `milp_energy.api` y `milp_energy.viz`.

## 6. Puntos de extensión

- **Nuevo tipo de componente:** modelo en `domain/components.py` + *builder* `_<tipo>` en `compiler/build.py` registrado en `_BUILDERS` + entrada en `MATH_FORMULATION.md` + caso de referencia. Ver la skill `add-component-type`.
- **Nueva restricción global:** función en `compiler/build.py` (como `_add_co2_cap`) que recibe el `CompiledModel` y se llama desde `compile_scenario` tras crear el `solph.Model`.
- **Nuevo solver:** entrada en `solve/solvers.py` con el mapeo de opciones genéricas (gap, tiempo, hilos) a las opciones del solver.
