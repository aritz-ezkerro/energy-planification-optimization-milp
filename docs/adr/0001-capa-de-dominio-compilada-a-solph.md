# ADR 0001 — Capa de dominio propia compilada a oemof.solph

- Estado: aceptada · 2026-11-27

## Contexto

Necesitamos un motor MILP para sistemas multivector con inversión y operación. `oemof.solph` ya implementa buses, conversores, almacenamiento, inversión (también no convexa) y operación no convexa sobre Pyomo. Sin embargo, su API es Python imperativa, ha cambiado entre versiones y no está pensada para que la edite un usuario a través de una UI.

## Decisión

Definimos un **modelo de dominio propio** (pydantic, serializable a YAML) y un **compilador** (`compiler/`) que lo traduce a `solph.EnergySystem`. Las restricciones que solph no trae (p. ej. el tope de CO₂ con factores horarios) se añaden sobre el modelo Pyomo de solph. `compiler/` es el único módulo que importa oemof.

## Alternativas descartadas

- **solph directo como API de usuario:** acopla UI, persistencia y validación a la API de solph, y obliga al usuario a programar.
- **Formulación propia en linopy o Pyomo:** control total y mejor rendimiento en problemas grandes, pero hay que reimplementar y validar todo lo que solph ya resuelve. Se reevaluará si la escala nacional (fase 6) lo exige.

## Consecuencias

- Las actualizaciones de solph solo afectan a `compiler/` y `solve/`.
- La formulación efectiva depende de la semántica de solph. Por eso `MATH_FORMULATION.md` documenta el mapeo y los casos de referencia la verifican.
- Coste: mantener el mapeo dominio↔solph y la extracción de resultados.
