# ADR 0011 — Niveles edificio y región, agrupados por sector

- Estado: aceptada · 2026-12-01
- Afecta a: ADR 0008 y 0009 (Consumos y Diseño); no cambia la formulación del optimizador
- Nota (2026-12-02): la vista de celdas de Diseño (pestaña «Celdas») pasa al [ADR 0012](0012-celdas-en-conexiones.md): las celdas son ahora el nivel superior del diagrama de Conexiones y la pestaña desaparece. El resto del ADR sigue vigente.
- Nota (2026-12-02): los subtipos de edificio del [ADR 0013](0013-subtipos-de-edificio.md) reutilizan el mecanismo `circuit` (un bus de calor por subtipo); en un tipo con subtipos, sus consumos de calor no admiten `circuit` propio.

## Contexto

Las soluciones se veían como un único sistema: no se sabía qué se instala en cada edificio. Se quieren dos niveles: **edificio** (equipos de poca potencia que se repiten en N edificios: caldera, bomba de calor, FV de cubierta) y **región** (aportes comunes o externos: FV en suelo, eólica, red de calor, baterías comunitarias, red y combustibles), con los edificios agrupados por sector (doméstico, servicios, industria y transporte).

## Decisión

Se elige el **enfoque A**: una red eléctrica común y cada equipo lleva la etiqueta de su celda.

| | Enfoque | Resultado |
|---|---|---|
| **A (elegido)** | Una red eléctrica común; cada componente lleva `entity` | No toca el optimizador; los excedentes de cubierta se comparten |
| B | Bus eléctrico y enlace por tipo de edificio | Descartado: componente nuevo, formulación y casos de referencia; queda como evolución |
| C | Agrupar solo en la vista | Descartado: no permite instalar por edificio |

También se descartó una celda por edificio real (datos y cálculo inabordables) y una celda solo por sector (no distingue edificios).

Decisiones concretas:

1. **Celda = entidad de Consumos.** Campos opcionales `sector`, `building_type` y `roof_area_m2` (total del tipo); `units` se presenta como «número de edificios» y solo multiplica la demanda. Sin sector, la entidad va a «Sin clasificar»; transporte no tiene tipo ni «× N».
2. **Componente con `entity`** (opcional): sin él, es común. El compilador lo ignora, viaja en `scenario.resolved.yaml`, y renombrar o borrar una entidad actualiza o borra sus equipos.
3. **Red eléctrica común** `bus_electricidad` para los consumos eléctricos nuevos; los proyectos existentes no se reagrupan. Calor y frío, un bus por entidad y vector.
4. **`circuit`** en un consumo: varios circuitos del mismo vector en un edificio (`bus_<entidad>_<vector>_<circuito>`), que `assign_ids` nunca junta.
5. **`entities.json`** en cada ejecución: copia de las entidades al ejecutar, para que los resultados no cambien si luego se editan los consumos.
6. **P-ROOF:** límite de FV de cubierta de una celda $A\rho u$ con ρ = 0,2 kWp/m² y u = 0,5; solo propone el máximo, no entra en el modelo.
7. **`REFERENCE_SECTORS`** (`workspace.py`): sector y tipo que reciben las entidades de los proyectos de referencia (`community`, `building`, `district`).
8. **`scale`** desaparece de la interfaz y deja de escribirse; el dominio lo acepta y lo ignora.
9. Vistas: celdas por sector en Diseño (sustituido por el ADR 0012: las celdas van dentro de «Conexiones»), «Soluciones por edificio» en Resultados y capacidades por celda en Comparar.

## Consecuencias

- **El autoconsumo solo se conoce para el conjunto**, no por tipo de edificio (compra, venta y autoconsumo son de la red común).
- **La media por edificio no es un tamaño comercial:** es total ÷ N de un edificio medio del tipo; no se optimizan edificios uno a uno.
- Los límites por sector (bombas de calor, biomasa) se reparten entre las celdas en proporción a su punta de calor; el total no cambia.
- Un proyecto anterior se abre y se ejecuta igual (sus entidades quedan en «Sin clasificar»).
- Una red de calor común une todos los circuitos de calor de las celdas elegidas en un solo bus. En Comparar «Por celda» las filas se identifican por el nombre de la celda: una entidad renombrada entre ejecuciones aparece en dos filas.
- Las ejecuciones de variantes y barridos conservan las entidades de su escenario base (`base:`), igual que las de variabilidad las de su origen; los casos de variabilidad de una entidad, consumo o equipo borrado se eliminan al guardar los consumos.
- Pendientes: coste y tiempo de R2 del ejemplo; `pending_moves` obsoletos tras A→B→A mientras el guardado está incompleto; faltan tests de un hermano agrupado con `split_group`; equipo común conectado al bus de una entidad borrada; los presets sin vector esperado ofrecen todos los buses; Comparar «Por celda» solo está probado con una ejecución. (Resuelto por el ADR 0012: los bloques añadidos desde el lienzo no tenían celda; ahora se etiquetan con la de su nivel.)
