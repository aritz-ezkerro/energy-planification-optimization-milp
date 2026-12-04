# Manifiesto estético y Órdenes de Diseño de `milp_energy` (Agente 2)

Base: informe del Agente 1 (F-01 a F-21), capturas, iconos y marca (renderizados), `branding.py`, `config.toml` y Streamlit 1.67.0 instalado. No se añade ni se quita ninguna función. No se ha escrito nada en el repositorio.

## 1. Manifiesto estético

### 1.1 Dirección visual: «plano de ingeniería»
Superficies frías y planas, tinta navy y un único color de acción. La jerarquía sale del tamaño, el peso y el espacio, no de cajas ni de color.

1. **Navy es la tinta** (texto, estructura de iconos). Sustituye al gris cálido por defecto de Streamlit (`#F9F8F6`, `#181614`) por neutros derivados de `#163247`. (F-08)
2. **El turquesa significa «acción o activo»**. No decora ni marca categorías de datos. (F-07, F-16)
3. **Un solo elemento lleno por pantalla**: el botón primario. (F-07)
4. **Los datos tienen su propia paleta** (vectores y fuentes), nunca la de la interfaz, y siempre con segundo canal: forma, trazo o rótulo. (F-01, F-03)
5. Sin degradados, sin emojis, sin animaciones decorativas, sin sombras en el flujo de página.

### 1.2 Tokens de color

El turquesa de marca `#16A085` da 3,28:1 con blanco: **no vale para texto ni para botones con texto**. Pasa a ser color gráfico (marco del activo, ilustraciones, logo). La acción usa su tono oscuro `#0E7C66`, que ya es el `linkColor` actual. (F-16; documentarlo en ARCHITECTURE, «Identidad visual».)

| Token | Claro | Oscuro | Uso |
|---|---|---|---|
| `bg` | `#FFFFFF` | `#0F1A23` | fondo de página |
| `surface` | `#F4F7F9` | `#16242F` | barra lateral, inputs, cabeceras de tabla |
| `surface-selected` | `#E3ECF1` | `#243747` | referencia para fila o paso activo en HTML propio |
| `ink` | `#163247` | `#E8EEF2` | texto |
| `ink-muted` | `#4F6475` | `#A3B5C3` | captions, rótulos, unidades |
| `line` | `#D5DEE5` | `#2C3F4F` | bordes de tarjeta y separadores (decorativos) |
| `line-strong` | `#76899A` | `#637C90` | contorno de control, barra «existente» punteada |
| `action` | `#0E7C66` | `#0E7C66` | relleno de primario, chips, foco |
| `action-text` | `#0E7C66` | `#48C9B0` | enlaces, pestaña activa |
| `brand` | `#16A085` | `#16A085` | marco del escenario activo |

Semánticos (texto sobre su fondo; icono suelto):

| Estado | Claro: texto / fondo / icono | Oscuro: texto / fondo |
|---|---|---|
| correcto | `#12663A` / `#E6F4EC` / `#17773F` | `#7EDCA6` / `#12331F` |
| aviso | `#7A4F00` / `#FFF3D6` / `#946200` | `#F2C66D` / `#372A0C` |
| error | `#9B2C0A` / `#FDECE5` / `#B23C0B` | `#F7AE8A` / `#3D1F14` |
| información | `#1D5391` / `#E8F1FB` | `#9CC6F5` / `#132C47` |
| neutro | `#40586A` / `#EAF0F4` | `#C0CFDA` / `#223442` |

**Contraste calculado** (script WCAG 2.1; mínimo 4,5 texto, 3 gráfico):

| Pareja | Claro | Oscuro |
|---|---|---|
| ink / bg | 13,28 | 15,05 |
| ink / surface | 12,34 | 13,52 |
| ink / surface-selected | 11,09 | 10,48 |
| ink-muted / bg | 6,15 | 8,35 |
| ink-muted / surface | 5,72 | 7,50 |
| blanco / action | 5,13 | 5,13 |
| blanco / hover del primario (15 % más oscuro, aprox. `#0A5A4A`) | 8,16 | 8,16 |
| action-text / bg | 5,13 | 8,60 |
| action-text / surface | 4,77 | 7,73 |
| action (relleno) / bg, gráfico | 5,13 | 3,43 |
| line-strong / bg, gráfico | 3,61 | 4,04 (3,63 sobre surface) |
| brand / bg, gráfico | 3,28 | 5,37 |
| correcto, aviso, error, info, neutro (texto / su fondo) | 6,20 · 6,46 · 6,64 · 6,82 · 6,47 | 8,34 · 8,72 · 8,10 · 7,99 · 8,05 |

Referencia de lo actual: blanco/turquesa 3,28 (falla), caption por defecto aprox. 3,72 (falla), ámbar `#EDA100`/blanco 2,17 (falla como línea).

`line` (aprox. 1,4:1) es solo decorativo. El contorno de los controles necesita `line-strong` por CSS (1.4.11).

### 1.3 Vectores, fuentes y series

**Líneas y puertos del lienzo** (F-01, F-03, F-11). Tokens de línea, algo más oscuros que los de los iconos para llegar a 3:1:

| Vector | Claro (sobre `#F7F9FB`) | Oscuro (sobre `#101B24`) | Puerto | Trazo de línea |
|---|---|---|---|---|
| Electricidad | `#2A78D6` 4,18 | `#5AA0F0` 6,41 | círculo | continuo |
| Calor | `#D95926` 3,68 | `#F08350` 6,70 | cuadrado | continuo, 2,5 px |
| Combustibles (hoy `natural_gas`) | `#A86F00` 4,03 | `#E0A526` 7,95 | triángulo | `6 3` |
| Frío | `#12855C` 4,39 | `#34C391` 7,77 | el actual | `2 3` |

Distinción comprobada (ΔE en OKLab x100, Machado): con visión normal el mínimo es 9,9 (calor y gas). Con protanopía calor y gas caen a 1,9 en claro (4,9 con deuteranopía en oscuro). **Por eso la forma del puerto y el trazo discontinuo son obligatorios**; el color solo no basta. Rótulo de leyenda: «electricidad», «calor», «combustibles», «frío» (F-03; vectores nuevos exigen ADR).

**Fuentes de suministro**: se mantiene la paleta actual de `results_dashboard.py`. Hallazgos: en claro `solar` (2,17), `biogás` (2,82), `biocombustible` (2,69) y `otros` (2,52) no llegan a 3:1; biocombustible y «otros» son indistinguibles con deuteranopía (ΔE 0,8), y en oscuro biomasa y gas (1,4). Se admite solo con: separación de 2 px entre segmentos, lista con nombre y valor en el mismo orden (ya existe) y nunca leyenda de solo color en gráficos (hover con nombre). (F-01, F-09)

**Capacidad existente frente a nueva** (I6; F-09, F-16): se distinguen por relleno y contorno, no por opacidad.
- Existente: relleno `#D8E3EA` + borde 1,5 px `#54708A` (5,17); oscuro `#25394A` + `#8FA7BA` (7,05).
- Nueva: sólido `#0E7C66` (5,13); oscuro `#48C9B0` (8,60). Contraste nueva/existente: 3,93 y 5,82.

**Plotly** (F-01, F-02, F-20): fondo transparente, rejilla `line`, texto `ink`. En comparar, hasta 5 escenarios con color **y** símbolo de marcador distinto (círculo, cuadrado, rombo, triángulo, cruz) y nombres en leyenda, no sobre el punto. Sankey agregado: nodos `ink-muted`, enlaces con el color del vector al 45 % de opacidad. `chartCategoricalColors` solo actúa donde `viz/` no fije color.

### 1.4 Tipografía

Source Sans (incluida en Streamlit; sin fuentes externas). Base 16 px.

| Nivel | Tamaño / peso | Uso |
|---|---|---|
| H1 | 2 rem / 700 | título de página (hoy 2,75) (F-08) |
| H2 | 1,375 rem / 600 | secciones |
| H3 | 1,125 rem / 600 | subsecciones, título de tarjeta |
| H4 a H6 | 1 / 0,875 / 0,8125 rem / 600 | tarjetas internas |
| Cuerpo | 1 rem / 400, línea 1,5, máx. 70 caracteres | la única línea de intro (F-08) |
| Secundario | 0,875 rem, `ink-muted` | captions; nunca información imprescindible |
| Rótulo `.mr-*` | 0,75 rem / 700, versalitas, espaciado 0,06 em | KPI |
| Cifra | 1,75 rem / 700 | KPI y `st.metric` |

Cifras en HTML propio y tablas: `font-variant-numeric: tabular-nums`, alineadas a la derecha, coma decimal, espacio fino de miles, unidad en `ink-muted` (F-04, F-05). Mínimo 12 px; en lienzo, 12 px efectivos tras el zoom (F-11).

### 1.5 Espaciado, radios, bordes y sombras

- Escala de 4: 4, 8, 12, 16, 24, 32, 48. Dentro de tarjeta 16; entre bloques 24; entre secciones 32.
- `paddingTop` 3 rem para subir el contenido (hoy aprox. 6) (F-08, F-10).
- Anchos: formularios 640 px (F-18, pantalla Proyecto); resto, columna actual.
- Radios: 8 px general y botones; 6 px barras y celdas del lienzo; píldoras solo en paleta e insignias.
- Bordes: 1 px `line`; activo 2 px `brand` **más** insignia «En edición» (F-15).
- Sombras: ninguna en la página. Solo popover, diálogo y controles flotantes del lienzo (las nativas).

### 1.6 Estados de componentes

| Componente | Reposo | Hover | Foco | Activo / seleccionado | Deshabilitado | F |
|---|---|---|---|---|---|---|
| Botón primario | `action`, texto blanco | 15 % más oscuro (nativo) | anillo nativo | nativo | nativo, con motivo escrito al lado | F-07, F-16 |
| Botón secundario | borde, fondo `bg` | borde y texto `action` (nativo) | anillo | nativo | nativo | F-07 |
| Destructivo | secundario + `:material/delete:`; en `st.dialog` el confirmar es primario | igual | igual | | | F-13 |
| «Guardar» | secundario sin cambios; primario con cambios (y «Siguiente» pasa a secundario) | | | | | F-06, F-07 |
| Input / selector | `surface`, contorno `line-strong` | contorno `ink-muted` | contorno `action` | | texto `ink-muted` | F-16 |
| Pestaña | `ink` | `action-text` | anillo | `action-text` + subrayado | | F-09, F-12 |
| Paso en barra | glifo + «n Nombre» | fondo nativo | anillo | fondo nativo + negrita | | F-14 |
| Tarjeta de escenario | borde `line` | | | marco `brand` 2 px + insignia | | F-15 |

**Estados de paso** (F-14): `st.page_link` solo admite emoji o glifo Material, y las capturas muestran los glifos en contorno, así que «check_circle relleno» no es fiable. Se distinguen por **silueta**:
- completo `:material/check_circle:`
- opcional vacío `:material/do_not_disturb_on:` (círculo con raya) + « (opcional)»
- falta `:material/error:`
- pendiente `:material/radio_button_unchecked:`

No se necesitan SVG propios aquí. El número del paso va en el rótulo.

**Insignias** (`st.badge`, F-15, F-19): «En edición» `green`, «Referencia» `blue`, Correcta `green`, Subóptima o Con holgura `orange`, Infactible o Fallida `red`, En cola o Cancelada `gray`. Siempre con texto.

**Avisos** (F-06, F-21): «Cambios sin guardar» `st.warning` con `:material/edit:`, arriba y con su botón; «Afecta al proyecto» `st.info` compacto; paso completo, nada.

**Vacíos** (F-19): una ilustración (OD-02 a OD-05), una frase y la acción, centrados. Las secciones vacías de Ejecutar se ocultan; no llevan ilustración.

### 1.7 Microinteracciones
- Guardado: `st.toast` «Guardado» con `:material/check:` y vuelta del botón a secundario (F-06, F-07; cubre M3).
- Ejecución correcta: toast y botón «Ver resultados» (idea de mayor retorno; F-19).
- Lienzo (CSS propio): hover cambia borde en 120 ms; seleccionado 2 px `#2A78D6`/`#5AA0F0`; nombre en dos líneas y `title` como tooltip (F-11).
- `@media (prefers-reduced-motion: reduce)`: sin transiciones.
- Sin entradas animadas, brillos ni esqueletos propios; espera con spinner y progreso nativos.

### 1.8 `config.toml` propuesto

Claves comprobadas en `streamlit/config.py` 1.67.0 (existen en las secciones usadas; `showSidebarBorder` solo en `[theme]`; `baseFontSize` y `metricValueFontSize` solo en `[theme]`). No probado en ejecución.

```toml
[browser]
gatherUsageStats = false

[server]
headless = true

[client]
toolbarMode = "minimal"

[theme]
font = "sans-serif"
baseFontSize = 16
headingFontSizes = ["2rem", "1.375rem", "1.125rem", "1rem", "0.875rem", "0.8125rem"]
headingFontWeights = [700, 600, 600, 600, 600, 600]
metricValueFontSize = "1.75rem"
metricValueFontWeight = 700
baseRadius = "8px"
buttonRadius = "8px"
paddingTop = "3rem"
showWidgetBorder = true
showSidebarBorder = true

[theme.light]
primaryColor = "#0E7C66"
backgroundColor = "#FFFFFF"
secondaryBackgroundColor = "#F4F7F9"
textColor = "#163247"
linkColor = "#0E7C66"
borderColor = "#D5DEE5"
dataframeBorderColor = "#D5DEE5"
dataframeHeaderBackgroundColor = "#F4F7F9"
dataframeHeaderTextColor = "#40586A"
greenColor = "#17773F"
greenTextColor = "#12663A"
greenBackgroundColor = "#E6F4EC"
yellowColor = "#946200"
yellowTextColor = "#7A4F00"
yellowBackgroundColor = "#FFF3D6"
redColor = "#B23C0B"
redTextColor = "#9B2C0A"
redBackgroundColor = "#FDECE5"
blueColor = "#2A78D6"
blueTextColor = "#1D5391"
blueBackgroundColor = "#E8F1FB"
grayColor = "#76899A"
grayTextColor = "#40586A"
grayBackgroundColor = "#EAF0F4"
orangeColor = "#D95926"
orangeTextColor = "#8F3D10"
orangeBackgroundColor = "#FDEDE4"
violetColor = "#6250D6"
violetTextColor = "#4B3AA7"
violetBackgroundColor = "#EFECFB"
chartCategoricalColors = ["#2A78D6", "#EB6834", "#1BAF7A", "#EDA100", "#6250D6", "#E87BA4", "#008300", "#E34948"]

[theme.light.sidebar]
backgroundColor = "#F4F7F9"
secondaryBackgroundColor = "#FFFFFF"

[theme.dark]
primaryColor = "#0E7C66"
backgroundColor = "#0F1A23"
secondaryBackgroundColor = "#16242F"
textColor = "#E8EEF2"
linkColor = "#48C9B0"
borderColor = "#2C3F4F"
dataframeBorderColor = "#2C3F4F"
dataframeHeaderBackgroundColor = "#16242F"
dataframeHeaderTextColor = "#C0CFDA"
greenColor = "#5CC98A"
greenTextColor = "#7EDCA6"
greenBackgroundColor = "#12331F"
yellowColor = "#E0A526"
yellowTextColor = "#F2C66D"
yellowBackgroundColor = "#372A0C"
redColor = "#F08350"
redTextColor = "#F7AE8A"
redBackgroundColor = "#3D1F14"
blueColor = "#5AA0F0"
blueTextColor = "#9CC6F5"
blueBackgroundColor = "#132C47"
grayColor = "#8FA7BA"
grayTextColor = "#C0CFDA"
grayBackgroundColor = "#223442"
orangeColor = "#F08350"
orangeTextColor = "#F7B08A"
orangeBackgroundColor = "#3D2214"
violetColor = "#9085E9"
violetTextColor = "#BDB4F5"
violetBackgroundColor = "#262049"
chartCategoricalColors = ["#3987E5", "#D95926", "#199E70", "#C98500", "#9085E9", "#D55181", "#0CA30C", "#E66767"]

[theme.dark.sidebar]
backgroundColor = "#16242F"
secondaryBackgroundColor = "#0F1A23"
```

**CSS mínimo** (un solo módulo en `app/`, inyectado con `st.html`; modo según `st.context.theme.type`, que puede fallar en la primera carga o al cambiar de tema):

```css
[data-testid="stCaptionContainer"] { color: var(--ink-muted); }          /* F-16 */
[data-testid="stTab"][aria-selected="true"] p { color: var(--action-text); } /* oscuro, F-16 */
[data-testid="stTextInputRootElement"],
[data-testid="stNumberInputContainer"] { border-color: var(--line-strong); }
.mr-num { font-variant-numeric: tabular-nums; }                          /* F-04 */
```
Los `data-testid` aparecen en el bundle de 1.67, pero el selector exacto, la opacidad heredada de los captions y el contorno de selectores deben verificarse en el navegador. Son internos de Streamlit: pueden cambiar al actualizar.

**Otros ajustes:** `st.logo(..., size="large")` (parámetro verificado) para el logo ilegible; el lienzo usa `font-family: "Source Sans 3", "Source Sans Pro", sans-serif` (M6; comprobar que la fuente llega al componente) y los tokens de 1.2 y 1.3 en lugar de `#F7F9FB`/`#121316` (oscuro: fondo `#101B24`, bloque `#16242F`) (F-11).

## 2. Auditoría de assets

### 2.1 Qué hay (renderizado en claro y oscuro, a 64 y 24 px)
- **Marca** (`app/assets/branding/`): símbolo color, blanco, negro, favicon y fondo de espera. No se tocan.
- **28 iconos** (`app/assets/icons/`, 64x64), familia coherente: la silueta indica la función (círculo: suministro o generación; hexágono: conversión; cuadrado redondeado: demanda o exportación; cápsula: almacenamiento), relleno blanco, estructura navy, un acento por vector. El relleno blanco los hace funcionar en oscuro sin variantes. Siguen reconocibles a 24 px; `resistance`, `dhw` y `pv_rooftop` pierden detalle pero no identidad.

### 2.2 Observaciones sin orden de rediseño
- `natural_gas` (ámbar 2,17:1) y `cooling`/`chiller` (2,82) tienen contorno por debajo de 3:1; la silueta navy interior y el nombre del bloque lo compensan. No se rediseñan.
- `symbol-black` no se usa en la UI (previsto para impresión): conservar.
- `branding.page_icon()` devuelve un emoji de reserva, contrario a «sin emojis»; solo aparece si falta el favicon. Menor, para el implementador.
- `milp-energy-fondo.png` (marca, con degradados, aprox. 570 KB) queda solo en la espera de Ejecutar.

### 2.3 Qué falta (solo lo que la arquitectura usa)
| Asset | Dónde | F | OD |
|---|---|---|---|
| Icono genérico «Combustibles» | leyendas, bloques y filas que agrupan combustibles; hoy se usaría el de gas natural, que engaña | F-03, F-01 | OD-01 |
| Vacío: sin proyectos o sin proyecto abierto | Mis proyectos, pantalla bloqueada | F-19, F-08 | OD-02 |
| Vacío: sin resultados | Resultados | F-09, F-19 | OD-03 |
| Vacío: nada que comparar | Comparar | F-20 | OD-04 |
| Vacío: sin casos | Variabilidad | F-19 | OD-05 |
| Ayuda de gestos (3) | popover «Cómo se usa» de Diseño | F-08, F-10 | OD-06 a OD-08 |

La arquitectura no pide los vacíos de forma literal (salvo ocultar secciones en Ejecutar): son tratamiento visual de estados que ya existen y pueden descartarse sin afectar a la función.

**No hacen falta:** iconos de estado de paso (Material, 1.6), iconos de sector (Material en expanders), puertos de vector (CSS del lienzo), insignias, muestras «existente/nueva» (CSS), nada para Sankey o gráficos (Plotly).

**Sobra:** ningún fichero a borrar (no se ha auditado el uso de cada icono en el código).

**Ubicación e integración:** `fuels.svg` en `app/assets/icons/`; ilustraciones en `app/assets/illustrations/`, mostradas con `st.image` eligiendo `_light`/`_dark` con `st.context.theme.type`. Textos alternativos y frases van en la página, no en el SVG.

## Órdenes de Diseño

### Preámbulo común (léelo antes de cualquier orden)

**Familia existente** (iconos SVG de la app, `viewBox="0 0 64 64" width="64" height="64"`): formas geométricas planas; la silueta exterior indica la función (círculo r=29,75 centrado en 32,32 = suministro o generación; hexágono = conversión; cuadrado redondeado x=y=3,25, lado 57,5, rx=11 = demanda; cápsula = almacenamiento). Placa con relleno `#ffffff` y contorno de 2,5 en el color de acento. Interior: masas sólidas navy `#163247` más un único acento (electricidad `#2a78d6`, calor `#eb6834`, frío `#1baf7a`, gas `#eda100`, otros combustibles `#85827a`). Trazos de 2,5 con extremos y uniones redondos. Vista frontal plana, sin perspectiva, sombra ni isometría.

**Reglas para todas las órdenes**
- SVG escrito a mano, XML válido, con `xmlns`, `viewBox`, `width` y `height`. UTF-8.
- Solo `path`, `rect`, `circle`, `line`, `polyline`, `polygon`, `g`. Atributos de presentación en línea.
- Prohibido: `text`, `image`, `style`, `class`, `script`, `filter`, gradientes, `foreignObject`, referencias externas, emojis. No dibujar ni imitar el logotipo (nada de redes de nodos radiales en rombo).
- Solo los hex indicados. Sin opacidades salvo que se pidan.
- Fondo transparente (sin rectángulo de fondo).
- Perspectiva: frontal plana. Margen libre mínimo de 6 unidades al borde en las ilustraciones.
- Menos de 4 KB por fichero. Coordenadas con un decimal como máximo.

**Paletas de ilustraciones y ayudas (OD-02 a OD-08).** Cada orden produce dos ficheros, `_light.svg` y `_dark.svg`, con geometría idéntica y solo estos cambios de color:

| Rol | Claro | Oscuro |
|---|---|---|
| PLACA (relleno de tarjetas y bloques) | `#FFFFFF` | `#16242F` |
| SUAVE (relleno secundario) | `#EAF0F4` | `#223442` |
| TINTA (estructura) | `#163247` | `#E8EEF2` |
| GUÍA (contornos, punteados) | `#76899A` | `#637C90` |
| ACENTO | `#16A085` | `#48C9B0` |
| ELEC | `#2A78D6` | `#5AA0F0` |
| CALOR | `#D95926` | `#F08350` |

Se muestran sobre `#FFFFFF` (claro) y `#0F1A23` (oscuro).

**Formato de las ilustraciones:** `viewBox="0 0 160 120" width="160" height="120"`, carpeta `app/assets/illustrations/`, trazo 2,5. Punteado: `stroke-dasharray="5 5"`.

**Puntero común** (para OD-06 a OD-08), con la punta en 0,0: `M0 0V17L4.2 13.2L7 19.5L10.4 18L7.6 11.9H13Z`, relleno TINTA, contorno PLACA de 1,5, colocado con `translate`.

**Criterios de aceptación comunes:** abre sin errores en Edge; solo colores permitidos; nada recortado; reconocible al 100 % y al 66 %; las variantes difieren solo en color; ningún elemento prohibido.

### OD-01 · Icono «Combustibles»
- **Fichero:** `app/assets/icons/fuels.svg`. Un solo fichero (sin variante oscura, como el resto de la familia). `viewBox="0 0 64 64"`, 64x64.
- **Composición:**
  1. Placa circular: `circle cx=32 cy=32 r=29.75`, relleno `#ffffff`, contorno `#85827a` 2,5.
  2. Gota (líquidos) a la izquierda, relleno `#85827a`: `path d="M0-12C4-6 9-1 9 4a9 9 0 0 1-18 0C-9-1-4-6 0-12Z"` con `transform="translate(22 33) scale(1.35)"`.
  3. Llama (gases y sólidos) a la derecha y delante, relleno `#163247`, contorno `#ffffff` `stroke-width="2.1"`: `path d="M0-13C6-6 10-2 10 4C10 10 5.5 13 0 13C-5.5 13-10 9.5-10 4C-10-.5-7-3-6.5-7C-4-5-3-3-2.5-1C0-4 1-8 0-13Z"` con `transform="translate(43 35) scale(1.2)"`.
- **Aceptación:** a 24 px se ven dos formas separadas; no se confunde con el gas natural (ámbar, llama sobre tubería), el gasóleo (gota sobre bidón) ni el suministro genérico (flecha). Se admite mover cada forma hasta 2 unidades para equilibrar ópticamente.

### OD-02 · Vacío «sin proyectos»
- **Ficheros:** `empty_projects_light.svg`, `empty_projects_dark.svg`.
- **Composición:** carpeta frontal centrada. Dorso: `path` de x=26 a 106, y=30 a 94, con pestaña superior izquierda (de x=26 a 58, y=22 a 30, inclinada a la derecha), esquinas de radio 6, relleno SUAVE, contorno TINTA. Frente: rectángulo x=26 y=44 w=80 h=50 rx=6, relleno PLACA, contorno TINTA. En el frente, dos barras horizontales rx=2: (36,58,36x5) en GUÍA y (36,69,24x5) en SUAVE. Arriba a la derecha, solapando la carpeta, círculo cx=118 cy=82 r=18, relleno PLACA, contorno ACENTO, con un signo más de 16 unidades en ACENTO, trazo 3.
- **Aceptación:** se lee «carpeta» y «añadir»; el signo más es el único acento.

### OD-03 · Vacío «sin resultados»
- **Ficheros:** `empty_results_light.svg`, `empty_results_dark.svg`.
- **Composición:** tarjeta x=18 y=18 w=112 h=82 rx=8, relleno PLACA, contorno GUÍA. Dentro, línea base TINTA de (30,86) a (118,86). Cuatro barras huecas punteadas (contorno GUÍA, sin relleno), ancho 14, base y=84, en x=36, 56, 76, 96 con alturas 22, 38, 30, 50. Dos barras cortas de título: (30,28,34x5) en TINTA y (30,38,22x4) en SUAVE, rx=2. Abajo a la derecha, círculo cx=128 cy=92 r=18, relleno ACENTO, con triángulo de reproducir en PLACA (vértices 122,83 · 122,101 · 137,92).
- **Aceptación:** se entiende «gráfico aún vacío, falta ejecutar»; ninguna barra parece dato real (todas huecas); las barras no tocan los títulos.

### OD-04 · Vacío «nada que comparar»
- **Ficheros:** `empty_compare_light.svg`, `empty_compare_dark.svg`.
- **Composición:** dos tarjetas iguales w=60 h=84 rx=8 en y=18, x=14 y x=86. Izquierda: relleno PLACA, contorno TINTA; barra de título (24,28,28x5) TINTA; tres barras verticales sólidas ancho 10, base y=90, en x=26, 39, 52, alturas 24, 40, 32, colores GUÍA, GUÍA, ACENTO. Derecha: sin relleno, contorno GUÍA punteado; signo más centrado en (116,60), 20 unidades, GUÍA, trazo 2,5. Sin flechas entre ellas.
- **Aceptación:** se lee «hay uno, falta otro»; simetría exacta de las tarjetas.

### OD-05 · Vacío «sin casos de variabilidad»
- **Ficheros:** `empty_cases_light.svg`, `empty_cases_dark.svg`.
- **Composición:** tarjeta x=14 y=24 w=132 h=72 rx=8, relleno PLACA, contorno GUÍA. Tres deslizadores horizontales de x=30 a x=130 en y=42, 60, 78: pista SUAVE de grosor 5 con extremos redondos. Pomos: círculo r=7 relleno PLACA, contorno TINTA en (72,42) y (98,78). En y=60, pomo central r=7 relleno ACENTO sin contorno en (80,60), flanqueado por dos pomos fantasma r=7 sin relleno, contorno GUÍA punteado `3 3`, en (56,60) y (104,60).
- **Aceptación:** se percibe «un parámetro que se mueve arriba y abajo»; solo un deslizador lleva acento.

### OD-06 · Ayuda «clic en una celda para entrar»
- **Ficheros:** `help_open_cell_light.svg`, `help_open_cell_dark.svg`.
- **Composición:** a la izquierda, celda x=10 y=36 w=56 h=48 rx=6, relleno PLACA, contorno ACENTO; franja izquierda ELEC (x=14 y=42 w=4 h=36 rx=2); dos barras (24,48,32x5) TINTA y (24,59,22x4) GUÍA. Puntero común en `translate(44 66)`. Dos arcos de clic cortos ACENTO alrededor de la punta (radios 6 y 10, cuadrante superior izquierdo). Flecha TINTA de (74,60) a (90,60) con punta de 6. A la derecha, marco x=96 y=24 w=54 h=72 rx=8, relleno SUAVE, contorno GUÍA, con tres bloques x=106 w=34 h=14 rx=4 en y=34, 53, 72, relleno PLACA, contorno TINTA.
- **Aceptación:** lectura de izquierda a derecha «clic y se abre su interior».

### OD-07 · Ayuda «conectar arrastrando desde un puerto»
- **Ficheros:** `help_connect_light.svg`, `help_connect_dark.svg`.
- **Composición:** bloque origen x=10 y=26 w=42 h=36 rx=6 y bloque destino x=108 y=58 w=42 h=36 rx=6, relleno PLACA, contorno TINTA; en cada uno una barra central 22x5 GUÍA. Puerto de salida: cuadrado 10x10 CALOR centrado en (52,44). Puerto de entrada: cuadrado 10x10 sin relleno, contorno CALOR, centrado en (108,76). Curva CALOR trazo 2,5 punteada: `M57 44C82 44 78 76 103 76`. Puntero común en `translate(90 76)`. Abajo a la izquierda, un puerto circular ELEC r=5 en (31,92) tachado por un aspa GUÍA de 8 unidades situada en (47,92), para indicar que vectores distintos no se conectan.
- **Aceptación:** la curva sale de un puerto y llega a otro de la misma forma y color; el aspa no se confunde con un botón de cerrar (sin círculo alrededor).

### OD-08 · Ayuda «fusionar dos buses»
- **Ficheros:** `help_merge_light.svg`, `help_merge_dark.svg`.
- **Composición:** un bus es una pastilla vertical w=16 h=52 rx=8, relleno PLACA, contorno CALOR, con un cuadrado CALOR 6x6 centrado. Izquierda: bus A en x=14 y=34; bus B en x=54 y=34, con contorno punteado. Flecha curva TINTA de B hacia A por arriba: `M62 28C56 12 30 12 24 26`, con punta de 6 en A. Puntero común en `translate(64 68)`. Flecha recta TINTA de (86,60) a (102,60). Derecha: un único bus w=24 h=64 rx=12 en x=120 y=28, relleno SUAVE, contorno CALOR de 3, con cuadrado CALOR 8x8 centrado; dos líneas CALOR a cada lado (de x=108 a 120 y de 144 a 154, en y=46 y y=74).
- **Aceptación:** se entiende «dos del mismo vector pasan a ser uno»; punteros y flechas no tapan los cuadrados.
