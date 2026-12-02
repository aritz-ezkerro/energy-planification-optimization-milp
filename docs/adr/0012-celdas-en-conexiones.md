# ADR 0012 — Celdas dentro del diagrama de Conexiones (zoom jerárquico)

- Estado: aceptada · 2026-12-02
- Afecta a: ADR 0011 (la vista de celdas de Diseño pasa a este ADR) y ADR 0010 (lienzo); no cambia la formulación del optimizador ni `compiler/`
- Spec y plan: `docs/superpowers/specs/2026-12-02-celdas-en-conexiones-design.md`, `docs/superpowers/plans/2026-12-02-celdas-en-conexiones.md`

## Contexto

El ADR 0011 presentaba las celdas (un tipo de edificio = una entidad de Consumos) como una lista en una pestaña «Celdas» de Diseño, separada del diagrama de «Conexiones». La intención era otra: la celda es parte del diagrama. Tras clasificar los consumos, Conexiones debe proponer un cuadrado por celda y, al entrar en uno, mostrar su funcionamiento interior.

## Decisión

Se elige el **enfoque A**: zoom jerárquico dentro de Conexiones, un nivel a la vez sobre el mismo lienzo (`flow_editor`), con una `view` distinta por nivel y navegación en Python.

| | Enfoque | Resultado |
|---|---|---|
| **A (elegido)** | Un nivel a la vez; `view` distinta por nivel; acciones `enter` y `back` | Reutiliza lienzo y formularios; el zoom es un cambio de vista, sin animación continua |
| B | Un solo lienzo con zoom semántico continuo | Descartado: reescribe el JS y los puertos de borde |
| C | Tarjetas de Streamlit y lienzo filtrado al entrar | Descartado: el nivel superior no sería un diagrama de conexiones |

Decisiones concretas:

1. **Nivel superior** (`viz.cells_view`): un bloque `cell` por entidad y un cuadrado «Comunes y externos» (equipos sin `entity`: red, FV de suelo, eólica, baterías comunitarias, combustibles, red de calor). Los **sectores son columnas** del diseño automático (doméstico, servicios, industria, transporte, sin clasificar), no marcos que agrupan: se descartó la primitiva de marco por coste en el JS. Cada cuadrado muestra nombre, número de edificios, número de equipos y estado (sin problemas / con problemas, agrupando por celda lo que devuelve `api.diagram_report`).
2. **Nivel celda** (`viz.diagram_view(scope=<clave de celda>, owners=..., allowed_presets=...)`): dibuja solo los bloques de esa celda y convierte cada enlace con el exterior en un bloque `port` de borde (`port:<celda de fuera>:<vector>`, ver la decisión 6), que al pulsarlo lleva a la otra celda. `allowed_presets` filtra la paleta: en una celda de edificio no hay redes ni suministros; en «Comunes y externos», todos.
3. **Enlaces entre celdas derivados de los datos** (`scenarios.cells.cell_links`, `api.cell_links`): dos celdas quedan unidas por un vector si algún componente de una toca un bus que pertenece a la otra o al común (`block_owners`, `api.cell_owners`). Un enlace por pareja y vector. No hay bloque de transferencia nuevo ni cambio de modelo: `entity` sigue siendo una etiqueta.
4. **Contrato del lienzo:** la `view` lleva `level` (`"top"` en el nivel superior, `"cell:<clave>"` dentro de una celda, o ausente/`null` en el diagrama plano; el prefijo evita que una entidad con id `top` se tome por el nivel superior); los bloques `cell` y `port` solo navegan (acción `enter`) y no se conectan, fusionan ni borran a mano; la acción `back` vuelve al nivel superior. Las posiciones se guardan en `localStorage` por nivel (`<clave>/<nivel>`), con las del diagrama plano como respaldo al entrar por primera vez.
5. **Edición:** dentro de la celda se usan los formularios de bloque existentes y «Añadir equipo» (`api.add_cell_block`), que etiqueta el bloque nuevo con la `entity` de la celda; en «Comunes y externos» no lleva `entity`. El formulario de red de calor está en el nivel superior. El tamaño de la celda (edificios, cubierta) es de solo lectura en el diagrama y se edita en Consumos.
6. **Correcciones tras la revisión de interfaz (2026-12-02):**
   - Los **enlaces entre celdas no son flujos** sino buses compartidos: en `cells_view` cada enlace lleva `undirected` (y `bidirectional`) y el lienzo lo dibuja sin flechas.
   - En el nivel celda hay **un puerto por celda de fuera y vector** (`port:<celda>:<vector>`), con la etiqueta «→ <nombre de la celda> · <vector>» y el nombre de la celda en el subtítulo (`diagram_view(cell_names=...)`); antes había un puerto por bloque de fuera, con ids técnicos visibles (43 píldoras en «Comunes y externos»). Los enlaces que quedan iguales al fusionar se dibujan una vez. Los ids técnicos no se muestran nunca.
   - **Alternativa al ratón** en el nivel superior: bajo el lienzo, una tabla de celdas (celda, edificios, equipos, estado) y un selector con «Abrir», que entra por el mismo camino que la acción `enter` (`go_to`).
   - El **estado de la celda se escribe** en su subtítulo («· completa» o «· N problemas») y en `status_text`. El lienzo lo muestra en una línea propia con un icono que cambia de forma, no solo de color (✓ en un círculo si está completa, ! en un cuadrado si tiene problemas), y una celda con problemas lleva borde discontinuo. Los problemas de la ayuda emergente se nombran con el nombre visible del bloque (`cells_view(labels=...)`), nunca con su id.
   - **Legibilidad del nivel superior (2026-12-02):** los enlaces `undirected` salen del lado de cada celda que mira a la otra, sin flechas, repartidos a lo largo del lado según dónde está la otra celda; los vectores que unen el mismo par se separan unos 6 px para que se vea cada color. Cada sector se dibuja como un **recuadro discontinuo** de esquinas redondeadas alrededor de las tarjetas de su columna (también «Comunes y externos»), con el nombre del sector (`columns[].label`) como título en su borde superior; va detrás de enlaces y tarjetas, sigue al zoom, no recibe el puntero y, si se arrastra una tarjeta fuera, crece hasta abarcar todas las suyas (una tarjeta nunca cambia de sector al moverla). «Ajustar a la vista» incluye los recuadros y el diseño automático deja más hueco entre columnas en el nivel superior para que no se solapen. La ayuda del lienzo dice «Clic en una celda para entrar».
   - **Recuadros de sector (2026-12-02):** sustituye, en lo visual, la simplificación del plan «columnas en lugar de marcos»; el modelo de datos sigue usando columnas (`columns`, `block.column`), sin primitiva de marco.
7. **La pestaña «Celdas» desaparece;** Diseño queda con Conexiones, Series y Catálogo. `app/cells_view.py` se conserva porque Resultados («Soluciones por edificio») lo usa. `app/design_scope.py` reúne las reglas puras del ámbito y la navegación (sin Streamlit ni estado); `app/views/diseno.py` guarda en `session_state[SCOPE_KEY]` solo la clave de la celda (`None` = nivel superior); si la entidad se borra o renombra estando dentro, se vuelve al nivel superior.
8. **Correcciones de la revisión final (2026-12-02):**
   - **Pertenencia de los grupos de vectores:** un bus agrupado pertenece, como cualquier bus, a la única entidad cuyos consumos lo tocan; solo es común si lo tocan varias o ninguna. Así, fusionar dos circuitos de calor de una misma celda (o una «red de calor» que solo reúne buses de una entidad) deja el grupo dentro de la celda.
   - **Etiquetas `entity` desconocidas:** en Diseño un equipo cuya etiqueta no nombra ninguna entidad es común tanto para `block_owners` como para las celdas (`api.design_cells` usa `build_cells(unknown_tags_common=True)`), sin tarjeta «Sin clasificar» vacía. Resultados conserva la tarjeta propia de esas etiquetas.
   - Cada acción manual (botones «Añadir», «Fusionar», «Disolver») lleva un nonce nuevo en cada clic, para que repetir la misma acción no se tome por una repetición.
   - Dentro de una celda, el resumen de problemas cuenta solo los de sus bloques («Celda completa» / «Celda incompleta»); los problemas generales del diagrama y los de bloques sin dueño van a «Comunes y externos».

## Consecuencias

- Los bloques añadidos desde el lienzo ya tienen celda: queda resuelto el pendiente del ADR 0011.
- No hay cambios en el dominio, el compilador ni los resultados; los proyectos anteriores se abren igual (sus entidades quedan en «Sin clasificar»).
- Los sectores son columnas en el modelo y recuadros discontinuos en el lienzo (dibujados a partir de las tarjetas de cada columna, no como objeto propio).
- El JS del lienzo no tiene tests automáticos: se verifica en navegador.

## Pendientes

- **«Fusionar todos los buses de un vector»** solo existe ya en el diagrama plano de respaldo: no hay vía en los niveles jerárquicos para fusionar entre celdas vectores que no sean calor (la red de calor sí se conecta desde el nivel superior).
- En proyectos con **una sola entidad**, el bus eléctrico común pertenece a esa entidad (`block_owners`) y la red genera un enlace entidad → común; decidir si debe tratarse como común.
- El lienzo (cuadrados, puertos, enlaces, recuadros de sector) se verificó en Chrome sin interfaz sobre una página estática. Falta comprobar en un navegador real el flujo de Streamlit: navegación entre niveles, foco para Esc tras el rerun, primera entrada en una celda y diálogos.
- Gesto exacto de entrada (clic o doble clic) y atajo de salida (Esc), a confirmar con el uso.
- **Conectar un equipo existente a un bus de otra celda:** el puerto solo navega; no hay gesto para enlazar un bloque de la celda con un bus de fuera sin pasar por el diagrama plano.
- **Nivel superior ilegible en pantallas estrechas:** las columnas por sector no caben y las tarjetas se solapan; la tabla de celdas sirve de alternativa mientras tanto.
- Quedan los pendientes del ADR 0011 que no dependen de este cambio (R2, `pending_moves`, `split_group`, bus de una entidad borrada, presets sin vector, Comparar «Por celda»).
