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
| `workspace` | `io`, `scenarios`, `jobs`, `domain`, `defaults`, `errors` (ficheros del proyecto, ADR 0008) | `compiler`, `solve`, `results`, `viz`, streamlit, oemof |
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
  project.yaml               # esquema 2: nombre, descripción, duración (lifetime), escenario actual, escenarios
  scenarios/
    <id>.yaml                # escenario (esquema 1): entrada del solver y de la CLI
    consumptions/<id>.yaml   # entidades, consumos y perfiles ocultos (DATA_SCHEMA §2.0.1)
    diagrams/<id>.yaml       # orden, borradores, fusiones de vectores, demandas generadas y nombres de buses (§2.1)
    variability/<id>.yaml    # casos de variabilidad (§3.1)
    variability/<id>/<caso>.yaml   # escenarios resueltos de los casos (se reescriben al ejecutar)
    variants/…, sweeps/…     # variantes y barridos por ruta (avanzado)
  timeseries/
    <id>.parquet (+ .meta.yaml)    # series del escenario: suministro + demandas generadas
    profiles.parquet               # biblioteca de perfiles normalizados del proyecto
    variability/<id>/<caso>.parquet  # series escaladas de un caso
  catalog.yaml               # copia editable del catálogo (opcional)
  results/<run_id>/          # ver DATA_SCHEMA.md §6
  runs.sqlite
  .steps.json                # huellas de los pasos completos de la UI (no versionado)
src/milp_energy/catalog/data/technologies.yaml  # catálogo por defecto ("catalog: default")
```

Los YAML y las series se pueden versionar con git; `results/` y `runs.sqlite` no. La lógica de estos ficheros (crear, duplicar, eliminar, migrar, consumos, perfiles, variabilidad y ejecuciones por escenario) está en `milp_energy/workspace.py`, que la UI usa a través de `api` (ADR 0008). `workspace` puede importar `io`, `scenarios`, `jobs` (registro), `domain` y `defaults`; nunca `compiler`, `solve` ni oemof.

## 5. UI Streamlit (`app/`)

Asistente por etapas (ADR 0008, corregido en ADR 0009): **Inicio → Mis proyectos → Proyecto → Escenarios → Parámetros generales → Consumos → Diseño del sistema → Restricciones → Variabilidad → Ejecutar → Resultados → Comparar escenarios**. Cada paso se desbloquea cuando está hecho el que necesita (`api.STEP_REQUIRES`). Arriba de cada página solo aparece un aviso si el paso dejó de estar completo por un cambio; lo que falta va abajo, plegado (`ui_state.step_status`). Ninguna unidad se escribe a mano: un número y una unidad impuesta o elegida de una lista (`app/quantity.py`).

1. **Inicio** (`views/inicio.py`): símbolo de la marca, nombre y versión como texto (`api.app_version()`, de `pyproject.toml`) y el botón «Empezar» como única acción. Sin barra lateral.
2. **Mis proyectos:** abrir un proyecto (lista con fecha de modificación), crear uno nuevo (con su «Escenario actual») o copiar uno de referencia (plantillas o proyectos existentes, `api.create_from_reference`; nunca se modifica el original).
3. **Proyecto:** nombre, descripción y duración (años), comunes a todos los escenarios. Completo con nombre y duración.
4. **Escenarios:** tarjetas con el escenario actual marcado; crear (desde cero o duplicando), editar título y descripción, marcar como actual, elegir el escenario de trabajo y eliminar (el actual no se puede eliminar mientras haya otros).
5. **Parámetros generales** (`views/parametros.py`): tasa de descuento, horizonte y duración (informativos) y función objetivo (precio del CO₂). Completo cuando el escenario fija `discount_rate` y `co2_price`; se puede guardar con el sistema aún vacío.
6. **Consumos:** entidades desplegables agrupadas por sector (Doméstico, Servicios, Industria, Transporte y «Sin clasificar»), cada una con sector, tipo de edificio, número de edificios y cubierta (m², total del tipo; en transporte no hay ni tipo ni cubierta ni número que editar: una entidad nueva queda en 1 y un multiplicador ya existente se conserva y se indica; la entidad nueva se crea ya con su sector, tipo y número), una tabla editable de consumos (nombre, vector, consumo anual por edificio con unidad elegida, perfil y circuito opcional; sin id ni agrupación), el interruptor «Dividir en subtipos» con su tabla (nombre, calefacción existente, combustible, edificios y potencia existente opcional; ADR 0013) y, al eliminar una entidad, la lista de sus equipos (`api.entity_blocks`); además, los perfiles del escenario (gráfico diario, importación CSV/Excel con normalización, quitar y volver a mostrar solo en este escenario). «Guardar entidad» aplica los consumos al escenario (`api.apply_consumptions`): ids desde los nombres, series horarias y demandas del diagrama. Cada entidad se ve en verde si está guardada y aplicada y en ámbar si está incompleta o tiene cambios sin guardar (`api.entity_states`).
7. **Diseño del sistema:** el editor de diagrama de ADR 0007 sin las demandas en la paleta (vienen de Consumos y están bloqueadas), con fusión de buses de un mismo vector (arrastrar un bus sobre otro; clic derecho para disolver; también sin arrastrar) y las pestañas «Series de suministro» y «Catálogo de tecnologías» (las antiguas secciones de Entradas), y al final «YAML (avanzado)» plegado. Los bloques se muestran por su nombre, nunca por su id (`viz.block_label`), y eliminar uno (botón, × o Supr) pide confirmación. Añadir una tecnología abre un diálogo con sus especificaciones (y, si se quiere, sus conexiones): solo llega al diagrama cuando están completas.
8. **Restricciones:** solo C-BUDGET, C-SS, C-CO2 y C-CO2-RED, más las opciones del solver. Completo con al menos una restricción o con «Sin restricciones», elegida en «¿Limitar la solución?» (`api.set_unconstrained`). Los errores de validación que no son de este paso se listan con un enlace a «Diseño del sistema».
9. **Variabilidad:** casos de un parámetro × porcentaje (opcional); variantes y barridos por ruta como opción avanzada.
10. **Ejecutar:** valida y lanza el escenario de trabajo y sus casos de variabilidad en la cola de `jobs`; en curso con el fondo de la marca (y una barra de progreso si se lanzó un lote de varias ejecuciones), log y cancelación, historial del escenario y aviso comprensible si es infactible. Los datos se validan solos al entrar y cada vez que cambia su huella (`api.scenario_fingerprint`, en caché); «Lanzar optimización» es la única acción principal y está deshabilitada si la validación tiene errores. El aviso de infactibilidad distingue si se reintentó con holguras (`solver.slack.auto_retry`) y enlaza con Restricciones › Opciones del solver.
11. **Resultados:** «Resultados del escenario» (cabecera «escenario · proyecto», cinco tarjetas —coste anual, autoconsumo, autosuficiencia, parte renovable K-REN y emisiones—, paneles «Capacidad instalada» y «Mix de suministro» (`api.run_overview`, `results/overview.py`; HTML en `app/results_dashboard.py`) y, debajo, más indicadores y el detalle: despacho, costes, Sankey, capacidades, almacenamiento, holguras y descargas; `app/run_view.py`) y, si hay casos ejecutados, «Resultados de variabilidad» (tabla con las diferencias frente al resultado base y detalle de cada caso).
12. **Comparar escenarios** (del proyecto): por defecto la última ejecución válida de cada escenario, con el escenario actual como referencia de K-ABAT; solo ejecuciones completadas y válidas.

Implementación:
- `app/streamlit_app.py` registra las vistas con `st.navigation(position="hidden")` y dibuja la barra lateral con `ui_state.sidebar`: proyecto, selector del escenario de trabajo, pasos agrupados (proyecto, escenario, análisis) con su estado, «Último guardado» (`api.save_status`) y «Cerrar proyecto». Cambiar de escenario o cerrar el proyecto pide confirmación, porque lo no guardado de la página se pierde.
- Las vistas están en `app/views/`, no en `app/pages/`: con una carpeta `pages/`, Streamlit ejecuta directamente `pages/<x>.py` al recargar `/<x>` y se salta la navegación.
- `st.session_state` solo guarda ids (carpeta del proyecto, id del escenario, run_id). El proyecto y el escenario se copian en la URL (`?proyecto=<carpeta>&escenario=<id>`, `ui_state.sync_url`) para recuperarlos al recargar.
- **Pasos:** `api.step_states(proyecto, escenario)` calcula cada paso desde los ficheros (`pendiente | incompleto | completo | opcional`), lo que falta, si está desbloqueado y qué fichero cambió desde la última vez que estuvo completo (`.steps.json`, por escenario en los pasos de escenario). Cada vista llama a `ui_state.page_header` (título = nombre del paso, «Paso N de 10» y migas de pan) antes de `ui_state.require_step`, que en un paso bloqueado enlaza con el primer paso sin completar y dice qué le falta, y termina con `ui_state.nav_footer` («Anterior» / «Siguiente», deshabilitado y con el motivo si el paso no está hecho).
- **Diagrama:** `scenarios/diagram.py` (puro) convierte escenario ↔ diagrama, aplica ediciones (`add_block`, `connect`, `disconnect`, `move_block`, `update_block`, `delete_block`, `merge_buses`, `split_group`, `merge_by_carrier`) y valida en vivo. El componente `app/components/flow_editor` emite además `merge` y `split`.
- **Consumos y variabilidad:** `scenarios/consumptions.py` y `scenarios/variability.py` (puros); su E/S en `workspace.py`.
- **Subtipos de edificio (v0.3, ADR 0013):** el fichero de consumos guarda la especificación con `Entity.subtypes`, pero **la única vista de lectura** para demandas, series, buses, diagrama y celdas es la aplanada, `consumptions.flatten` (vía `workspace.load_effective_consumptions`): cada consumo de calor de un tipo con subtipos pasa a uno por subtipo, con circuito = nombre del subtipo, así que el compilador no cambia. Leen la especificación sin aplanar el editor de Consumos, la sincronía de equipos, `entity_snapshot` (`entities.json`) y las funciones de celdas de `api` que necesitan los subtipos (`design_cells`, `cell_port_options`, `add_cell_block`, `update_cell_block`), que la aplanan dentro (`scenarios/cells.py`) para buses y demandas. `scenarios/subtypes.py` (puro) calcula la punta de calor de un subtipo y sincroniza el **equipo gestionado**: `workspace.save_consumptions`, tras `sync_diagram`, llama a `sync_existing_equipment`, que crea o recalcula la caldera existente de cada subtipo con `heating` y borra las de subtipos borrados; sus ids van en `Diagram.managed_equipment`. `Diagram.is_managed` (demanda o equipo gestionado) bloquea en Diseño la edición y el borrado; las conexiones solo se bloquean para el equipo gestionado (una demanda generada se puede reconectar, como antes de los subtipos). Al renombrar un subtipo, `cells.retag_blocks` actualiza la etiqueta `subtype` de sus equipos; al cambiar el subtipo de un equipo en el panel lateral, `api.update_cell_block` lleva su puerto de calor al bus del nuevo subtipo (`cells.move_to_subtype`). `api.subtype_options` da a Consumos las calderas del catálogo y los buses de combustible (vacíos si el catálogo o el diagrama no se pueden leer); `api.apply_consumptions_checked` distingue una especificación rechazada antes de escribir nada de una escrita pero no aplicada; `api.add_cell_block(..., subtype_id=...)` añade un equipo a un subtipo.
- **Niveles edificio y región (v0.3, ADR 0011):** `scenarios/cells.py` (puro) agrupa los equipos etiquetados con `entity` por celda (tipo de edificio) y sector, más la zona «Comunes y externos»; `results/cells.py` aplica el mismo modelo a las capacidades de una ejecución y a la tabla entre ejecuciones (con la copia `entities.json`); `app/cells_view.py` dibuja las celdas en Resultados («Soluciones por edificio»). En Diseño las celdas son el nivel superior del diagrama de Conexiones (ADR 0012; la pestaña «Celdas» ya no existe): `scenarios/cells.py` aporta `block_owners`, `CellLink` y `cell_links`, `api.cell_owners` y `api.cell_links` los exponen, y `app/design_scope.py` reúne las reglas puras de la navegación (sin estado: `app/views/diseno.py` guarda en `session_state` la clave de la celda abierta). En Diseño, una etiqueta `entity` que no nombra ninguna entidad es común (`build_cells(unknown_tags_common=True)`, igual que `block_owners`); un grupo de vectores pertenece a la única entidad cuyos consumos lo tocan. Comparar escenarios muestra las capacidades por celda y escenario.
- `app/sections/series.py` y `app/sections/catalog.py` son las antiguas páginas de Entradas como funciones `render(project)`; `app/derived_ui.py`, las pestañas de variantes y barridos.
- Las figuras salen de `viz/` (paleta validada, claro u oscuro según `st.context.theme`). `viz/diagram.py::diagram_view` marca los grupos (`group`, `members`) y bloquea las demandas generadas y las calderas gestionadas de los subtipos (`locked`: sin borrar); las calderas gestionadas además tienen fijas sus conexiones (`fixed`), que el lienzo no deja crear ni quitar; en el nivel celda, un equipo con etiqueta `subtype` lleva `subtype: {id, name}` y su nombre al final del subtítulo (`subtype_names`).
- **Contrato de la `view` del lienzo por niveles (ADR 0012):** `viz.cells_view` (nivel superior) y `viz.diagram_view(scope=..., owners=..., allowed_presets=..., cell_names=...)` (nivel celda) devuelven la misma estructura con un campo `level`: `"top"` en el nivel superior, `"cell:<clave>"` dentro de una celda (el prefijo evita confundir una entidad con id `top` con el nivel superior) y ausente en el diagrama plano. Además de los bloques habituales, `cell` (cuadrado de una celda, colocado en la columna de su sector; su `subtitle` termina en el estado, que también va en `status_text`: «completa» o «N problemas») y `port` (puerto de borde hacia otra celda, uno por celda de fuera y vector, `port:<celda>:<vector>`, con la etiqueta «→ <nombre de la celda> · <vector>»; `cell_names` da los nombres y, si falta, se usa la clave, salvo «Comunes y externos»; los enlaces que quedan iguales se dibujan una vez y dos opuestos pasan a uno `bidirectional`) solo navegan. Los enlaces entre celdas de `cells_view` llevan `"undirected": true` (y `bidirectional`): son buses compartidos, no flujos, y se dibujan sin flechas, del lado que mira a la otra celda y separados unos 6 px cuando unen el mismo par; los problemas de cada celda van prefijados con el nombre visible del bloque (`labels`, de `block_label`), y en el nivel superior el lienzo dibuja cada sector como un recuadro discontinuo alrededor de las tarjetas de su columna, con el nombre del sector (`columns[].label`) como título; el recuadro va detrás de enlaces y tarjetas, no recibe el puntero y crece hasta abarcar sus tarjetas si se arrastra una fuera. En el nivel superior, Diseño muestra bajo el lienzo una tabla de celdas (celda, edificios, equipos, estado) y un selector con «Abrir», que entra en la celda igual que el clic. Al pulsar un bloque de navegación, el componente emite `{"op": "enter", "id": ...}`; emite `{"op": "back"}` para volver al nivel superior, y nunca los conecta, fusiona ni borra. Las posiciones se guardan en `localStorage` por nivel (`<clave>/<nivel>`).
- `tests/unit/test_architecture.py` comprueba que `app/` solo importa `milp_energy.api` y `milp_energy.viz`.

### Identidad visual

Los recursos gráficos están en `app/assets/branding/` y se usan sin modificar. `app/branding.py` es el único sitio que conoce sus rutas (`pathlib`, relativas a `app/`) y los colores de la marca (azul marino `#163247`, turquesa `#16A085`, blanco `#FFFFFF`); las vistas piden el logo con `branding.symbol(fondo)`.

| Fichero | Uso |
|---|---|
| `milp-energy-symbol.png` | Símbolo principal (color, fondo transparente): pantalla de Inicio y barra lateral con el tema claro (`symbol("light")`). |
| `milp-energy-symbol-white.png` | Versión blanca (fondo transparente): Inicio y barra lateral con el tema oscuro (`symbol("dark")`). |
| `milp-energy-symbol-black.png` | Versión negra sobre blanco, sin transparencia: impresión y documentos monocromos (`symbol("monochrome")`); no se usa en la interfaz. |
| `milp-energy-fondo.png` | Fondo con símbolo y nombre: espera mientras hay ejecuciones en curso en «Ejecutar» (`branding.BACKGROUND`). No se usa en Inicio, que debe ser sobria y sin degradados. |
| `favicon.png` | Icono de la pestaña (`branding.page_icon()`): el símbolo principal reducido a 128 × 128 px con Pillow (LANCZOS), mismo diseño. |

El nombre y la versión nunca forman parte de una imagen: se escriben como texto. Las versiones negra y de fondo se recibieron en WebP y se guardaron como PNG sin pérdida (píxeles idénticos). Para regenerar el favicon tras cambiar el símbolo: `uv run python -c "from PIL import Image; Image.open('app/assets/branding/milp-energy-symbol.png').resize((128, 128), Image.Resampling.LANCZOS).save('app/assets/branding/favicon.png', optimize=True)"`.

**Tema** (`.streamlit/config.toml`, razones en `docs/design/rediseno-ui/02-direccion-arte.md`): neutros derivados del azul marino en claro y oscuro, tipografía y radios propios. Las acciones (botones primarios, enlaces) usan `#0E7C66`, que con texto blanco da un contraste de 5,1:1; el turquesa de marca `#16A085` (3,3:1) queda como color gráfico.

**Estilo común** (`app/style.py`): una única hoja de estilos (tarjetas, cabeceras, marca en la barra lateral), la explicación de cada paso en «Cómo funciona», las ayudas gráficas del lienzo y los estados vacíos con ilustración (`app/assets/illustrations/`, variante clara y oscura). Usa claves `st-key-*` y algunos `data-testid` internos de Streamlit, que conviene revisar al actualizarlo.

## 6. Puntos de extensión

- **Nuevo tipo de componente:** modelo en `domain/components.py` + *builder* `_<tipo>` en `compiler/build.py` registrado en `_BUILDERS` + entrada en `MATH_FORMULATION.md` + caso de referencia. Ver la skill `add-component-type`.
- **Nueva restricción global:** función en `compiler/build.py` (como `_add_co2_cap`) que recibe el `CompiledModel` y se llama desde `compile_scenario` tras crear el `solph.Model`.
- **Nuevo solver:** entrada en `solve/solvers.py` con el mapeo de opciones genéricas (gap, tiempo, hilos) a las opciones del solver.
