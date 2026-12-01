# Niveles edificio y región, agrupados por sector

Fecha: 2026-12-01 · Estado: borrador pendiente de aprobación

## Intención

Hoy las soluciones se ven como un único sistema: no se sabe qué se instala en cada edificio.
Se quiere distinguir dos niveles:

- **Edificio:** equipos que se instalan en cada edificio (caldera, bomba de calor, FV de cubierta, batería).
- **Región (común o externo):** aportes al conjunto (FV en suelo, eólica, red de calor, baterías comunitarias, red y combustibles).

Los edificios se agrupan por **sector**: doméstico, servicios, industria y transporte. Tiene que
entenderse que un equipo de edificio es de poca potencia pero se repite en N edificios.

## Objetivos

1. La «Escala» (edificio/distrito) desaparece de «Parámetros generales». El nivel se define a partir de «Consumos».
2. Una celda por tipo de edificio, celdas agrupadas por sector y una zona aparte para lo común.
3. Cada celda de edificio muestra «× N edificios», el valor medio por edificio y el total.
4. Se aplica en Consumos, Diseño, Resultados, Comparar escenarios y en los ejemplos.

## No objetivos

- Contador, autoconsumo o compra de red por tipo de edificio (enfoque B, se puede añadir después).
- Optimizar edificios uno a uno o dimensionar equipos de tamaño comercial.
- Red de calor con distancias o pérdidas, varios nodos, peajes de reparto.
- Restricciones nuevas en el optimizador.

Sería un fracaso que la cifra por edificio pareciera el tamaño exacto de un equipo, que un
proyecto antiguo dejara de abrirse o que cambiaran la energía o el CO2 del escenario actual del ejemplo.

## Enfoques considerados

| | Enfoque | A favor | En contra |
|---|---|---|---|
| **A (elegido)** | Una red eléctrica común; cada equipo lleva la etiqueta de su celda | No toca el optimizador; los excedentes de cubierta se comparten | El autoconsumo solo se conoce para el conjunto |
| B | Bus eléctrico y enlace por tipo de edificio | Autoconsumo y compra por tipo | Componente nuevo, formulación, casos de referencia, modelo mayor |
| C | Agrupar solo en la vista, sin etiquetar equipos | Barato | No permite instalar por edificio |

Elegido A por el usuario. También se descartó una celda por edificio real (datos y cálculo
inabordables) y una celda solo por sector (no distingue edificios).

## Diseño

### Datos

- Entidad de consumo (`Entity`): campos nuevos y opcionales `sector`
  (`domestico` | `servicios` | `industria` | `transporte`), `building_type`
  (unifamiliar, multifamiliar, oficina, docencia, restaurante, residencia, comercio, hotel,
  salud, industrial, otro) y `roof_area_m2` (total del tipo, no por edificio).
  `units` pasa a presentarse como «número de edificios»; sigue multiplicando solo la demanda
  (`annual` es por edificio). Transporte no tiene tipo de edificio ni se muestra con «× N».
- Componente: campo nuevo y opcional `entity` (id de la entidad dueña). Sin él, el equipo es
  común. El compilador lo ignora; viaja en `scenario.resolved.yaml`, de donde lo leen los resultados.
- Al renombrar una entidad se actualiza la etiqueta de sus equipos. Al borrarla, se borran sus
  equipos tras confirmación.
- Consumo: campo nuevo y opcional «circuito» (un nombre, p. ej. «gas»), para que un mismo
  edificio tenga varios circuitos del mismo vector. Los consumos de una entidad con el mismo
  vector y circuito comparten bus (hoy Calefacción y ACS comparten el de cada combustible).
  Transporte usa lo mismo (diésel y gasolina en «Ligero»). Sin circuito, un bus por entidad y
  vector como hoy (ADR 0009); la migración de ids antiguos no debe juntar circuitos distintos.
- Electricidad: los consumos eléctricos **que se creen** se conectan por defecto a una sola red
  común. Los proyectos existentes no se reagrupan al abrirlos, y si el usuario separa la red,
  guardar en Consumos lo respeta. Calor y frío siguen siendo propios de cada edificio, salvo que
  se conecten a una red de calor común (las celdas conectadas comparten calor, como al agrupar buses).
- Cada ejecución guarda también los datos de las entidades (sector, tipo, N, cubierta), para que
  los resultados no cambien si luego se editan los consumos.
- Los suministros de combustible son comunes; las calderas que los consumen son de cada celda.
- `scale`: se quita de la interfaz y deja de escribirse. El dominio lo sigue aceptando e
  ignorando, para no romper ficheros existentes.

### FV de cubierta (fórmula nueva P-ROOF)

Límite de una celda: `A · ρ · u`, con A = m2 de cubierta del tipo, ρ = 0,2 kWp/m2 y u = 0,5
(los dos son supuestos ya usados en el ejemplo, en `defaults.py`). Se propone al añadir la FV de
cubierta a una celda y se puede cambiar. Se documenta en `MATH_FORMULATION.md`.

### Interfaz

- **Consumos:** por entidad, sector, tipo, número de edificios y m2 de cubierta. Lista agrupada por sector.
- **Diseño:** vista de celdas por defecto, con una sección por sector y otra «Comunes y externos».
  En cada celda, sus equipos y un botón para añadir. El lienzo actual se conserva como segunda
  pestaña («Conexiones»).
- **Celda:**

```
Unifamiliar                                    × 3.880 edificios
                          Media por edificio        Total
Caldera de biomasa              20 kW             77,6 MW
FV cubierta                      6 kWp            23,3 MWp   (máx. 8,7 kWp por edificio)
Consumo                          … MWh/a           … GWh/a
```

(Las potencias son un ejemplo.) La media por edificio es total ÷ N. Lo común muestra solo el total.

- **Resultados:** apartado «Soluciones por edificio» tras las cajas de resumen, con las mismas
  celdas (existente y nuevo) y la zona común. Las cajas y totales actuales se mantienen.
- **Comparar escenarios:** tabla de capacidades por celda (filas) y escenario (columnas),
  agrupada por sector, además de los «Parámetros clave».
- Entidades sin sector (proyectos antiguos) aparecen en «Sin clasificar» y todo sigue funcionando.

### Ejemplo Gorbeialdea

Edificios por tipo (datos del usuario) y m2 de cubierta (datos del usuario):

| Sector | Tipo | Edificios | m2 cubierta |
|---|---|---|---|
| Doméstico | Unifamiliar | 3880 | 338968.02 |
| Doméstico | Multifamiliar | 264 | 24167.18 |
| Servicios | Oficina | 147 | 14174.52 |
| Servicios | Docencia | 34 | 939.85 |
| Servicios | Restaurante | 34 | 4620.74 |
| Servicios | Residencia | 21 | 4308.00 |
| Servicios | Comercio | 13 | 29647.66 |
| Servicios | Hotel | 8 | 2194.49 |
| Servicios | Salud | 3 | 398.44 |
| Industria | Industrial | 1050 | 380595.96 |

- NC (3159) y Desconocido (2) quedan fuera: sin cubierta ni consumo asignado.
- Supuesto: el consumo de cada sector (por vector y combustible) se reparte entre sus tipos en
  proporción a los m2 de cubierta.
- Curvas: cada tipo usa la suya; comercio usa la de oficina; salud y residencia, la de hotel.
- Transporte: celdas «Ligero» y «Pesado».
- Calderas existentes por celda y combustible, con el margen actual sobre la punta de su circuito.
- R1–R4 conservan su relato. Equipos de celda: calderas, bombas de calor, resistencia
  industrial y FV de cubierta. Comunes: FV en suelo, eólica y minieólica, todas las baterías
  (incluida la de respaldo de R4), red, suministros y biogás.
- Red de calor de R2: como ahora, las celdas domésticas y de servicios no tienen equipo de calor
  propio; lo pone la red.
- Biogás en R1 y R3 (caldera y cogeneración): alimenta una red de calor común de las celdas
  domésticas, que además conservan sus equipos propios. **Propuesta pendiente de confirmar.**
- Límites de capacidad que hoy son por sector (bombas de calor, calderas de biomasa): se reparten
  entre las celdas en proporción a su punta de calor, de modo que el total no cambia.
- Dato a revisar: Docencia sale a 28 m2 por edificio.
- `projects/gorbeialdea/`, `README.md`, `supuestos.yaml` y su test se regeneran.

Los otros proyectos de referencia reciben sector y tipo donde tengan consumos.

## Criterios de aceptación

- Escenario actual del ejemplo: misma demanda anual por sector y combustible que ahora y mismas
  emisiones (87 255 t CO2/a). El coste puede variar algo porque cambian las curvas horarias.
- El límite de FV de cubierta suma unos 80 MW.
- R1–R4 se resuelven de forma óptima, sin holgura y en pocos minutos cada uno (sin binarias por celda).
- En cada celda, media por edificio × N = total.
- Un proyecto guardado antes del cambio se abre y se ejecuta.
- `ruff`, `mypy src` y `pytest` pasan.

## Documentación

ADR nuevo (niveles y celdas), `DATA_SCHEMA.md`, `MATH_FORMULATION.md` (P-ROOF),
`ARCHITECTURE.md`.

## Orden de trabajo

1. Datos y Consumos. 2. Diseño por celdas. 3. Resultados y comparación. 4. Ejemplos.

## Queda a criterio de quien lo construya

Nombres internos, estilo visual de las celdas (coherente con las cajas de Resultados) y cómo se
organiza el código de la vista, respetando que `app/` solo llame a `milp_energy.api`.
