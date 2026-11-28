# Plan: correcciones del flujo guiado (v0.2 → v0.3)

Estado: **aprobado e implementado** (2026-11-28). Decisiones en `docs/adr/0009-correcciones-flujo-guiado.md`.

## 0. Diagnóstico del error de los buses `bus_residencial_unifamiliar_*`

Reproducido. No es una errata: el id de la entidad se calcula **una sola vez**, al crearla, a partir del nombre que se escribe en ese momento, y no cambia al renombrarla. En el proyecto `itteb_gorbeialdea`:

- se crearon dos entidades con el nombre «Residencial unifamiliar» → ids `residencial_unifamiliar` y `residencial_unifamiliar_2`;
- después se renombraron a «Residencial» y «Servicios», pero los ids siguieron igual;
- cada consumo genera la demanda `dem_<id entidad>_<id consumo>` y su propio bus `bus_<id entidad>_<id consumo>`, así que **todos** los buses heredan `residencial_unifamiliar`, se llame como se llame el vector o la agrupación.

Se corrige con los puntos 2.1 y 2.2 (ids que siguen al nombre y un bus por entidad y vector). Habrá un test que reproduce exactamente este caso (crear, renombrar, comprobar ids de demanda, bus y columna de la serie).

## 1. Cambios generales

1.1 **Estado de los pasos abajo y plegado.** `step_banner` deja de mostrarse arriba: el aviso de «paso incompleto / falta…» pasa al final de la página (justo encima de «Anterior / Siguiente»), siempre plegado. Arriba solo queda, si procede, el aviso de que algo ha cambiado.

1.2 **Unidades no editables.** Ningún campo acepta texto con unidad («45 EUR/MWh»). Cada magnitud es un número con la unidad:
- **impuesta** (etiqueta fija, p. ej. «Precio (EUR/MWh)») cuando solo hay una razonable, o
- **elegible** en un desplegable cerrado (p. ej. kW / MW, kWh / MWh / GWh, t / kt) con conversión a unidades internas al guardar.
Afecta a Diseño (precio, factor de emisión, potencia máxima, capacidades, CAPEX/OPEX si se editan), Parámetros generales (precio del CO₂), Restricciones (presupuesto, tope de CO₂) y Ejecutar (límite de tiempo). Las series `ts:columna` se eligen en un desplegable, no se escriben. Un único componente de UI (`unit_input`) para no duplicar código.

## 2. Consumos

2.1 **Ids automáticos y no editables.** La columna `id` desaparece de la tabla. Los ids de entidad y consumo se derivan del nombre y **se recalculan al guardar** si cambia el nombre; el cambio se propaga a la demanda, su bus, la columna de la serie, el diagrama (orden, conexiones y fusiones) y `.steps.json`. Función pura `rename_ids(spec_anterior, spec_nuevo)` en `scenarios/consumptions.py` con tests.

2.2 **Un bus por entidad y vector.** Al añadir consumos, todas las demandas de la misma entidad y vector comparten un bus, p. ej. «Servicios · electricidad» (`bus_servicios_electricity`). En Diseño se siguen fusionando buses arrastrando uno sobre otro y disolviéndolos con clic derecho.

2.3 **Se elimina la «Agrupación»** de los consumos (columna, campo `group` del esquema, migración que lo descarta al leer ficheros antiguos). La unión de vectores se hace solo en Diseño.

2.4 **Guardado visible y sincronizado.** Al pulsar «Guardar entidad»:
- si cumple los requisitos, se guarda, se aplica al escenario y la entidad se marca en verde (icono y borde «Guardado · aplicado al escenario»);
- si no los cumple, no se pierde nada: se guarda el borrador, la entidad queda en ámbar con lo que falta y no se aplica al escenario;
- si hay cambios sin guardar en la tabla, la entidad lo indica («Cambios sin guardar»).
El color sale de comparar el fichero de consumos con lo aplicado al escenario, no del estado de la sesión, así que sobrevive a recargas.

2.5 **Gestión de perfiles por escenario.** En la biblioteca se puede **quitar** un perfil:
- solo si no lo usa ningún consumo guardado; si lo usa, se dice cuáles («Usado en: Servicios · acs») y el botón queda deshabilitado;
- quitar un perfil solo lo oculta **en este escenario** (y en las copias que se hagan de él después); los demás escenarios del proyecto lo siguen viendo. Se guarda en el fichero de consumos del escenario (`hidden_profiles`). Se puede volver a mostrar.

## 3. Diseño del sistema

3.1 Corregido por 2.1–2.2: los buses llevan el nombre de la entidad y el vector actuales.

3.2 **Fusión de buses**: se mantiene (arrastrar y clic derecho), con test de regresión sobre un proyecto con dos entidades renombradas.

3.3 **Especificaciones obligatorias al añadir una tecnología.** Arrastrar desde la paleta (o «Añadir» sin arrastrar) abre un diálogo con los campos obligatorios de ese tipo (tecnología del catálogo, bus/es, capacidad e inversión, precio o perfil según el tipo), con unidades según 1.2. El bloque solo se añade al diagrama al confirmar con todo válido; cancelar no deja nada.

## 4. Nuevo paso «Parámetros generales» y «Restricciones»

Orden nuevo: Inicio → Mis proyectos → Proyecto → Escenarios → **Parámetros generales** → Consumos → Diseño → **Restricciones** → Variabilidad → Ejecutar → Resultados → Comparar.

4.1 **Parámetros generales** (por escenario, antes de Consumos): lo que hoy son las secciones 1 y 2 de Restricciones — tasa de descuento, escala, horizonte (informativo), duración del proyecto (informativa, se cambia en Proyecto) y función objetivo (precio del CO₂). Completo con tasa de descuento y precio del CO₂ definidos.

4.2 **Restricciones** (después de Diseño): solo C-BUDGET, C-SS, C-CO2 y C-CO2-RED.
- Botón **«Sin restricciones»** que las desactiva todas; se muestra en rojo («Escenario sin restricciones») para que quede claro. Otro clic las vuelve a activar con los valores anteriores.
- El paso cuenta como completo si hay al menos una restricción o si se ha elegido explícitamente «Sin restricciones».
- Las opciones del solver (gap, límite de tiempo, solver, holgura) se quedan en un desplegable de este paso (no se pidió moverlas).

## 5. Ejecutar

5.1 **Validación obligatoria.** «Lanzar optimización» y «Lanzar casos» están deshabilitados hasta pulsar «Validar» con resultado válido. La validación se ata a la huella (hash) de los ficheros del escenario: si algo cambia después, vuelve a pedirse.

## 6. Migración de proyectos existentes

Al abrir un proyecto: se descarta `group`, se recalculan ids con los nombres actuales (con el mismo mecanismo de 2.1) y los escenarios con restricciones vacías se marcan como «sin restricciones». Se prueba sobre una copia de `itteb_gorbeialdea`; el original no se toca hasta que lo abras tú.

## 7. Verificación

- Tests unitarios: ids que siguen al nombre, bus por entidad y vector, migración, perfiles ocultos por escenario, validación atada a la huella, unidades.
- Tests de UI (AppTest): orden de pasos, guardado en verde/ámbar, «Sin restricciones», alta de tecnología con diálogo, lanzar deshabilitado sin validar.
- `ruff check`, `ruff format`, `mypy src`, `pytest` completos.
- Recorrido en el navegador de punta a punta con una copia de `itteb_gorbeialdea`: crear y renombrar entidades, fusionar buses, añadir una tecnología, «Sin restricciones», validar y ejecutar.

## Orden de trabajo

1. Consumos (2.1–2.5) y migración (6), porque corrigen el error grave.
2. Diseño (3.3).
3. Parámetros generales y Restricciones (4).
4. Ejecutar (5).
5. Generales (1.1, 1.2) aplicados a todas las vistas.
6. Documentación (ADR 0009) y verificación (7).
