# ADR 0013 — Subtipos de edificio dentro de un tipo

- Estado: aceptada · 2026-12-02
- Afecta a: ADR 0011 (celdas y circuitos) y ADR 0012 (celdas en Conexiones); no cambia la formulación del optimizador, `compiler/`, `solve/` ni `docs/MATH_FORMULATION.md`
- Spec y plan: `docs/superpowers/specs/2026-12-02-subtipos-de-edificio-design.md`, `docs/superpowers/plans/2026-12-02-subtipos-de-edificio.md`

## Contexto

Una celda es un tipo de edificio con N edificios (p. ej. «Unifamiliar», N = 3.880) y una demanda de calor única. Para representar que unos edificios se calientan con gas natural y otros con gasóleo había que escribir a mano un consumo por circuito (`circuit`, ADR 0011), sin constancia de cuántos edificios hay en cada uno. Se quiere agrupar **subtipos dentro de un tipo**: para cada subtipo, cuántos de los N edificios lo forman y su sistema de calefacción existente, y que el optimizador decida por subtipo sin mezclar los sistemas actuales.

## Decisión

Se elige el **enfoque A**: cada subtipo tiene su propio bus de calor y su porción de la demanda, y un equipo existente propio. El compilador no cambia: la UI y los datos preparan buses, demandas y equipos que el optimizador ya sabe resolver.

| | Enfoque | Resultado |
|---|---|---|
| **A (elegido)** | Subtipo con bus de calor propio, porción de demanda y caldera existente por subtipo | Sin tocar el compilador; separa los sistemas; el límite de edificios lo da la demanda de cada subtipo |
| B | Cada subtipo como una celda más, unida a las otras por un campo de grupo | Descartado: el nivel superior de Conexiones se llena de cuadrados y no es «agrupar dentro de un tipo» |
| C | Subtipos solo como etiquetas, con un único bus de calor por tipo | Descartado: no evita que una bomba de calor de un subtipo sirva a otro ni limita por edificios |

Decisiones concretas:

1. **Modelo.** `Entity.subtypes: list[Subtype]` (opcional) en el fichero de consumos; `Subtype` = `id` (derivado del nombre con `unique_slug`, se conserva al renombrar mediante `assign_ids`/`Renames`), `name`, `units` (≥ 1), `heating` (tecnología de categoría `boiler` del catálogo, opcional), `fuel_bus` (opcional) y `existing_power` (opcional; vacío = automática). Validación acumulada y accionable: la suma de `units` de los subtipos es exactamente `Entity.units`; nombres no vacíos y distintos también como circuito; un tipo de transporte no admite subtipos; un consumo de calor con `circuit` propio en un tipo con subtipos es un error («con subtipos el circuito lo fija el subtipo»). No se sube `schema_version`.
2. **Reparto (`consumptions.flatten`).** Solo los consumos de vector `heat_lt` se reparten: cada uno pasa a uno por subtipo con id `<id del consumo>_<id del subtipo>` (acortado con hash si pasa de 64 caracteres), el mismo perfil, circuito = nombre del subtipo y energía anual escalada por `units_subtipo / units`, de modo que la suma de las demandas de los subtipos es la del tipo, hora a hora. Electricidad y frío no se reparten. Un tipo **sin subtipos** da exactamente los mismos ids de demandas, buses y series que antes (test de regresión).
3. **Vista única de lectura.** El fichero guarda la especificación con subtipos (lo que edita Consumos); todo lo que construye demandas, series, buses y celdas lee la vista aplanada (`workspace.load_effective_consumptions` = `flatten(load_consumptions(...))`). El bus de calor de un subtipo es el del circuito con su nombre: `bus_<entidad>_heat_lt_<slug(subtipo)>`.
4. **Combustible (`Subtype.fuel_bus`).** El catálogo no declara el vector del combustible de cada caldera, así que el subtipo elige el bus del combustible entre los buses alimentados por un bloque `commodity` (`api.subtype_options`); la UI lo propone y lo preselecciona si solo hay uno. Esto sustituye la conexión automática al «bus de combustible único» de la spec. En la tabla, una fila nueva propone ese bus (valor por defecto de la columna «Combustible»). Sin `fuel_bus`, o si el bus ya no existe, la caldera queda como borrador con el problema visible en el informe del diagrama (que bloquea la ejecución), nunca con una excepción.
5. **Calderas existentes gestionadas** (`scenarios/subtypes.py::sync_existing_equipment`, llamada por `workspace.save_consumptions` con la especificación sin aplanar). Cada subtipo con `heating` tiene un bloque `boiler` `caldera_<entidad>_<subtipo>` con `entity` y `subtype`, salida al bus de calor del subtipo, entrada en `fuel_bus` y `capacity: {existing: <x> MW}`. Con `existing_power` vacío, $x$ es la punta horaria de calor del subtipo (`peak_heat_mw`: $\max_t \sum_c A_c\,N_s\,p_{c,t}/\Delta t$, sin margen; 0 sin energía) y se recalcula en cada guardado. Los ids van en `Diagram.managed_equipment` (fichero del diagrama, clave `equipment`); Diseño los muestra bloqueados: sin formulario, sin borrar y sin cambiar sus conexiones («se edita en Consumos»). Borrar el subtipo o quitar su `heating` borra la caldera, sus casos de variabilidad y, si nadie más lo usa, su bus de calor; un bloque manual con el mismo id nunca se sobrescribe (la caldera toma `<id>_2`).
6. **Equipos nuevos en un subtipo.** «Añadir equipo» de la celda y el alta desde el lienzo ofrecen «Subtipo» cuando la celda los tiene (`api.add_cell_block(..., subtype_id=...)`): el bloque lleva la etiqueta `subtype`, su puerto de calor va al bus del subtipo y un productor de calor nace invertible con un **máximo igual a la punta de calor del subtipo** (editable). Nada se escala automáticamente.
7. **Etiqueta `subtype` y resultados.** `subtype` es una etiqueta de componente junto a `entity` en `domain/components.py`; el compilador la ignora y viaja en `scenario.resolved.yaml`. Diseño y Resultados agrupan los equipos de una celda por (equipo, subtipo): una línea por subtipo («Caldera de gas · Gasóleo») con la media por edificio sobre los edificios del subtipo. No hay formato nuevo de ejecución: `entities.json` guarda `subtypes = [{id, name, units}]` y las ejecuciones antiguas, sin la etiqueta, se ven solo por tipo.
8. **Consumos.** Un interruptor «Dividir en subtipos» por tipo de edificio (no en transporte) abre una tabla editable: nombre, calefacción existente, combustible, edificios y potencia existente opcional con unidad elegida; bajo la tabla se indica si los subtipos suman N.

## Consecuencias

- El optimizador decide por subtipo qué sustituir: una bomba de calor añadida a un subtipo solo abastece su bus (los buses de dos subtipos no están unidos). Lo comprueba `tests/integration/test_subtypes_end_to_end.py` (48 h, 10 edificios 6/4, todas las V-*).
- No hay cambios en la formulación, el compilador ni el formato de ejecución. Los proyectos sin subtipos, y los que tienen circuitos escritos a mano, se abren y se ejecutan igual.
- Para quien lee los consumos, la regla es una: la vista aplanada. Leen la especificación con subtipos el editor de Consumos, la sincronía de calderas, la copia `entities.json` y las funciones de celdas de `api` que necesitan los subtipos (`design_cells`, `cell_port_options`, `add_cell_block`, `update_cell_block`), que la aplanan dentro para buses y demandas.
- Renombrar un subtipo lleva consigo la etiqueta `subtype` de sus equipos (`Renames.subtypes` en `cells.retag_blocks`); cambiar el subtipo de un equipo en el panel lateral de Diseño mueve su puerto de calor al bus del nuevo subtipo (`api.update_cell_block`).
- Solo las calderas gestionadas tienen fijas sus conexiones en Diseño (`fixed` en la vista del lienzo); las demandas generadas siguen sin poder borrarse allí pero se pueden reconectar, como antes de los subtipos.

## Pendientes

- **Subtipos con demanda propia por edificio:** hoy todos comparten la demanda por edificio del tipo; queda para una ampliación.
- **Gorbeialdea:** solo el escenario «actual» usa subtipos (desde 2026-12-04, generado por `examples/gorbeialdea/build_project.py`); un proyecto con circuitos escritos a mano no se migra automáticamente.
- `consumption_table` (tabla de consumos del escenario) no tiene filas por subtipo.
- **Renombrar un subtipo** (o su tipo) cambia el id de su caldera gestionada: sus casos de variabilidad se pierden en lugar de renombrarse.
- **Activar «Dividir en subtipos» en una celda ya diseñada** deja sus equipos de todo el tipo en el bus anterior (Consumos avisa de que hay que reconectarlos al bus de cada subtipo en Diseño); desactivarlo deja buses y etiquetas `subtype` huérfanos. Además, añadir subtipos descarta sin aviso los casos de variabilidad de componentes de las demandas de calor que se reparten.
- Apagar «Dividir en subtipos» y guardar borra los subtipos y sus calderas gestionadas; Consumos lo avisa bajo el interruptor, pero no pide confirmación.
- La garantía de «un tipo sin subtipos da los mismos ids» descansa en un test de regresión (`test_spec_without_subtypes_produces_same_ids_as_before`); cualquier cambio en `flatten` o en los ids de circuito debe mantenerlo.
- Las demandas gestionadas siguen mostrando «Guardar bloque» en el panel lateral de Diseño; un puerto de calor dejado en «Conectar después» al añadir a un subtipo se conecta igualmente al bus del subtipo.
- Los cambios del lienzo (bloqueo de conexiones de las calderas gestionadas en `flow_editor.js`, bandera `fixed`) no tienen tests automáticos. Verificado en Chrome sin interfaz sobre la app (2026-12-04, copia de Gorbeialdea): tabla de subtipos y bloqueo por suma de edificios, calderas gestionadas sin puertos ni borrado, demandas con puerto, alta de equipo en un subtipo con máximo igual a la punta, cambio de subtipo desde el panel lateral y ejecución del escenario. Sin probar: gestos de arrastre sobre el lienzo.
- Para activar subtipos en un tipo cuyos consumos de calor tienen `circuit` hay que quitar antes esos circuitos. Gorbeialdea «actual» ya usa subtipos, con los edificios repartidos en proporción al consumo de cada combustible (SUPUESTO provisional).
- Al cambiar un equipo de subtipo conserva el máximo con el que nació: no se recalcula con la punta del nuevo.
