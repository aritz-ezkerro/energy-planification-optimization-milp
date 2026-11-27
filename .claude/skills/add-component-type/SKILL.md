---
name: add-component-type
description: Pasos completos para añadir un nuevo tipo de componente o tecnología a milp_energy (dominio, catálogo, compilador a solph, formulación documentada, validación, resultados y UI). Úsala siempre que se pida soportar una tecnología o un tipo de componente nuevo.
---

# Añadir un tipo de componente

Sigue los pasos en orden. No marques la tarea como terminada si falta alguno; si alguno no aplica, dilo explícitamente.

1. **Formulación primero.** En `docs/MATH_FORMULATION.md`, añade los parámetros, variables y restricciones nuevos con IDs nuevos, o indica qué IDs existentes reutiliza. Define sobre qué flujo se mide la capacidad.
2. **Esquema.** En `docs/DATA_SCHEMA.md`, añade una fila a la tabla de tipos, los campos específicos y la convención de capacidad, con un ejemplo YAML.
3. **Dominio.** Añade el modelo pydantic en `src/milp_energy/domain/components.py` con un discriminador `type`, validadores de rango y unidades, y regístralo en la unión `Component`.
4. **Catálogo.** Añade la entrada o entradas a `src/milp_energy/catalog/data/technologies.yaml` con unidades explícitas y `source` (marca "VALOR PROVISIONAL" si no está verificado). Si la categoría es nueva, añádela a `TechnologyCategory` y a `REQUIRED_FIELDS` en `domain/catalog.py`.
5. **Validación previa.** Añade las reglas específicas en `src/milp_energy/validation/` (p. ej. máximo finito si es invertible).
6. **Test primero.** Usa el agente `validation-engineer` (o hazlo tú) para crear un caso de referencia analítico en `tests/reference_cases/` que aísle el comportamiento nuevo. Comprueba que falla.
7. **Compilador.** Crea el builder en `src/milp_energy/compiler/builders/<tipo>.py`, regístralo en `COMPONENT_BUILDERS` y cita los IDs en comentarios. Sin conversiones de unidades aquí.
8. **Resultados.** Asegúrate de que `RawResults`, `costs.parquet`, los KPIs y el Sankey lo recogen (vector y categoría de coste correctos).
9. **UI.** Añade el formulario en la página Escenario y el color o etiqueta del vector o tecnología en `viz/`.
10. **Verificación.** Ejecuta `uv run ruff check . ; uv run mypy src ; uv run pytest`. Después, lanza el agente `milp-formulation-reviewer` sobre los ficheros cambiados y resuelve los hallazgos BLOQUEANTE e IMPORTANTE.
