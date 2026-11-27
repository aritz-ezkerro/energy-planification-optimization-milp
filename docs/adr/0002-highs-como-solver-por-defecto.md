# ADR 0002 — HiGHS como solver por defecto, Gurobi opcional

- Estado: aceptada · 2026-11-27

## Contexto

Trabajamos en local con Windows. Los MILP del MVP (≈50 componentes × 8760 h, con binarias de operación) son de tamaño medio. Queremos instalar sin pasos manuales.

## Decisión

HiGHS (vía `highspy`, que se instala con pip) es el solver por defecto. Gurobi está soportado de forma opcional si existe `gurobipy` con licencia. Las opciones genéricas (`mip_gap`, `time_limit`, `threads`) se traducen a cada solver en `solve/solvers.py`.

## Alternativas descartadas

- **CBC:** más lento que HiGHS en MILP y su instalación en Windows es más incómoda.
- **Solo Gurobi:** requiere licencia, lo que impide distribuir la herramienta libremente.

## Consecuencias

- Instalación sin fricción. El IIS para diagnóstico solo está garantizado con Gurobi; con HiGHS el diagnóstico se basa en holguras (ADR 0006).
- Verificado en la fase 0: con solph 0.6.7 hay que usar `solver="highs"` (ruta appsi nativa de solph). `"appsi_highs"` falla porque solph le pasa `solver_io`. Hay que volver a verificarlo en cada actualización de solph o Pyomo (lo cubre la prueba de humo).
