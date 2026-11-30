# ADR 0010 — Lienzo libre para el diseño del sistema

- Estado: aceptada · 2026-11-30
- Sustituye en parte a: ADR 0007 (el diagrama sigue siendo la fuente de verdad; dejan de verse las tres columnas fijas y el gesto de reordenar)

## Contexto

El editor de ADR 0007 dibujaba tres columnas fijas (Tecnología | Bus | Consumos) y solo permitía reordenar dentro de cada una. Con unas decenas de bloques los enlaces se cruzaban y no se podía organizar el sistema como se entiende. Se pide un lienzo con tarjetas (logo y nombre), buses como nodos propios, puertos por vector y colocación libre.

## Decisión

1. **Se evoluciona el mismo componente** (`app/components/flow_editor.*`, `st.components.v2`, sin dependencias): posición libre, desplazamiento, zoom, «Ajustar a la vista» y «Reorganizar» (colocación automática por flujo de energía).
2. **Vectores.** Cada puerto tiene el color y la forma de su vector (electricidad círculo, calor cuadrado, gas triángulo, frío rombo). La dirección de una conexión entre bus y tecnología la deciden la tecnología y el vector, no el sentido en que se arrastra.
3. **Logos.** Los SVG aprobados de `design/iconos/` se copian a `app/assets/icons/`. `viz.icon_key` elige el logo por tipo, vector, tecnología y nombre; si no reconoce un combustible usa `supply`.
4. **La posición es estado visual del navegador**, no del proyecto: `localStorage`, con clave `<proyecto>/<escenario>` y las últimas posiciones del proyecto como respaldo para un escenario nuevo. Mover un bloque no relanza la app ni toca ficheros. El formato de `scenarios/diagrams/<nombre>.yaml` no cambia.

## Alternativas descartadas

- **Guardar las posiciones en `scenarios/diagrams/<nombre>.yaml`.** Es lo que haría falta para que viajaran con el proyecto, pero cambia su formato, `scenarios/diagram.py` y la API. Queda pendiente de decidirlo.

## Consecuencias

- Las posiciones se conservan al recargar en el mismo navegador y puerto; no pasan a otro equipo, y se pierden al borrar los datos del navegador, al renombrar el proyecto o el escenario, o (solo en el bloque afectado) al cambiar su id.
- `diagram.move_block` y el orden por columnas siguen en el modelo, pero la interfaz ya no los usa para colocar.
- `AppTest` no renderiza el componente: los gestos se comprueban a mano en un navegador.
