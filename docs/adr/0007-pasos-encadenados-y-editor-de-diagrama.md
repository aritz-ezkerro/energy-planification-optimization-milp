# ADR 0007 — Pasos encadenados en la UI y diagrama de flujo como editor del escenario

- Estado: aceptada · 2026-11-28 · parcialmente sustituida por ADR 0008 (orden de pasos, Entradas y origen de las demandas)

## Contexto

La UI tenía 7 páginas independientes (Proyecto, Series, Escenario, Catálogo, Ejecutar, Resultados, Comparar). Nada impedía, por ejemplo, abrir Escenario sin series. Además, buses, componentes y topología se editaban en tres pestañas separadas, y la topología era de solo lectura. Se pide:

- un flujo guiado en el que cada paso se desbloquee al completar el anterior;
- fusionar Series y Catálogo en un paso **Entradas**;
- un editor gráfico en el que el diagrama sea la fuente de verdad de buses, componentes y topología;
- valores por defecto con los que avanzar de un clic en cada paso.

## Decisión

1. **Pasos y bloqueo.** El orden es Proyecto → Entradas → Escenario → Ejecutar → Resultados / Comparar. `api.step_states` calcula el estado de cada paso desde los ficheros del proyecto (`pendiente | incompleto | completo`), junto con lo que falta y si está desbloqueado (`STEP_REQUIRES`).
   - No se guarda estado en `st.session_state`.
   - La huella de las entradas de cada paso completo se guarda en `<proyecto>/.steps.json` (no versionado). Así, un paso que deja de estar completo puede decir qué fichero ha cambiado.
   - La navegación de Streamlit queda oculta (`position="hidden"`). La barra lateral usa `st.page_link(disabled=..., help=...)`, y cada página repite la comprobación (`ui_state.require_step`) por si se entra por URL.
2. **Entradas** se considera completo cuando una tabla de series tiene una demanda (`demand_*`), un recurso (`*_cf`) y un precio (`price_*`), y el catálogo tiene al menos una tecnología válida. Si hay un escenario elegido, se miran su tabla y su catálogo.
3. **Diagrama.** `scenarios/diagram.py` (funciones puras) modela bloques en 3 columnas fijas (Tecnología | Bus | Consumos).
   - **Un bloque es un componente o un bus del YAML.** Una conexión es un campo de bus del componente (`bus`, `input`, `output`, `output_el`, `output_heat`). El esquema del escenario no cambia (`schema_version: 1`).
   - Lo que el YAML no puede guardar va a `scenarios/diagrams/<nombre>.yaml`: el orden de cada columna y los **borradores**, es decir, bloques sin conectar o que no pasan el esquema. Los borradores nunca llegan al YAML, que siempre pasa el esquema.
   - Una red que alimenta dos buses se representa con dos bloques (dos `grid_import`), igual que en el YAML.
4. **Editor.** Es un componente propio con `st.components.v2` en JS, sin dependencias ni compilación (`app/components/flow_editor.*`). No guarda estado del modelo: emite una acción por gesto (`add`, `select`, `move`, `connect`, `delete_block`, `delete_edge`, cada una con un `nonce`). Python la aplica y redibuja. Unos controles sin arrastrar («Editar sin arrastrar») dan las mismas operaciones para el teclado y para `AppTest`, que no renderiza componentes propios.
5. **Valores por defecto** en un único módulo, `milp_energy/defaults.py`: proyecto, importación, parámetros generales, solver y bloques del editor. El escenario por defecto es la plantilla `community`: viviendas y servicios, FV individual y comunal, batería, bomba de calor y caldera de gas. Cada paso tiene un botón «Restaurar valores por defecto» que pide confirmación.

## Alternativas descartadas

- **Usar `streamlit-flow` u otra librería de React Flow.** Añadía una dependencia y no impone las columnas fijas.
- **Dibujar con Graphviz y editar con formularios.** No permite arrastrar ni conectar.
- **Guardar el diagrama como un bloque nuevo del YAML.** Obligaba a cambiar el esquema y a migrar los escenarios.

## Consecuencias

- El YAML generado es idéntico al anterior. `tests/snapshots/community_base.yaml` y la ida y vuelta de las tres plantillas lo comprueban.
- Cambiar el `.js` o el `.css` del editor requiere reiniciar Streamlit, porque se leen al importar.
- `AppTest` no prueba el arrastre. La lógica está en Python y se prueba allí; el JS se verificó a mano en el navegador.
