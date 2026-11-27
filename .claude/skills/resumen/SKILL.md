---
name: resumen
description: Documenta de forma breve, clara y en orden lógico la metodología de optimización energética de milp_energy (datos de entrada, preprocesado, formulación MILP, resolución, verificación física, KPIs y validación con casos analíticos). Genera o actualiza docs/resumen.md y sincroniza con CLAUDE.md solo el contexto metodológico esencial. Úsala cuando el usuario pida /resumen o un resumen metodológico del proyecto.
disable-model-invocation: true
---

# RESUMEN — Metodología de milp_energy

## 1. Objetivo

Reconstruir y documentar **solo la metodología** con la que milp_energy obtiene un plan óptimo de descarbonización de un sistema energético (edificio o distrito): qué información usa, en qué orden la transforma, qué modelo matemático resuelve, cómo verifica el resultado y qué indicadores produce.

No se documenta el desarrollo del software: ni el historial de fases del ROADMAP, ni commits, ni la estructura de módulos o la depuración, ni los tiempos de ejecución. Las fases del ROADMAP (0, 1, 2…) son fases de **desarrollo**, no fases metodológicas. No las mezcles.

Pregunta que responde el documento: **¿con qué datos, mediante qué transformaciones, con qué modelo y con qué criterios de verificación se obtienen las capacidades, el despacho, los costes y las emisiones óptimos?**

Requisitos: orden lógico, comprensible sin conocer el código, unos 5 minutos de lectura, fórmulas exactas y reproducible.

## 2. Fuentes que se deben consultar (en este orden)

1. `CLAUDE.md`: estado del proyecto, unidades internas y reglas no negociables.
2. `docs/MATH_FORMULATION.md`: **fuente de verdad** de conjuntos, parámetros, variables, objetivo (O-*), restricciones (C-*), preprocesado (P-*, W-PRORATE) y KPIs (K-*). Copia las fórmulas de aquí, no las reformules.
3. `docs/DATA_SCHEMA.md`: unidades, escenario, series temporales, catálogo y ficheros de resultados.
4. `docs/VALIDATION_PLAN.md`: comprobaciones posteriores a la resolución (V-*), casos de referencia RC-* y benchmarks.
5. `docs/adr/`: decisiones metodológicas (solver, unidades fijas, holguras…).
6. `src/milp_energy/catalog/data/technologies.yaml`: procedencia y carácter de los parámetros tecnológicos.
7. `src/milp_energy/scenarios/templates.py`: cómo se generan los datos sintéticos de los demos.
8. El código, **solo** si un procedimiento no queda claro en los documentos (p. ej. `validation/checks.py` para los criterios de validación previa y `results/kpis.py` para la asignación de costes).

Si un documento y el código discrepan, documenta lo que hace el código y señálalo en «Incidencias».

## 3. Esqueleto metodológico esperado

Adapta las fases a lo que realmente exista: no añadas fases que no estén implementadas y marca como pendientes las que solo estén planificadas. La secuencia de referencia es:

```text
1. Definición del sistema y del escenario (buses, vectores, componentes, horizonte, economía)
        ↓
2. Datos de entrada: series horarias, catálogo tecnológico y unidades
        ↓
3. Validación previa (topología, rangos, coherencia, factibilidad aparente)
        ↓
4. Preprocesado (anualidad, COP, prorrateo w, perfiles)
        ↓
5. Formulación MILP (objetivo O-*, restricciones C-*)
        ↓
6. Resolución (solver, gap, holguras y reintento ante infactibilidad)
        ↓
7. Verificación física posterior (V-*)
        ↓
8. Indicadores (K-*) y asignación de costes
        ↓
9. Validación de la metodología (casos analíticos RC-*, benchmarks)
```

La fase 9 es transversal: valida el método, no un escenario concreto. Represéntala como rama.

Para cada fase, usa exactamente estos apartados:

- **Objetivo**
- **Procedimiento**, en orden
- **Información utilizada**: fuente, tipo de dato y variables con sus unidades internas
- **Método aplicado**: técnica, fórmula con sus variables y unidades, herramienta (solo si interviene en el método, p. ej. HiGHS u oemof.solph) y criterios o parámetros
- **Resultado**
- **Continuidad**: qué recibe la fase siguiente

## 4. Información que se debe conservar

- **Unidades internas fijas:** MW, MWh, EUR, tCO2eq, EUR/MWh, tCO2eq/MWh, EUR/MW. La conversión se hace solo en la entrada y la salida.
- **Convención temporal:** paso de 1 h, flujos como potencias medias y $E = P\,\Delta t$.
- **Fórmulas clave**, con su ID:
  - anualidad (P-ANN), COP de Carnot (P-COP) y prorrateo $w$ (W-PRORATE);
  - objetivo completo (O-CAPEX, O-CAPEX-STO, O-FOM-EX, O-VAR, O-CO2, O-START, O-SLACK);
  - balance (C-BAL), conversión (C-CONV), capacidad (C-CAP, C-FIX), inversión (C-INV, C-INV-NC), operación on/off (C-OP-NC-1..3), almacenamiento (C-STO-1..4) y tope de CO₂ (C-CO2);
  - KPIs y método de la energía para LCOE y LCOH.
- **Criterios de decisión:**
  - cuándo una inversión es no convexa;
  - por qué la holgura está desactivada por defecto y solo se activa al reintentar un modelo infactible;
  - tolerancias de las comprobaciones V-* y cuáles son fatales;
  - gap MIP por defecto.
- **Procedencia de los datos:**
  - catálogo provisional (indica que sus valores son PROVISIONALES);
  - series sintéticas de los demos (indica que son sintéticas y con qué semilla);
  - series importadas por el usuario: transformaciones aplicadas (DST, 29 de febrero, unidades).
- **Limitaciones:**
  - las de solph 0.6 (capacidad existente con inversión no convexa);
  - un solo nodo y un solo año;
  - sin clustering.

No incluyas versiones de paquetes, rutas de módulos ni detalles de implementación que no cambien el método.

## 5. Documento de salida: `docs/resumen.md`

Un único fichero. Si ya existe, actualiza **solo** el bloque entre los delimitadores y conserva el contenido manual de fuera:

```markdown
<!-- BEGIN RESUMEN METODOLOGICO -->
...
<!-- END RESUMEN METODOLOGICO -->
```

Contenido del bloque, en este orden:

1. **Objetivo metodológico**
2. **Flujo metodológico general** (esquema en `text`)
3. **Desarrollo por fases** (estructura del §3)
4. **Fórmulas, criterios y herramientas** (tabla resumen de IDs con referencia a `MATH_FORMULATION.md`)
5. **Resultado metodológico**: qué produce una ejecución y qué garantías tiene (V-*, RC-*)
6. **Aspectos pendientes**: solo lo metodológico (p. ej. variantes y barridos, comparación de escenarios, parámetros reales del catálogo, multinodo o multiaño fuera del MVP)

Escribe en español y con LaTeX en las fórmulas (`$...$`). Las fórmulas deben coincidir con `MATH_FORMULATION.md`.

## 6. Sincronización con `CLAUDE.md`

Lee `CLAUDE.md` y añade o actualiza **solo** este bloque. Si ya existe, sustitúyelo y no toques nada más:

```markdown
<!-- BEGIN RESUMEN: CONTEXTO METODOLÓGICO -->

## Metodología del proyecto

[Objetivo metodológico en 2 líneas.]

### Secuencia metodológica
[Fases en una línea cada una.]

### Procedimientos y criterios esenciales
[Solo lo que no debe alterarse: unidades, objetivo con w, holgura desactivada por defecto,
V-* fatales, método de la energía.]

### Restricciones
[Limitaciones metodológicas vigentes.]

### Documentación
Consultar `docs/resumen.md` para conocer la metodología completa y actualizada.

<!-- END RESUMEN: CONTEXTO METODOLÓGICO -->
```

El bloque debe ser corto (≤ 25 líneas) y no duplicar las tablas de `MATH_FORMULATION.md`. Después de escribir, verifica que el bloque aparece una sola vez y que el resto de `CLAUDE.md` no ha cambiado (`git diff CLAUDE.md`).

## 7. Comprobaciones antes de terminar

- [ ] Las fases son metodológicas (no las fases del ROADMAP) y siguen la dependencia lógica.
- [ ] Cada fórmula coincide con `MATH_FORMULATION.md` y explica sus variables y unidades.
- [ ] Se distingue entre datos originales, transformados y sintéticos o provisionales.
- [ ] Se explican los criterios: inversión no convexa, holguras, tolerancias y gap.
- [ ] Lo implementado está separado de lo pendiente (consulta `ROADMAP.md` solo para esto).
- [ ] La lectura dura unos 5 minutos.
- [ ] `docs/resumen.md` y el bloque de `CLAUDE.md` están actualizados y verificados.

## 8. Respuesta al usuario

Devuelve solo esto, sin reproducir el documento:

1. **Documento metodológico:** ruta, fases documentadas y confirmación.
2. **Memoria metodológica:** ruta de `CLAUDE.md`, qué se incorporó y la verificación hecha.
3. **Estado metodológico:** última fase metodológica operativa, la que está en desarrollo y el siguiente paso.
4. **Incidencias:** solo las que afecten a la reconstrucción (discrepancias entre documentación y código, información que falte).
