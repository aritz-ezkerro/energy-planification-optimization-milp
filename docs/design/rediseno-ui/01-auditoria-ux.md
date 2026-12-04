# Auditoría UX/UI de `milp_energy` (Agente 1)

## 0. Alcance y método
- App real (Streamlit 1.67) en el puerto 8502, desde una **copia** de `app/` y de `projects/gorbeialdea` en el scratchpad, con Edge headless. El 8501 estaba ocupado y no se tocó. Servidor parado, `git status` limpio, sin solver.
- Visto: las 12 pantallas en claro 1366 px, una celda de Diseño, Series, Catálogo, Despacho y Sankey; móvil 375 px y oscuro en pantallas clave.
- **Solo por código o sin verificar:** diálogos, guardado, errores de formulario, proyecto vacío, espera de ejecución, Variabilidad con casos y pérdida de datos al navegar.

**Resumen:** el flujo guiado, las migas, el estado de pasos y las tarjetas de Resultados y Comparar son una buena base. Lo que más daño hace: (1) Resultados y Consumos muestran información ilegible o engañosa (ids en gráficos, «gas natural» que es gasóleo y gasolina, punto decimal ambiguo); (2) jerarquía plana, con párrafos largos antes de la tarea y lo principal enterrado en páginas de hasta 5500 px; (3) patrones inconsistentes de guardar, borrar y botón primario.

**Veredicto: USABLE CON CAMBIOS** (los bloqueantes B1–B4 antes de dárselo a usuarios).

## 1. Deconstrucción
Veredictos: M = mantener, MV = mover, FU = fusionar, E = eliminar.

### Comunes
| Componente | ¿Por qué está / qué resuelve? | V |
|---|---|---|
| Logo en barra lateral | Identidad. Se ve de unos 24 px, ilegible | M, mayor |
| Enlace «Mis proyectos» | Cambiar de proyecto | FU con nombre de proyecto y «Cerrar» |
| Nombre de proyecto | Contexto | FU |
| Selector «Escenario de trabajo» | Saber y cambiar qué se edita | M (confirmar solo si hay riesgo) |
| Grupos y pasos con icono | Mapa y progreso | M; añadir número y estado distinguible |
| «Último guardado» | Confianza. Es por proyecto, no dice si ESTA página está guardada | M, secundario |
| «Cerrar proyecto» | Salir. Compite como botón grande y duplica «Mis proyectos» | FU |
| Migas «proyecto › escenario › Paso n de 10» | Orientación; repite la barra lateral (útil en móvil) | M |
| Subtítulo e intro bajo el H1 | Explicar el paso. Doble texto, se lee una vez | FU en una línea más ayuda plegada |
| Aviso de cambios (`step_banner`) | Invalida un paso | M |
| `step_status` al pie | Qué falta | M cuando falta algo; E «Paso completo.» (redundante) |
| «Anterior» / «Siguiente: X» | Avance guiado y motivo de bloqueo | M |

### Por pantalla
| Pantalla · componente | ¿Por qué / qué resuelve? | V |
|---|---|---|
| Inicio: símbolo, nombre, versión, texto, «Empezar» | Portada con una sola acción; un clic extra por sesión | M (ARCHITECTURE §5) |
| Mis proyectos: aviso «Proyecto abierto» | Contexto | FU como insignia en su tarjeta |
| Pestañas Abrir / Crear / Referencia | Tres vías de entrada; sin proyectos abre en una pestaña vacía | M; por defecto «Crear» si no hay |
| Tarjeta de proyecto y «Abrir» | Reconocer y entrar | M; «Abrir» primario si es la única |
| Proyecto: intro con icono | Alcance común | E (repite el subtítulo) |
| Formulario nombre, descripción, duración | Datos globales | M |
| «Dónde se guarda» | Soporte avanzado | M plegado |
| Escenarios: tarjetas | Elegir, comparar estado | M compactas |
| «En edición» y marco turquesa | Escenario activo | M (no depende solo del color) |
| Expander «Editar, duplicar o eliminar» a lo ancho | Gestión; pesa más que «Trabajar» | MV a `st.popover` de menú en la cabecera de la tarjeta |
| «Nuevo escenario» | Crear | MV arriba |
| Parámetros: tasa, precio CO₂, Guardar | Economía | M |
| «Horizonte de operación» deshabilitado | Informar; parece un campo roto | E como input, dejar texto |
| Duración (texto) | Heredada | M con enlace |
| Numeración «1.», «2.» | Orden; choca con «Paso 3 de 10» | E |
| Consumos: totales por vector | Control de coherencia | M, corregir etiqueta (B2) |
| Entidades por sector (expanders) | Editar sin abrumar | M; título de una frase a columnas |
| Formulario y tabla de consumos, subtipos | Entrada de datos | M; Descripción y Circuito a avanzado |
| «Guardar entidad» / «Eliminar entidad» | Persistir / borrar; mismo peso | M; separar Eliminar |
| «Nueva entidad» siempre abierta | Alta; está al final | MV a botón arriba con diálogo |
| Perfiles (ver, importar, quitados) | Biblioteca; secundario y ocupa un tercio | MV a pestaña «Perfiles» |
| Diseño: subtítulo, intro y caption (3 bloques) | Enseñar gestos; empujan el lienzo | FU en «Cómo se usa» (popover) |
| Pestañas Conexiones / Series / Catálogo | Datos de suministro junto al diseño | M (ADR 0008); marcar Series y Catálogo como «del proyecto» |
| Lienzo de celdas | Vista región (ADR 0012) | M |
| Tabla de celdas, selector «Celda» y «Abrir» | Alternativa accesible; duplica el lienzo | FU: selector arriba, tabla plegada |
| Mensaje «Diagrama completo» | Validación | M compacto, encima del lienzo |
| «Red de calor común» | Fusión entre celdas | M |
| «YAML (avanzado)», fuera de las pestañas | Escape experto; aparece bajo Series y Catálogo | MV dentro de Conexiones |
| Celda: Volver, miga, paleta, píldoras | Navegar y añadir | M |
| «Añadir equipo» (expander), paleta, «Editar sin arrastrar > Añadir» | Tres formas de añadir | FU en dos: paleta y un botón |
| Tabla resumen de celda | Magnitudes | M, corregir B4 |
| «Bloque seleccionado» y su formulario | Editar; queda bajo todo | MV junto al lienzo |
| Series: vista y gráficos | Revisar precios y perfiles | M |
| Series: «Asignar series a un escenario» | Cambia cualquier escenario desde el paso de otro | MV / acotar al activo |
| Catálogo: tabla, copia, edición, YAML | Costes tecnológicos | M; E columna Id |
| Restricciones: radio, aviso azul | Decisión explícita (ADR 0009) | M radio; E aviso (repite la opción) |
| Campos C-BUDGET, C-SS, C-CO2, reducción | Límites | M; E códigos de la etiqueta; ocultar si «Sin restricciones» |
| Opciones del solver | Avanzado | M plegado, separado de restricciones |
| Variabilidad: alta, lista, avanzado | Sensibilidad opcional | M |
| Ejecutar: validación, «Lanzar» | Puerta de calidad y acción principal | M; FU título «Escenario X» |
| Casos de variabilidad vacíos, «Avanzado», «En curso» vacío | Estado | E cuando no hay contenido |
| Fondo de marca, log, cancelar | Espera | M; log plegado |
| Historial y «Ver resultados» | Trazabilidad | M; menos columnas |
| Resultados: cabecera, selector, estado | Qué ejecución se ve | M |
| 5 tarjetas, capacidad, mix | Respuesta principal | M, no romper |
| «Soluciones por edificio» (13 tablas) | Detalle por tipo | MV a pestaña |
| «Más indicadores» (7 métricas) | KPIs secundarios | MV junto al resumen |
| Detalle (7 pestañas) | Análisis | M; Holguras solo si hay |
| Comparar: multiselector, referencia, KPIs | Comparación | M |
| Tabla Detalle, solver, CSV, gráficos | Cifras y exportación | M; gráficos antes de la tabla, E filas «Escenario/Variante» vacías |

## 2. Fricción

### BLOQUEANTE (resultado erróneo o pérdida de datos)
- **B1. Ids internos y gráficos ilegibles en Resultados.** Leyenda `red_compra`, `dem_comercio_electricidad`; título «Despacho del bus «bus_electricidad»»; Sankey con unos 80 nodos superpuestos, `(natural_gas)`, `(heat_lt)`. `run_view.py:150-158` y `233-243` no pasan `names`; `viz/figures.py:145`, `viz/sankey.py:40`. Nielsen 2 y 8; regla de ids. Esfuerzo M.
- **B2. «Total gas natural 153 982 MWh/a» es exactamente la suma de Transporte** (93 608 + 60 374: gasóleo y gasolina). Gasóleo, GLP y leña usan el vector `natural_gas`, también en la leyenda del lienzo. `consumos.py:596-603`. El «Mix de suministro» sí separa: 90,2 GWh de gas. Lleva a conclusiones falsas. Nielsen 2. Mínimo: «combustibles»; correcto: vectores propios (src y ADR). M/L.
- **B3. Separador decimal ambiguo.** Las tablas editables muestran «3.219», «5.915 MWh», «2.203 MW» (punto decimal), que en español se lee como miles; el resto usa coma. `consumos.py:475-479` (`%.3f`), `320-325` (`%g`). Riesgo de error x1000. El soporte de coma en `st.data_editor` es limitado: probar `format="localized"`; si no, unidad adaptativa y aviso. S/M.
- **B4. Dos «Media por edificio» distintas.** Caldera de gas unifamiliar: 4,0 kW en Diseño (divide por los 556 del subtipo) y 0,6 kW en Resultados (por los 3880). `cells_view.py:38-45` frente a `55-72`. S/M (puede tocar src).
- **B5 (inferido, verificar). Cambios de Consumos se pierden al navegar** por barra lateral o «Siguiente»: Streamlit descarta el estado de widgets no renderizados y «Siguiente» mira solo ficheros (`ui_state.py:312-354`, `411`; `consumos.py:353-375`). Solo se confirma al cambiar de escenario o cerrar. Nielsen 5. M.

### IMPORTANTE
- **I1. Jerarquía en Resultados** (`run_view.py:95-141`): el Detalle empieza hacia los 4500 px; «Más indicadores» queda tras 13 tablas llenas de «Nuevo 0,0 kW». Ley de proximidad, Nielsen 8.
- **I2. Texto antes de la tarea.** `diseno.py:149-154` + `1088-1093` + `1021-1032`; `consumos.py:54-61` (incluye una fórmula). En 375 px el párrafo llena la primera pantalla. Carga cognitiva.
- **I3. Varios primarios por pantalla:** «Guardar»/«Lanzar»/«Añadir caso» y «Siguiente» en turquesa lleno a la vez. «Guardar» está siempre activo aunque no haya cambios y no hay estado guardado/pendiente fuera de Consumos. Von Restorff, Nielsen 1.
- **I4. Estado de pasos indistinguible:** `check_circle` y `check_circle_outline` se ven iguales (`ui_state.py:29-34`); Variabilidad vacía parece completa. Con todo completo, 10 iconos idénticos no informan. WCAG 1.1.1.
- **I5. Borrado inconsistente:** diálogo (entidad, bloque), casilla más botón (`escenarios.py:93-109`, `catalog.py:202-216`, `derived_ui.py:178-190`; en los dos últimos, clic sin casilla no hace nada) y **sin confirmación** en casos (`variabilidad.py:76-78`). Nielsen 4 y 5.
- **I6. Contraste:** blanco sobre `#16A085` da unos 3,3:1 (AA pide 4,5) en botones y chips; turquesa como texto de pestaña activa, igual. Captions grises en torno a 3,5:1 (estimado) con información esencial. En oscuro la barra «Existente» (35 % turquesa) apenas se ve (`results_dashboard.py:64`). WCAG 1.4.3 y 1.4.11.
- **I7. Lienzo ilegible:** región al 48 % (texto de unos 5 px) en escritorio y 16 % en móvil, con mucho vacío vertical; bordes de sector solapados; en celda, 46 %, nombres truncados («Caldera existente · Unifamiliar · Gas…») y puertos «→ Comunes y…». Base 11-12 px (`flow_editor.css:31`). WCAG 1.4.4.
- **I8. Jerga, ids e inglés:** «(C-BUDGET)», «(C-SS)», «(C-CO2)»; «P-ANN-PRJ», «K-ABAT»; columna «Id» en Catálogo y campo «Id» obligatorio (`catalog.py:148, 178, 226`); perfiles `unifamiliar_calefaccion`; filas «Escenario: actual, r1» en Comparar (`comparar.py:157`); series `price_import`, `ts:columna`; «.parquet», «LCOE», «solver», «Gap MIP».
- **I9. Cifras que no cuadran:** historial «Coste objetivo 59943300» (sin separadores) frente a «Coste anual 60,1 M€/a»; inicio en ISO UTC `2026-12-01T22:34:00+00:00` (`ejecutar.py:260-262`); `run_label` usa la misma marca (`resultados.py:89-90`). Nielsen 2.
- **I10. Terminología de escenario:** «Escenario actual (actual)», «Escenario actual · actual», «Escenario actual · referencia» y «En edición» / «Escenario de trabajo» para lo mismo (`ui_state.py:299, 473`; `escenarios.py:58-59`).
- **I11. Restricciones mezcla modelos de guardado:** el radio escribe al instante (`restricciones.py:89-91`), el resto pide «Guardar»; con «Sin restricciones» los campos siguen activos.
- **I12. Formulario de bloque lejos del clic** (`diseno.py:1065-1081`): tras seleccionar en el lienzo, aparece debajo de resumen, tabla y expanders. Ley de Fitts, Nielsen 1.
- **I13. Comparar:** etiquetas del gráfico coste-emisiones cortadas y solapadas; tabla Detalle con scroll horizontal; en móvil solo se ve un escenario y la columna de KPI no queda fija.

### MENOR
- M1. Gráfico de perfil sin título ni unidades, azul ajeno a la marca; «Suma: 1.000000 · máximo horario: 4.97e-04» (`consumos.py:636-648`).
- M2. «Primer día de la semana mostrada» 1–359 en vez de fecha.
- M3. Guardar metadatos de escenario no confirma (`escenarios.py:75-79`).
- M4. Confirmación al cambiar de escenario aunque no haya nada pendiente (`ui_state.py:449-463`).
- M5. Entidades de transporte con «0 equipos · Completa».
- M6. El lienzo usa Segoe UI; el resto, la fuente de Streamlit.
- M7. «Identificador de la ejecución» como ayuda (`resultados.py:106`).

**No romper:** ningún campo de unidad libre en formularios principales; bloqueo con motivo y enlace; escenario en URL; estado icono+texto en Consumos; tarjetas de KPI adaptables; alternativa sin arrastrar; nombres visibles en el lienzo.

## 3. Propuesta funcional
P0 = antes de usuarios; P1 = siguiente; P2 = pulido.

| ID | Acción | P | src / ADR |
|---|---|---|---|
| F-01 | Nombres visibles en despacho, Sankey, costes, holguras y leyendas; vectores en español | P0 | `viz/` (añadir `names`) |
| F-02 | Sankey agregado por defecto (por vector y sector), con filtro «Ver una celda» | P0 | `viz/` o `api` |
| F-03 | Vectores de combustible veraces (mínimo «Combustibles») | P0 | sí; ADR si hay vectores nuevos (CLAUDE.md: «no añadir vectores» sin pedirlo) |
| F-04 | Formato numérico español único (tablas, historial, fechas locales) | P0 | no; límite del data_editor |
| F-05 | Unificar «media por edificio» o renombrar «Media por edificio del subtipo» | P0 | posible |
| F-06 | Proteger cambios pendientes: banner fijo arriba «Cambios sin guardar en X · Guardar», deshabilitar «Siguiente» e interceptar navegación con botones. `st.page_link` no se puede interceptar: habría que usar botones con `on_click`; solo ids en `session_state` | P0 | no |
| F-07 | Un primario por pantalla: «Guardar» primario solo si hay cambios; entonces «Siguiente» secundario. En `st.form` no se detectan cambios: requiere sacar los widgets del formulario | P1 | no |
| F-08 | Cabecera compacta: H1 más una línea; explicación en popover «Cómo funciona» | P1 | no |
| F-09 | Resultados en pestañas: Resumen (tarjetas, capacidad, mix, indicadores) · Por edificio · Operación (despacho, almacenamiento, flujos) · Costes y capacidades · Descargas. «Por edificio» como una sola tabla con filtro de sector; ocultar columnas a cero | P1 | no; actualizar ARCHITECTURE §5.11 |
| F-10 | Diseño: estado y selector de celda sobre el lienzo; en celda, columnas lienzo 2/3 e inspector 1/3 (o inspector bajo el lienzo, preferible con la paleta actual); tabla plegada; YAML dentro de Conexiones; un solo «Añadir equipo» | P1 | no (ADR 0012 intacto) |
| F-11 | Lienzo: ajustar al contenido, altura según nodos, zoom mínimo legible, nombres a dos líneas y tooltip; en móvil mostrar la lista en vez del lienzo | P1 | componente JS/CSS |
| F-12 | Consumos: pestañas «Entidades» / «Perfiles»; «Nueva entidad» arriba; lista compacta con filtro por sector; Eliminar separado; perfiles con nombre legible | P1 | etiquetas de perfil pueden tocar src |
| F-13 | Borrado único con `st.dialog` (qué se borra, consecuencias) | P1 | no |
| F-14 | Estados: completo `check_circle` relleno, opcional vacío `remove_circle_outline` con «(opcional)», falta `error`; número de paso en barra; «Comparar» sin «Paso 10 de 10» | P1 | no; ajustar ARCHITECTURE §5 |
| F-15 | Terminología: «Escenario actual» solo como nombre; insignia «Referencia»; «En edición» para el activo | P1 | no |
| F-16 | Contraste: botón con turquesa oscuro (`#0E7C66`, unos 5:1) o texto navy; subir opacidad de captions | P1 | cambia el uso del color de marca: documentar |
| F-17 | Quitar códigos e ids de etiquetas (a la ayuda); Catálogo sin Id, derivado del nombre | P1 | id derivado: posible `api` |
| F-18 | Restricciones: ocultar campos con «Sin restricciones»; una restricción por fila con interruptor; solver en bloque aparte | P2 | no |
| F-19 | Ejecutar: ocultar secciones vacías; tarjeta única «Estado + Lanzar»; historial con fecha, tipo, estado, coste y mensaje | P2 | no |
| F-20 | Comparar: gráficos antes de la tabla, etiquetas con leyenda, primera columna fija, sin «Paso completo» | P2 | `viz/`, HTML propio |
| F-21 | Series y Catálogo: aviso «Afecta al proyecto»; asignar solo al escenario activo | P2 | no |

Ideas con mayor retorno (impacto/esfuerzo): «Ver resultados» automático al terminar una ejecución correcta (S); resumen previo al lanzamiento con totales y restricciones (M); enlace desde cada problema de validación al paso y bloque (M).

## 4. Arquitectura propuesta

```
Inicio -> Mis proyectos -> [Proyecto abierto]
Barra lateral:
  Logo
  Proyecto: <nombre>   [menú: Mis proyectos · Cerrar]
  Escenario en edición [selector]
  PROYECTO    1 Proyecto · 2 Escenarios
  ESCENARIO   Datos:    3 Parámetros · 4 Consumos [Entidades | Perfiles]
              Sistema:  5 Diseño [Conexiones(Región -> Celda) | Series | Catálogo] · 6 Restricciones · 7 Variabilidad (opc.)
              Cálculo:  8 Ejecutar · 9 Resultados
  ANÁLISIS    Comparar escenarios
  Último guardado
```
Se mantiene el orden de ADR 0008; los subgrupos son solo visuales.

**Plantilla común:** migas · H1 y ayuda · una línea · avisos (cambios, sin guardar) · contenido principal · avanzado plegado · pie (falta N | Anterior … Siguiente).

| Pantalla | Layout |
|---|---|
| Inicio | Sin cambios |
| Mis proyectos | H1; rejilla de tarjetas de proyecto; pestañas Crear y Referencia |
| Proyecto | Formulario estrecho (unos 640 px); «Dónde se guarda» plegado |
| Escenarios | H1 + «Nuevo escenario»; fila por escenario: título, insignias, última ejecución, «Trabajar», menú |
| Parámetros | Dos campos en una fila; texto de horizonte y duración; Guardar |
| Consumos | Pestañas; totales; filtro y «Añadir entidad»; lista; editor desplegado |
| Diseño (región) | Pestañas; barra con estado y «Ir a celda»; lienzo ajustado; tabla y red de calor plegadas |
| Diseño (celda) | Volver y miga; paleta; lienzo; inspector del bloque; resumen |
| Restricciones | Radio; filas de límite; solver plegado; Guardar |
| Variabilidad | Alta en una fila; tabla de casos; avanzado |
| Ejecutar | Tarjeta validación + Lanzar; en curso (si hay); casos (si hay); historial |
| Resultados | Cabecera; selector de ejecución; pestañas de F-09 |
| Comparar | Selectores; matriz de KPI; gráficos; detalle plegable y CSV |

## 5. Referencia de la interfaz original

**Marca** (`app/branding.py`): navy `#163247`, turquesa `#16A085`, blanco. Sin degradados ni animaciones.

**Tema** (`.streamlit/config.toml`): `primaryColor #16A085`; enlaces claro `#0E7C66`, oscuro `#48C9B0`; `toolbarMode=minimal`; claro y oscuro. Fondos observados (aprox., por defecto): claro blanco, barra lateral `#F9F8F6`; oscuro `#181614`, barra `#21201C`. Tipografía Source Sans de Streamlit; layout `wide` con columna de unos 900 px a 1366; barra de 300 px; radios de unos 8 px.

**Lienzo** (`app/components/flow_editor.{py,js,css}`): tinta `#163247` / `#F0EFEC`, fondo `#F7F9FB` / `#121316` con puntos, bloques `#FFFFFF` / `#1F2126`, selección `#2A78D6` / `#5AA0F0`, ok `#17773F` / `#5CC98A`, error `#B23C0B` / `#F5A06A`. Vectores por forma y color: electricidad círculo azul, calor cuadrado naranja, gas triángulo ámbar. Controles de zoom, «Ajustar a la vista», «Reorganizar», paleta de píldoras con icono, recuadros discontinuos por sector.

**Colores de fuentes de suministro, claro/oscuro** (`results_dashboard.py:21-32`): solar `#eda100/#c98500`; biogás `#1baf7a/#199e70`; eólica `#2a78d6/#3987e5`; biocombustible `#e87ba4/#d55181`; biomasa `#008300/#0ca30c`; otras renovables `#52514e/#c3c2b7`; petróleo `#e34948/#e66767`; red `#6250d6/#9085e9`; gas `#eb6834/#d95926`; otros `#a5a39c/#6f6e69`. Figuras Plotly desde `milp_energy.viz`.

**Componentes:** `st.page_link` (navegación propia), botones con iconos Material (`:material/...`), expanders, cajas con borde, pestañas, `data_editor`, `dataframe`, `metric`, `dialog`, `toast`, alertas de color, insignias; tarjetas y comparativa en HTML propio (clases `.mr-*`: rótulos en versalitas espaciadas, cifra grande en negrita, bordes finos, barras existente/nueva).

**Assets** (`app/assets/branding/`, se usan sin modificar): `milp-energy-symbol.png` (color, tema claro; símbolo de red de nodos navy con acentos turquesa), `-white.png` (oscuro), `-black.png` (monocromo, no en UI), `milp-energy-fondo.png` (solo espera en Ejecutar), `favicon.png`.

**Iconos** (`app/assets/icons/*.svg`): battery, biogas, biomass, boiler, chiller, chp, cooling, dhw, diesel, electricity_demand, export, gasoline, grid, heat_pump, heating, industry, lpg, natural_gas, pv_ground, pv_rooftop, resistance, supply, thermal_tank, thermal_tank_cold, transport_heavy, transport_light, wind, wind_small.

**Restricciones para el diseño:** UI en español, sin emojis; `app/` solo llama a `milp_energy.api` y `viz`; sin estado de modelo en `session_state`; unidades fijas o de lista; ids nunca visibles; lo que falta abajo y plegado; no proponer nada que Streamlit 1.67 no haga sin componente propio.

**Rutas** (relativas a `app/`): `streamlit_app.py`, `ui_state.py`, `views/`, `run_view.py`, `results_dashboard.py`, `cells_view.py`, `quantity.py`, `branding.py`, `components/`, `assets/`.