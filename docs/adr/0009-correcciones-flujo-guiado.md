# ADR 0009 — Correcciones del flujo guiado: ids automáticos, buses por entidad y vector, Parámetros generales

- Estado: aceptada · 2026-11-28
- Sustituye en parte a: ADR 0008 (puntos 4, 5 y 8: orden de los pasos, buses de los consumos, agrupaciones y formularios)

## Contexto

Al usar la v0.2 con un proyecto real (`itteb_gorbeialdea`) aparecieron estos problemas:

- **Error grave en Diseño:** todos los buses se llamaban `bus_residencial_unifamiliar_*`, con independencia del vector y de la agrupación. La causa: el id de una entidad se calculaba una sola vez, al crearla, con el nombre escrito entonces. Se crearon dos entidades «Residencial unifamiliar» (`residencial_unifamiliar`, `residencial_unifamiliar_2`) y después se renombraron a «Residencial» y «Servicios», pero los ids de sus demandas y buses seguían siendo los primeros.
- La «agrupación» de Consumos (texto libre) duplicaba la agrupación de vectores de Diseño y no tenía efecto en el modelo.
- Se podían escribir unidades a mano («45 EUR/MWh»), con errores de tecleo que solo se veían al validar.
- Una tecnología se añadía al diagrama vacía y había que configurarla después.
- Los parámetros del escenario y la función objetivo estaban mezclados con las restricciones, después del diseño.
- Las restricciones vacías no se distinguían de «no he decidido todavía».
- Se podía lanzar una optimización sin validar los datos.
- El estado «paso incompleto» ocupaba la parte de arriba de cada página antes de que el usuario la explorase.

## Decisión

1. **Ids que siguen a los nombres.** Los ids de entidades y consumos no se escriben ni se ven: se derivan del nombre al guardar (`consumptions.assign_ids`). Un cambio de nombre se lleva a todo lo que los usa (`Renames`): bloques de demanda y su columna de serie, buses, conexiones y fusiones del diagrama (`diagram.rename_ids`) y casos de variabilidad. La identidad de cada fila durante la edición la da el id anterior, oculto en la tabla.
2. **Un bus por entidad y vector.** Las demandas de una misma entidad y vector comparten el bus `bus_<entidad>_<vector>`, que se muestra como «Servicios · electricidad» (`diagram.labels`). Fusionar buses de distintas entidades (arrastrar uno sobre otro) y disolver grupos sigue igual que en ADR 0008. Un consumo nuevo de una entidad cuyo bus ya está dentro de un grupo se conecta al grupo.
3. **Sin «agrupación» en Consumos.** El campo `group` desaparece del esquema de consumos; los ficheros antiguos se leen ignorándolo.
4. **Migración al abrir un proyecto** (`api.migrate_project`): si un escenario tiene `group`, ids que ya no coinciden con los nombres o buses del esquema anterior (uno por consumo), sus consumos se guardan de nuevo con el mecanismo del punto 1. Los buses antiguos de una misma entidad y vector se unen en uno, también dentro de las fusiones existentes. Es idempotente: si no hay nada que cambiar, no escribe.
5. **Guardado visible en Consumos.** Cada entidad se muestra en verde («guardado y aplicado») cuando sus consumos están completos y aplicados al escenario, y en ámbar si está incompleta o tiene cambios sin guardar. El estado sale de los ficheros (`workspace.entity_states`), no de la sesión. Un guardado incompleto conserva los datos, pero no los aplica al escenario.
6. **Perfiles por escenario.** «Quitar» un perfil solo lo oculta en ese escenario (`hidden_profiles` del fichero de consumos), y las copias posteriores del escenario lo heredan. No se puede quitar un perfil que usa un consumo guardado: se dice cuál. La biblioteca del proyecto no se toca.
7. **Nuevo paso «Parámetros generales»**, entre Escenarios y Consumos: tasa de descuento, escala, horizonte (informativo), duración del proyecto (informativa) y función objetivo (precio del CO₂). Está completo cuando el escenario fija explícitamente `discount_rate` y `co2_price`. Como va antes de Consumos, se puede guardar con el sistema todavía vacío (`save_scenario_raw(allow_empty_system=True)`).
8. **Restricciones con decisión explícita.** El paso solo contiene C-BUDGET, C-SS, C-CO2 y C-CO2-RED, más las opciones del solver. Está completo con al menos una restricción o con «Sin restricciones», que se elige en «¿Limitar la solución?» y se señala con un aviso informativo (antes, un botón en rojo). Esa elección vacía las restricciones del YAML del escenario (que sigue siendo lo único que lee el solver) y guarda las anteriores en `project.yaml` (`ScenarioMeta.unconstrained`, `saved_constraints`) para restaurarlas al deshacerla. No cambia la formulación.
9. **Especificaciones al añadir una tecnología.** Arrastrar desde la paleta (o «Añadir» sin arrastrar) abre un diálogo. El bloque solo llega al diagrama cuando tiene sus especificaciones: tecnología del catálogo, capacidad existente o inversión con máximo, precio y factor de emisión en suministros, perfil en renovables, y pasa el esquema. Las conexiones se pueden indicar en el diálogo o después.
10. **Unidades nunca escritas.** Toda magnitud es un número con una unidad impuesta (en la etiqueta) o elegida de una lista cerrada (`app/quantity.py`, un único widget). Se aplica a Diseño, al catálogo del proyecto, a Parámetros generales, a Restricciones y a variantes y barridos. En variantes y barridos la unidad es la que usa el campo en el escenario base (`api.path_unit`). Los valores se siguen guardando como `"<número> <unidad>"`, sin conversión en la UI.
11. **Validación obligatoria antes de ejecutar.** «Ejecutar» valida el escenario automáticamente al entrar y cada vez que cambia la huella de las entradas (`api.scenario_fingerprint`: escenario, series, consumos, diagrama, variabilidad, `project.yaml`, catálogo); el resultado se guarda en caché por huella, no en la sesión, así que sobrevive a una recarga. «Lanzar optimización» es la única acción principal y queda deshabilitado mientras la validación tenga errores. (Revisión 2026-11-29: antes había un botón «Validar» explícito cuyo resultado se perdía al recargar la página.)
12. **Estado del paso abajo y plegado.** Arriba de cada página solo aparece un aviso si el paso dejó de estar completo porque cambió una entrada. Lo que falta se muestra al final, plegado, junto a «Anterior / Siguiente» (`ui_state.step_status`).

## Consecuencias

- Los ids de demandas, buses y columnas cambian una vez al abrir los proyectos existentes. Las ejecuciones antiguas conservan su `scenario.resolved.yaml`, así que se pueden seguir consultando.
- Los escenarios sin `co2_price` explícito quedan con «Parámetros generales» incompleto hasta guardarlo, y los que no tienen restricciones quedan con «Restricciones» pendiente hasta fijar una o elegir «Sin restricciones».
- Ni la formulación, ni el compilador ni el solver cambian.

## Alternativas descartadas

- **Ids fijos tras la creación** (solo se muestran nombres): evita propagar renombrados, pero los ficheros, el YAML avanzado y los resultados seguirían mostrando nombres que ya no corresponden.
- **Un único bus por vector para todo el escenario:** une a la fuerza entidades que el usuario quiere separar; con buses por entidad la unión es una decisión explícita en Diseño.
- **Un campo `unconstrained` en el esquema del escenario:** obligaría a tocar el dominio y el compilador para algo que es una decisión del asistente.
