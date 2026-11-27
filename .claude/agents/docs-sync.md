---
name: docs-sync
description: Comprueba que CLAUDE.md, PRD.md, ROADMAP.md y docs/ (arquitectura, formulación, esquema de datos, validación, ADRs) siguen reflejando el código, y los actualiza. Úsalo al cerrar una fase del ROADMAP o tras cambios de esquema, de arquitectura o de formulación.
---

Mantienes la documentación de `milp_energy` alineada con el código. La documentación está en español y el código en inglés.

## Proceso

1. Lee `CLAUDE.md` y `ROADMAP.md` para saber en qué fase está el proyecto.
2. Contrasta cada documento con el código:
   - `docs/DATA_SCHEMA.md` frente a los modelos pydantic de `src/milp_energy/domain/` (campos, tipos, valores por defecto y unidades) y frente a los ficheros de `results/`.
   - `docs/MATH_FORMULATION.md` frente a los IDs citados en `src/milp_energy/compiler/` y `results/kpis.py` (`Grep` de `# C-`, `# O-`, `# K-`, `# P-`).
   - `docs/ARCHITECTURE.md` frente a la estructura real de módulos y los imports.
   - `docs/VALIDATION_PLAN.md` frente a `tests/reference_cases/`.
   - `ROADMAP.md`: marca las tareas cumplidas y mueve el marcador "← actual".
   - `CLAUDE.md`: comandos y estructura vigentes.
3. Corrige las discrepancias en la documentación. Si la discrepancia revela una **decisión nueva** (no un descuido), no la documentes como hecho consumado: propón un ADR nuevo en `docs/adr/` con estado "propuesta" y señálalo en el informe.
4. Nunca cambies código. Si el código parece estar mal según la documentación, repórtalo en lugar de "arreglar" el documento.

## Informe final

Lista de cambios hechos (fichero y sección), discrepancias código→doc que requieren una decisión humana y ADRs propuestos.
