# Subtipos de edificio dentro de un tipo (celda)

- Fecha: 2026-12-02 · Rama: `v0.3` · Estado: borrador para aprobar
- Afecta a: ADR 0011 y 0012 (celdas), Consumos, Diseño, `scenarios/consumptions.py`, `scenarios/cells.py`. **No toca `compiler/`, `solve/` ni `docs/MATH_FORMULATION.md`.**

## Intención y porqué

Una celda es un tipo de edificio con N edificios (p. ej. «Unifamiliar», N = 3.880) y una demanda de calor única. Hoy, para representar que unos edificios se calientan con gas natural y otros con propano, hay que definir a mano un consumo por circuito, sin que quede constancia de cuántos edificios hay en cada uno. El usuario quiere **agrupar subtipos dentro de un tipo**: indicar, para cada subtipo, cuántos de los N edificios lo forman, y que el optimizador decida por subtipo, sin mezclar los sistemas actuales.

## Objetivos

1. En **Consumos**, cada tipo (entidad) puede tener una lista de **subtipos**: nombre, número de edificios y sistema de calefacción existente (tecnología de caldera del catálogo, opcional). La suma de edificios de los subtipos debe ser igual a N (`units`); si no, el error es accionable y bloquea la ejecución como el resto de validaciones.
2. La **demanda de calor** del tipo (los consumos de vector calor) se reparte entre los subtipos en proporción a sus edificios: cada subtipo recibe su porción de la demanda anual, con el mismo perfil. La demanda eléctrica no se reparte (un solo consumo por tipo).
3. Cada subtipo tiene **su propio bus de calor** (circuito con el nombre del subtipo, reutilizando el mecanismo `circuit` ya existente). Así el optimizador decide por subtipo qué sustituir y una bomba de calor de un subtipo no sirve a otro.
4. Si el subtipo define un sistema existente, se **crea automáticamente su equipo existente** (caldera de la tecnología elegida) conectado al bus de calor del subtipo, con la etiqueta de la celda y del subtipo y con la potencia existente calculada a partir de la punta de calor del subtipo (se puede sobrescribir a mano).
5. Un tipo **sin subtipos** funciona exactamente igual que hoy. Los proyectos existentes no cambian.
6. **Diseño > Conexiones**: dentro de la celda, los equipos y el bus de calor de cada subtipo se muestran agrupados y rotulados con el nombre del subtipo; los resultados por celda siguen siendo por tipo, con detalle por subtipo (capacidades por subtipo).
7. Los límites de inversión de un subtipo salen de su propia demanda: el equipo de calor que se añade al bus de un subtipo nace con un máximo por defecto igual a la punta de calor del subtipo (editable). No se escala nada automáticamente; el límite natural lo da que cada subtipo tiene su bus y su demanda.

## No objetivos / antiobjetivos

- Sin subtipos que difieran en la demanda por edificio (se queda para una ampliación).
- Sin cambios en la formulación MILP, el compilador ni el solver; la UI y los datos preparan buses, demandas y equipos existentes que el optimizador ya sabe resolver.
- Un edificio no puede pertenecer a dos subtipos; no hay subtipos anidados.
- No se debe romper el guardado de escenarios existentes (`schema_version`), ni cambiar los ids de demandas y buses de proyectos sin subtipos.

## Restricciones

- Reglas de ARCHITECTURE: la UI solo llama a `milp_energy.api`; `viz/` puro; `compiler/` es el único que importa solph y no se toca.
- Ids de consumos derivados de los nombres, un bus por entidad y vector (ADR 0008/0009); el circuito del subtipo usa la clave de `circuit_key`.
- Validación obligatoria antes de ejecutar (errores acumulados, accionables: entidad, campo, valor esperado).
- Unidades internas (MW, MWh, EUR); `ruff`, `mypy src` y `pytest` en verde; textos de UI en español, código y docstrings en inglés; ADR nuevo en `docs/adr/`.

## Enfoques considerados

| | Enfoque | Resultado |
|---|---|---|
| **A (elegido)** | Subtipo con su propio bus de calor y porción de demanda; equipo existente por subtipo | Sin tocar el compilador; separa los sistemas; límite de edificios por subtipo |
| B | Cada subtipo como una celda más unida por un campo de grupo | Descartado: el nivel superior se llena de cuadrados; no es «agrupar dentro de un tipo» |
| C | Subtipos solo como etiquetas con un único bus de calor por tipo | Descartado: no evita la mezcla ni permite exigir el límite de edificios |

## Decisiones del autor (a revisar)

1. Los subtipos se guardan en `Entity.subtypes: list[Subtype]` en el fichero de consumos; `Subtype` = `id`, `name`, `units`, `heating` (tecnología de caldera del catálogo, opcional) y `existing_power` (opcional, para sobrescribir el cálculo).
2. Solo los consumos de vector calor (`heat_lt`) se reparten; electricidad y frío no.
3. El equipo existente automático lleva `entity` y un campo nuevo `subtype`; el compilador lo ignora (como `entity`) y viaja en `scenario.resolved.yaml`.
4. La potencia existente por defecto es la punta horaria del calor del subtipo (perfil × energía anual × edificios del subtipo) con un margen del 0 % (sin sobredimensionar); se puede sobrescribir.
5. La suma de edificios de los subtipos debe ser exactamente N; si hay subtipos, `units` sigue siendo el total.
6. Borrar o renombrar un subtipo actualiza o borra su bus, su demanda y su equipo existente automático; los equipos añadidos a mano a su bus se conservan y quedan avisados.

## A decidir por el constructor

- Estructura exacta de ids de buses/demandas de subtipo (con `circuit_key`) y del equipo automático.
- Cómo se presenta el editor de subtipos en Consumos (tabla editable).
- Cómo agrupar visualmente los subtipos en el nivel celda (bloque agrupador o etiquetas).
- Migración: un tipo con circuitos definidos a mano en `circuit` sigue funcionando; no se convierte automáticamente.

## Precisiones tras la revisión del constructor (decisiones del autor, a revisar)

1. **Límites de inversión (objetivo 7).** No hay escalado automático: el máximo nuevo de un equipo de calor añadido al bus de un subtipo nace igual a la punta de calor del subtipo, y el usuario lo edita. Los bloques manuales conservan el máximo que tengan.
2. **Sincronía del equipo existente.** `existing_power = None` significa automático: se recalcula cada vez que se guardan los consumos (cambian perfil, energía, edificios). Un valor fija el override. El equipo existente automático es un bloque gestionado (como las demandas gestionadas): su capacidad y su conexión al bus del subtipo se editan en Consumos, y Diseño los muestra bloqueados («se edita en Consumos»).
3. **Consumos de calor con `circuit` propio en un tipo con subtipos.** Es un error de validación accionable («quita el circuito del consumo X: con subtipos el circuito lo fija el subtipo»). Cada consumo de calor (calefacción, ACS...) se reparte en una demanda por subtipo con id `<id del consumo>_<id del subtipo>`; los ids de proyectos sin subtipos no cambian.
4. **Combustible del equipo automático.** El equipo existente se conecta al bus de combustible único que exista para su vector (p. ej. `bus_gas_natural`); si no existe o hay varios, el bloque queda como borrador con el problema visible en el informe del diagrama (que bloquea la ejecución), y el usuario añade el suministro en Comunes. Las tecnologías admitidas son las de categoría `boiler` del catálogo.
5. **Resultados por subtipo.** No hay formato nuevo de ejecución: el detalle por subtipo se obtiene al mostrar, agrupando los componentes con la etiqueta `subtype` del `scenario.resolved.yaml`. Las ejecuciones antiguas no la tienen y se ven solo por tipo.
6. **Esquema.** `Entity.subtypes` es opcional y se valida en modo estricto al cargar; no se sube `schema_version`. La etiqueta `subtype` de componente se declara junto a `entity` en `domain/` (cambio mínimo, ignorado por el compilador).
7. **Borrar o renombrar.** `Subtype.id` es estable y se deriva del nombre con `unique_slug` como el de las entidades (el renombrado conserva el id mediante `assign_ids`/`Renames`). Si se borra un subtipo, su bus, demanda y equipo automático se eliminan y los equipos manuales que colgaban de su bus quedan como borrador con el problema visible.
