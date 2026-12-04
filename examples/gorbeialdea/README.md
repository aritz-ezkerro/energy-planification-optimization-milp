# Proyecto de ejemplo «Gorbeialdea»

Proyecto con cinco escenarios: la situación actual y cuatro relatos a 2050 (R1 a R4).

```powershell
uv run python examples/gorbeialdea/build_project.py --base projects [--run]
```

Genera `projects/gorbeialdea`, que se abre en la app desde «Mis proyectos». Si la carpeta ya
existe, bórrala antes. `--run` resuelve además los cinco escenarios (unos 40 min en total; R2 y
R4 son los más largos, unos 15 y 13 min). El límite de tiempo del solver es de 3600 s por escenario.

Todos los valores están en `supuestos.yaml`, con su fuente; las series horarias, en `datos/`.

## Qué se modela

- Un solo nodo y un año de 8760 h. Una sola red eléctrica común (`bus_electricidad`), con los
  precios de compra y venta de REE y un factor de 0,11 t/MWh en todos los escenarios (también en
  2050).
- **Celdas por tipo de edificio.** Cada sector se divide en sus tipos de edificio (doméstico:
  unifamiliar y multifamiliar; servicios: oficina, docencia, restaurante, residencia, comercio,
  hotel y salud; industria: industrial), con su número de edificios y sus m² de cubierta
  (`tipos_edificio`). El transporte son dos celdas, «Ligero» y «Pesado». Los edificios NC (3159)
  y Desconocido (2) quedan fuera.
- **Calderas existentes en R4:** suman 53,41 MW en lugar de 54,98 MW porque cada tipo de edificio tiene ahora sus propias curvas (el ACS de servicios usa `oficina_acs` en vez de `hotel_acs`). El reparto de la demanda de cada sector por los m² de cubierta es un SUPUESTO declarado.
- **Reparto del consumo:** la demanda de cada sector (por vector y combustible) se reparte entre
  sus tipos en proporción a los m² de cubierta; el consumo de cada celda se escribe por edificio
  y se multiplica por el número de edificios. Las cifras por sector no cambian.
- **Curvas:** cada tipo usa sus perfiles de electricidad, calefacción y ACS; comercio usa los de
  oficina, y residencia y salud los de hotel; la industria, su perfil único. El calor se reparte
  entre calefacción y ACS (doméstico 75/25, servicios 80/20) y la leña es solo calefacción.
- **Actual:** cada tipo de edificio se divide en subtipos por combustible de calefacción, cada
  uno con su bus de calor y su caldera existente (1,2 veces la punta del subtipo), sin
  inversión. **SUPUESTO provisional:** los edificios de cada tipo se reparten en proporción al
  consumo de calor de cada combustible en su sector (restos mayores), y todos los edificios del
  tipo consumen lo mismo. En «Hotel» y «Salud», con muy pocos edificios, el GLP se queda sin
  ninguno; por eso las emisiones actuales son 87 227 t/a (87 255 con el reparto exacto por
  combustible). Los suministros de combustible son comunes. El transporte es energía final
  sobre su combustible.
- **2050** (CO₂ a 200 EUR/t, sin objetivo ni tope de emisiones). Equipos de celda: calderas,
  bombas de calor, resistencia industrial y FV de cubierta. Comunes: FV en suelo, eólica y
  minieólica, baterías, red, suministros y biogás.

| Escenario | Equipos de cada celda | Comunes | Autosuficiencia mínima |
|---|---|---|---|
| R1 | FV de cubierta, bomba de calor, caldera de biomasa | minieólica, biomasa, biogás (caldera y cogeneración) en una red de calor de las celdas domésticas, batería | sin restricción |
| R2 | FV de cubierta; la industrial, además, caldera de biomasa y bomba de calor | red de calor de las celdas domésticas y de servicios (caldera de biomasa, bomba de calor y depósito), FV en suelo, minieólica, batería comunitaria | 0,70 |
| R3 | bomba de calor; la industrial, además, resistencia | FV en suelo, eólica grande, biogás en una red de calor de las celdas domésticas, batería grande | 0,50 |
| R4 | FV de cubierta, bomba de calor, calderas existentes de cada combustible | batería de respaldo | 0,40 |

Solo R1 reduce la demanda (edificios: calor -30 %, electricidad -20 %).

- **FV de cubierta (P-ROOF):** el límite de cada celda es m² de cubierta × 0,2 kWp/m² × 0,5
  útil; en total suman 80 MW (antes, un solo límite de 80 MW).
- **Límites por sector repartidos:** las bombas de calor (60 MW por sector) y las calderas de
  biomasa (100 MW por sector) se reparten entre las celdas del sector en proporción a su punta
  de calor, de modo que el total del sector no cambia. Los equipos comunes de la red de calor de
  R2 conservan su límite entero.
- **Redes de calor:** en R1 y R3 el biogás calienta una red común de las celdas domésticas, que
  conservan sus equipos propios. En R2 las celdas domésticas y de servicios no tienen equipo de
  calor propio: lo pone la red.

## Qué NO se puede modelar

- **Combustibles como vectores propios:** la app solo tiene electricidad, calor, frío y gas
  natural. Cada combustible es un bus «gas natural» con su precio y factor de emisión; en la
  interfaz y en los resultados aparece como gas.
- **Vehículos:** no hay flota, recarga gestionada ni vehículo a red. El transporte eléctrico es
  una demanda fija con el perfil de tráfico, y no se cuenta su coste de inversión.
- **Reducción de demanda y rehabilitación:** son un dato de entrada, sin coste.
- **Redes:** la red de calor es un único balance, sin pérdidas ni coste de tuberías.
- **Temperaturas:** un solo nivel de calor; los hornos y el calor de proceso no se distinguen,
  y el COP no cambia con el tiempo.
- **Recursos:** no hay límite anual de biomasa ni HVO, ni de superficie para la FV en suelo
  (solo potencia máxima).
- **Edificios uno a uno:** cada celda representa todos los edificios de un tipo; la media por
  edificio es el total entre el número de edificios, no el tamaño de un equipo comercial. La
  electricidad es común: el autoconsumo solo se conoce para el conjunto.
- **Batería de respaldo (R4):** 84 MWh es el tamaño mínimo *si se construye*; el modelo puede no
  construirla, y no hay reserva de respaldo.
- Multiperiodo (trayectoria 2025-2050) y varios nodos.

## Al leer los resultados

La venta de excedentes se paga al precio de REE: en R2 y R3 las renovables llegan a su máximo
y la venta a su límite, de modo que el coste anual depende mucho de esos ingresos. En
Resultados, «Soluciones por edificio» muestra lo instalado en cada celda (total y media por
edificio) y lo común.
