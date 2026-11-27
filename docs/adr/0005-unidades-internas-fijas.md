# ADR 0005 — Unidades internas fijas (MW, MWh, EUR, tCO2eq)

- Estado: aceptada · 2026-11-27

## Contexto

Mezclar kW y MW o potencia y energía es el error más frecuente en este tipo de modelos. Los datos de entrada llegan en unidades heterogéneas (kW de contador, EUR/kW de catálogo, kg/kWh de factores de emisión).

## Decisión

Unidades internas fijas: MW, MWh, EUR, tCO2eq y sus cocientes. Toda entrada declara su unidad y se convierte con `pint` en `units/` al cargarla. Dentro de `compiler/`, `solve/` y `results/` no se convierte nada. La salida y la UI convierten solo para mostrar (p. ej. kW a escala de edificio).

## Alternativas descartadas

- **Unidad base según la escala (kW en edificio):** mejor condicionamiento numérico en sistemas pequeños, pero duplica la lógica y es propenso a errores al comparar escalas.
- **pint en todo el núcleo:** coste de rendimiento y complejidad con pandas y Pyomo.

## Consecuencias

- En edificios pequeños aparecen coeficientes del orden de 1e-3 MW junto a costes de 1e6 EUR/MW. `validation` avisa si el rango de coeficientes supera ~1e8; si llega a ser un problema, se añadirá escalado interno del modelo sin cambiar las unidades del dominio.
