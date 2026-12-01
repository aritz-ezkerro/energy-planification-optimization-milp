# Celdas dentro del diagrama de Conexiones (zoom jerárquico)

- Fecha: 2026-12-02 · Rama: `v0.3` · Estado: borrador para aprobar
- Afecta a: ADR 0011 (vistas de celdas en Diseño). No toca `compiler/`, `solve/` ni la formulación.

## Intención y porqué

En ADR 0011 las celdas (un tipo de edificio = una entidad de Consumos) se presentan como una lista en la pestaña **Celdas**, separada del diagrama. La intención del usuario era otra: la celda es **parte del diagrama de conexiones** del paso Diseño. Tras crear y clasificar los consumos, **Conexiones** propone cuadrados de sectores/edificios y, al hacer clic dentro de uno, la vista hace zoom a su funcionamiento interior (equipos y buses de esa celda).

## Objetivos

1. El nivel superior de Conexiones es un diagrama de celdas: un cuadrado por tipo de edificio (entidad) dentro de un marco de sector, más un cuadrado **«Región / común»** (red, FV de suelo, eólica, baterías comunitarias, combustibles, red de calor).
2. Los cuadrados se conectan entre sí por los buses compartidos (red eléctrica común, red de calor común).
3. Clic (o doble clic) en un cuadrado = entrar: el lienzo muestra solo los componentes con esa `entity` y los buses; los enlaces con el exterior aparecen como **puertos en el borde** que llevan de vuelta al nivel superior.
4. Dentro de una celda se editan los bloques (formularios existentes) y se añaden equipos; todo bloque nuevo nace con su `entity`. Para «Región / común», sin `entity`.
5. La pestaña **Celdas** desaparece; sus funciones (añadir equipo, conectar red de calor, tamaños de celda) se integran en el diagrama.
6. Rastro de navegación: «Región › Doméstico › Unifamiliar», con vuelta a cada nivel.

## No objetivos / antiobjetivos

- Sin cambios en el modelo de datos, el compilador ni el optimizador; `entity` sigue siendo una etiqueta.
- Sin zoom semántico continuo en un solo lienzo (enfoque B descartado: reescribe el JS y los puertos de borde).
- Sin edición del nivel superior más allá de navegar y de conectar/desconectar la red de calor entre celdas (si hace falta, ver «A decidir por el constructor»).
- No debe romper el guardado de posiciones en `localStorage` ni los proyectos antiguos (entidades sin sector van a «Sin clasificar»).

## Restricciones

- Reglas de ARCHITECTURE: la UI solo llama a `milp_energy.api`; `viz/` son funciones puras que devuelven la `view`; sin lógica de modelado en `app/`.
- `flow_editor` (`app/components/flow_editor.{py,js,css}`) es el único lienzo; no se sustituye.
- Textos de la UI en español, identificadores y docstrings en inglés.
- `ruff`, `mypy src` y `pytest` en verde; verificación en navegador con `ui-critic` / `ui-implementer`.

## Enfoques considerados

| | Enfoque | Resultado |
|---|---|---|
| **A (elegido)** | Un nivel a la vez con el mismo lienzo: `view` distinta por nivel; navegación en Python (`session_state`); acción nueva `enter` y bloque «celda» en el JS | Reutiliza lienzo y formularios; zoom por cambio de vista (sin animación continua) |
| B | Un solo lienzo con zoom semántico real | Descartado: coste alto, puertos de borde complejos |
| C | Tarjetas de Streamlit arriba y lienzo filtrado al entrar | Descartado: el nivel superior no sería un diagrama de conexiones |

## Diseño (decidido con el usuario)

- **Nivel superior**: un bloque «celda» por entidad, agrupado en marcos de sector (doméstico, servicios, industria, transporte, sin clasificar) y el cuadrado «Región / común». Cada cuadrado muestra nombre, número de edificios y un resumen (equipos y estado: completo / con problemas). Las aristas entre cuadrados son los buses compartidos (electricidad común, red de calor).
- **Nivel celda**: `viz.diagram_view` recibe un parámetro de ámbito (`scope`: `None` = nivel superior, o clave de entidad / `COMMON`), filtra por `entity` y añade los buses externos como bloques-puerto de borde.
- **Navegación**: el nivel actual vive en `st.session_state` (solo la referencia). Acción JS `{"op": "enter", "id": cell_key}` y `{"op": "back"}`; rastro como `st.breadcrumb`-equivalente (botones o `st.pills`).
- **Edición**: el «Añadir equipo» de cada celda (`api.add_cell_block`, ya existente) y los formularios de bloque se muestran dentro del nivel celda. Resuelve el pendiente «bloques añadidos desde el lienzo sin celda».
- **Red de calor**: el formulario «Conectar a la red de calor» (`heat_network_form`) pasa al nivel superior.
- **ADR**: se actualiza ADR 0011 (o se añade un ADR nuevo) y `docs/ARCHITECTURE.md`/`DATA_SCHEMA.md` si cambia el contrato de `view`.

## Precisiones tras la revisión del constructor (decisiones del autor, a revisar)

1. **Nodos y enlaces.** Un cuadrado de celda representa los componentes con esa `entity` y sus buses propios (calor y frío, uno por entidad y vector). La electricidad es un bus común (`bus_electricidad`) sin `entity`. Un enlace entre cuadrados se deriva de los datos: dos cuadrados quedan unidos si algún componente de uno toca un bus que pertenece al otro o al común (p. ej. equipo de la celda → `bus_electricidad`; buses de calor fusionados en una red de calor → bus del grupo). No hay bloque de transferencia nuevo. Dentro de una celda, esos buses externos se dibujan como bloques-puerto de borde.
2. **Qué se edita en el nivel superior.** Solo navegar y el formulario de red de calor (conectar y desconectar celdas, como hoy). El tamaño de la celda (número de edificios, cubierta) se muestra de solo lectura y se edita en **Consumos**, no en el diagrama.
3. **Contrato de `flow_editor`.** Solo se añaden dos tipos de bloque (`cell`, `edge_port`), un marco de sector (primitiva de grupo nueva, no arrastrable) y las acciones `enter` y `back` por el mismo canal que las demás. Los cuadrados de celda se pueden mover y se guardan; la clave de `localStorage` incluye el nivel (`…/<escenario>/<nivel>`).
4. **Tipos permitidos por ámbito.** Se reutilizan las reglas de `api.add_cell_block` y `ENTITY_PRESETS`/`CELL_PRESETS`: en una celda de edificio no hay redes ni suministros de combustible; en «Región / común», todos. La paleta del lienzo se filtra igual.
5. **Estado del cuadrado.** Se calcula agrupando por `entity` los problemas que ya devuelve `api.diagram_report` (`report.blocks`), en `viz/` o en `app/`. Solo si no basta se añade una función pequeña a `api`.
6. **Entidad borrada o renombrada** mientras el usuario está dentro: la vista vuelve al nivel superior.
7. **Aceptación.** Tests pytest de `diagram_view(scope=...)` y de lo que se añada a `api`; comprobación en navegador (`ui-critic`, `ui-implementer`) para el JS. `ruff`, `mypy src` y `pytest` en verde.

## A decidir por el constructor

- Gesto exacto de entrada (clic o doble clic) y atajo de salida (Esc).
- Aspecto de los cuadrados-celda y de los puertos de borde, dentro del estilo visual actual.
- Qué hacer con las posiciones guardadas: una clave de `localStorage` por nivel.
- Si un bloque se mueve entre celdas (cambiar `entity`) desde el formulario de bloque, como hoy.
