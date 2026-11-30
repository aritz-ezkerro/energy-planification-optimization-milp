# Proyecto de ejemplo «Gorbeialdea»

Proyecto con cinco escenarios: la situación actual y cuatro relatos a 2050 (R1 a R4).

```powershell
uv run python examples/gorbeialdea/build_project.py --base projects [--run]
```

Genera `projects/gorbeialdea`, que se abre en la app desde «Mis proyectos». Si la carpeta ya
existe, bórrala antes. `--run` resuelve además los cinco escenarios (unos 25 min en total).

Todos los valores están en `supuestos.yaml`, con su fuente; las series horarias, en `datos/`.

## Qué se modela

- Un solo nodo y un año de 8760 h. Una sola red eléctrica, con los precios de compra y venta
  de REE y un factor de 0,11 t/MWh en todos los escenarios (también en 2050).
- **Actual:** una entidad y un bus de calor por sector y combustible, con su caldera existente
  (1,2 veces la punta), sin inversión. El transporte es energía final sobre su combustible.
- **2050** (CO₂ a 200 EUR/t, sin objetivo ni tope de emisiones):

| Escenario | Tecnologías disponibles | Autosuficiencia mínima |
|---|---|---|
| R1 | FV en cubierta, minieólica, bombas de calor, biomasa, biogás, batería | sin restricción |
| R2 | FV en cubierta y suelo, minieólica, red de calor (biomasa, bomba de calor, depósito), batería | 0,70 |
| R3 | FV en suelo, eólica grande, bombas de calor, resistencia en industria, biogás, batería grande | 0,50 |
| R4 | FV en cubierta, bombas de calor, batería de respaldo, calderas existentes | 0,40 |

Solo R1 reduce la demanda (edificios: calor -30 %, electricidad -20 %).

## Supuestos principales

- Costes y vidas útiles de las tecnologías añadidas, precio del biogás (60 EUR/MWh) y de la
  biomasa (como la leña): **supuestos**. El resto del catálogo es el provisional de la app.
- El biogás se limita a 3 MW de combustible, compartidos entre caldera y cogeneración, y calienta
  el bus doméstico.
- COP constante: 3,0 en edificios y 2,5 en industria.
- La industria tiene bomba de calor en R1 a R4, además de biomasa en R1 y R2.
- En 2050 el combustible del transporte puede ser gasóleo A o HVO: elige el optimizador. Con
  200 EUR/t, el HVO (180 EUR/MWh) es más barato que el gasóleo A (unos 203 EUR/MWh).
- Situación actual sin precio de CO₂ y tasa de descuento del 5 % en todos los escenarios.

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
- **Recursos:** no hay límite anual de biomasa, HVO ni superficie para FV (solo potencia máxima).
- **Batería de respaldo (R4):** 84 MWh es el tamaño mínimo *si se construye*; el modelo puede no
  construirla, y no hay reserva de respaldo.
- Multiperiodo (trayectoria 2025-2050) y varios nodos.

## Al leer los resultados

La venta de excedentes se paga al precio de REE y no hay límite de superficie: en R2 y R3 las
renovables llegan a su máximo y la venta toca los 200 MW, de modo que el coste anual depende
mucho de esos ingresos.
