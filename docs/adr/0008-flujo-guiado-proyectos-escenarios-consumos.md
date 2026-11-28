# ADR 0008 — Flujo guiado: proyectos, escenarios, consumos, agrupación de vectores y variabilidad

- Estado: aceptada · 2026-11-28
- Sustituye en parte a: ADR 0007 (los pasos y el diagrama siguen; cambian el orden de los pasos y el origen de las demandas)

## Contexto

La UI de ADR 0007 seguía organizada por ficheros (Proyecto → Entradas → Escenario → Ejecutar → Resultados / Comparar). Se pide un asistente de planificación:

Inicio → Mis proyectos → Proyecto → Escenarios → Consumos → Diseño del sistema → Restricciones → Variabilidad → Ejecutar → Resultados → Comparar escenarios.

Con estos requisitos:

- parámetros comunes del proyecto (nombre, descripción, duración en años) compartidos por todos los escenarios;
- un «Escenario actual» obligatorio, que es la referencia de las comparaciones;
- recoger primero las demandas (entidades × unidades iguales, agrupaciones, consumos con vector, valor anual y perfil normalizado) y diseñar después el suministro;
- agrupar y disolver vectores en el diseño sin perder datos;
- restricciones por escenario (presupuesto, autosuficiencia, reducción de CO₂);
- análisis de variabilidad de un único parámetro, con resultados asociados al escenario de origen;
- persistencia en `projects/` para cerrar y continuar.

## Decisión

1. **`project.yaml` esquema 2** (`workspace.ProjectSettings`): `name`, `description`, `lifetime` (años), `reference_scenario` y `scenarios` (título y descripción por id, en orden). Los proyectos anteriores se adaptan al abrirlos (`migrate_project`), sin borrar nada.
2. **El escenario sigue siendo `scenarios/<id>.yaml` (esquema 1)**, la única entrada del solver y de la CLI. Lo que solo necesita el asistente va en ficheros hermanos: `consumptions/<id>.yaml`, `diagrams/<id>.yaml` (que ya existía) y `variability/<id>.yaml`. Duplicar un escenario copia esos ficheros y su serie (`timeseries/<id>.parquet`), así que los escenarios son independientes. Los perfiles normalizados se comparten en `timeseries/profiles.parquet`.
3. **Duración del proyecto → P-ANN-PRJ.** La vida económica $N$ no es el horizonte simulado (sigue siendo un año de 8760 h): sustituye la anualidad P-ANN por una anualidad sobre $N$ con reposiciones y valor residual lineal. Para no duplicar el dato, `io` lo hereda de `project.yaml` al cargar cualquier escenario (`economics.project_lifetime`); un escenario puede fijarlo.
4. **Consumos → demandas.** Cada consumo genera un `Demand` con `profile: ts:<id>` y su columna horaria $A\cdot N\cdot p_t/\Delta t$ en la serie del escenario (`scenarios/consumptions.py`, puro). Las demandas generadas quedan bloqueadas en el diseño: se editan en Consumos. Las demandas de escenarios anteriores se importan como consumos con los mismos ids y valores.
5. **Entidad ≠ nodo.** Una entidad es organizativa: no crea buses ni red. Cada consumo nuevo llega con su propio bus; **agrupar vectores** (`diagram.merge_buses`) sustituye varios buses del mismo vector por un bus de grupo, que sigue siendo un balance del modelo de un solo nodo. El grupo guarda sus buses miembros y a dónde apuntaba cada conexión, así que **disolver** (`split_group`) lo restaura exactamente. En el editor: arrastrar un bus sobre otro y clic derecho → «Disolver agrupación» (y controles sin arrastrar).
6. **Restricciones nuevas** con formulación, comprobación V-* y caso de referencia: C-BUDGET (presupuesto de inversión inicial, V-BUDGET, RC-14), C-SS (autosuficiencia eléctrica mínima, igual a K-SS, V-SS, RC-15) y C-CO2-RED (reducción respecto a las emisiones del escenario actual, que se copian en el escenario: `co2_reference`). Un «nivel mínimo de autoconsumo» con la definición de K-SC (con $\max(0,\cdot)$ horario) no es lineal; se ofrece la autosuficiencia, que sí lo es.
7. **Variabilidad = un parámetro × un porcentaje** (`scenarios/variability.py`, puro). Cada caso se materializa al ejecutarlo como escenario completo en `scenarios/variability/<id>/<caso>.yaml` (con una copia escalada de la serie si hace falta) y se lanza con la cola de `jobs` de siempre; el registro lo asocia al escenario de origen por la carpeta y el nombre del caso (`variant`). Variantes y barridos por ruta (Fase 5) siguen disponibles como opción avanzada.
8. **UI.** Páginas en `app/views/` (no `pages/`: Streamlit ejecutaría directamente `pages/<x>.py` al recargar su URL, saltándose `st.navigation`). La barra lateral muestra el proyecto, el escenario de trabajo, los pasos con su estado (agrupados en proyecto / escenario / análisis) y el estado de guardado; cada página tiene «Anterior» y «Siguiente», bloqueado si el paso no está completo. El proyecto y el escenario abiertos viajan en la URL (`?proyecto=…&escenario=…`) para sobrevivir a una recarga. Cada formulario guarda al pulsar su botón: no hay estado sin guardar fuera de los formularios.
9. **Versión** única: `pyproject.toml` (0.2.0), leída con `importlib.metadata` (`api.app_version()` → `v.0.2`).

## Alternativas descartadas

- **Un único fichero de proyecto con todo** (escenarios, consumos y diseño): rompía la CLI, los demos y la reproducibilidad de cada escenario.
- **Entidades como nodos con red entre ellas:** sería multinodo (fuera del MVP, ADR 0001); la agrupación de vectores da la optimización conjunta que se pedía sin cambiar el modelo.
- **Variabilidad con overrides multiplicativos dentro de `overrides.py`:** no escala series ni consumos; materializar el caso reutiliza todo el pipeline sin tocar la carga de escenarios.
- **Anualizar sobre la duración del proyecto sin reposiciones ni valor residual:** con tecnologías de vidas distintas daría costes incoherentes; P-ANN-PRJ se reduce a P-ANN cuando $N$ es múltiplo de la vida útil.

## Consecuencias

- La CLI y los escenarios de esquema 1 siguen funcionando; un escenario cargado dentro de un proyecto con `lifetime` usa P-ANN-PRJ (cambia el coste anualizado de la inversión salvo que $N$ sea múltiplo de cada vida útil).
- El horizonte se muestra pero no se edita en la UI (8760 h).
- Los demos de `projects/` se adaptan (esquema 2) la primera vez que se abren desde la UI.
