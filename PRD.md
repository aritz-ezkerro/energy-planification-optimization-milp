# PRD — milp_energy

Versión 0.1 · 2026-11-27 · Estado: borrador aprobado (opciones recomendadas en todas las categorías)

## 1. Objetivo

Herramienta local que permite definir un sistema energético (edificio o distrito), sus demandas, tecnologías candidatas y precios, y obtener mediante optimización MILP la **configuración y operación de coste mínimo que cumple un objetivo de descarbonización**, con resultados auditables y comparables entre escenarios.

## 2. Usuarios

- **Principal:** técnico o investigador en energía, con conocimientos de modelado y uso básico de Python, que trabaja en local (Windows) en solitario o en un equipo pequeño.
- Sin autenticación ni multiusuario en el MVP.

## 3. Casos de uso del MVP

| ID | Caso de uso |
|---|---|
| UC-1 | Crear un proyecto y un escenario base desde una plantilla (edificio o distrito). |
| UC-2 | Cargar series horarias (demandas, perfiles FV, precios, factores de emisión, temperatura o COP) desde CSV o Excel y validarlas. |
| UC-3 | Seleccionar tecnologías del catálogo, indicar la capacidad existente y si son ampliables, y fijar límites. |
| UC-4 | Fijar el objetivo de descarbonización (tope anual de CO₂, precio de CO₂) y los parámetros económicos. |
| UC-5 | Lanzar la optimización en segundo plano, seguir su progreso o log y cancelarla. |
| UC-6 | Ver los resultados: capacidades óptimas, costes, emisiones, KPIs, Sankey, despacho y estado de carga. |
| UC-7 | Crear variantes del escenario base (overrides) y barridos paramétricos, y compararlos. |
| UC-8 | Diagnosticar un escenario infactible: qué bus y qué horas tienen déficit o exceso. |
| UC-9 | Exportar resultados (Excel, Parquet, `.lp`, manifest). |
| UC-10 | (v0.2, ADR 0008) Abrir un proyecto existente, crear uno nuevo o copiar uno de referencia, y fijar sus parámetros comunes (nombre, descripción, duración en años). |
| UC-11 | Gestionar escenarios (escenario actual obligatorio como referencia, crear, duplicar, editar, eliminar). |
| UC-12 | Introducir consumos por entidades (sector, tipo y número de edificios, cubierta, circuito y subtipos de edificio con su calefacción existente, ADR 0013) con vector, valor anual y perfil horario normalizado; la unión de vectores entre entidades se decide en el diseño (ADR 0009). |
| UC-13 | Agrupar y disolver vectores en el diseño del sistema para que varios consumos compartan un suministro. |
| UC-14 | Fijar restricciones por escenario: presupuesto de inversión, autosuficiencia eléctrica mínima, tope o reducción de CO₂. |
| UC-15 | Analizar la variabilidad de un parámetro (± %) y ver sus resultados por separado; comparar los escenarios simulados del proyecto. |

## 4. Alcance

### Dentro del MVP

- **Escalas:** edificio y distrito, con el mismo núcleo y plantillas distintas.
- **Tiempo:** un año tipo de 8760 pasos horarios, con previsión perfecta y determinista.
- **Decisiones:** dimensionado (inversión) y despacho a la vez. Brownfield: capacidad existente más ampliación opcional.
- **Vectores:** electricidad, calor de baja temperatura, frío y gas natural.
- **Espacio:** nodo único (*copper plate*) por escenario.
- **Tecnologías (tipos de componente):** importación y exportación de red eléctrica, suministro de gas, FV, eólica pequeña (perfil), bomba de calor (COP horario), caldera de gas, cogeneración, enfriadora eléctrica, batería, depósito térmico (calor y frío), resistencia eléctrica y demandas fijas.
- **MILP:** inversión no convexa (coste fijo + tamaño mínimo) y operación no convexa (carga mínima, arranques), activables por componente.
- **Objetivo:** minimizar el coste total anualizado (CAPEX anualizado + O&M fijo + coste variable + coste de CO₂).
- **Restricciones de descarbonización:** tope anual de CO₂eq.
- **Emisiones:** factor horario de la red y factores fijos de los combustibles. Solo operación (alcances 1 y 2).
- **Solver:** HiGHS (por defecto) y Gurobi (opcional).
- **Interfaz:** librería + CLI + Streamlit.
- **Persistencia:** carpeta de proyecto (YAML + Parquet) y registro de ejecuciones en SQLite.

### Fuera del MVP (ver `ROADMAP.md`)

Multinodo y redes, días tipo con `tsam`, multiperiodo de inversión, escala regional o nacional, H₂, biomasa, movilidad, CCS, tarifas con término de potencia, emisiones de ciclo de vida, multiobjetivo con Pareto, conectores automáticos de datos (PVGIS, ENTSO-E, ESIOS), editor gráfico de nodos, informe PDF y empaquetado como ejecutable.

## 5. Requisitos funcionales

| ID | Requisito |
|---|---|
| RF-01 | Un escenario se define en un único YAML validado contra el esquema de `docs/DATA_SCHEMA.md`. |
| RF-02 | Las series se importan desde CSV o Excel con la unidad en la cabecera (`demand_el [kW]`) y se guardan en Parquet en unidades internas. |
| RF-03 | Validación previa a la optimización (topología, rangos, series y unidades) con errores bloqueantes y mensajes accionables. |
| RF-04 | Compilación del escenario a `oemof.solph` y resolución con el solver configurado (gap, tiempo límite, hilos). |
| RF-05 | Holguras de déficit y exceso por bus, activables y penalizadas. Si se activan con valor > 0, el resultado queda marcado como "no físico". |
| RF-06 | Comprobación automática del balance por bus y paso de tiempo tras cada resolución. Si falla, la ejecución se marca como error. |
| RF-07 | KPIs: coste total y desglose, capacidades, CO₂ total y por fuente, LCOE y LCOH del sistema, autoconsumo, autosuficiencia, *curtailment* y horas equivalentes. |
| RF-08 | Gráficos: Sankey anual, despacho apilado por bus con selector de periodo, estado de carga, capacidades y costes. |
| RF-09 | Overrides de escenario (por ruta de campo) y barridos de un parámetro en lote, con tabla comparativa. |
| RF-10 | Ejecución en segundo plano, cancelable, con log en vivo. Varias ejecuciones en cola. |
| RF-11 | Cada ejecución persiste `manifest.json`, `model.lp`, `solver.log`, resultados en Parquet y `results.xlsx`. |
| RF-12 | Catálogo tecnológico editable (YAML) con unidad y fuente en cada valor. |

## 6. Requisitos no funcionales

| ID | Requisito |
|---|---|
| RNF-01 | Funciona en Windows 11 sin compilar nada: `uv sync` y listo. |
| RNF-02 | Tamaño objetivo: hasta ~50 componentes × 8760 h. LP < 1 min y MILP < 10 min con gap del 1 % en un portátil actual. |
| RNF-03 | Reproducible: las mismas entradas y versiones dan el mismo objetivo (dentro del gap). |
| RNF-04 | Núcleo desacoplado de la UI: todo lo que hace la UI se puede hacer desde la CLI o la API Python. |
| RNF-05 | Cobertura de tests ≥ 85 % en `domain/`, `compiler/` y `results/`. |
| RNF-06 | Textos de la UI y documentación en español. Código en inglés. |

## 7. Criterios de aceptación del MVP

1. Los casos de referencia RC-1 a RC-6 de `docs/VALIDATION_PLAN.md` pasan con las tolerancias definidas.
2. El proyecto demo de distrito (≈ 15 componentes, 8760 h, MILP) se resuelve en menos de 10 min con HiGHS y gap ≤ 1 %.
3. Un usuario puede completar UC-1 a UC-9 solo desde la UI de Streamlit.
4. Un escenario con demanda imposible de cubrir muestra en la UI el bus y las horas con déficit.

## 8. Preguntas abiertas (supuestos actuales entre paréntesis)

- **X.1** Caso de estudio real de referencia (por ahora: proyectos demo con datos sintéticos).
- **X.2** Tamaño máximo real esperado (por ahora: el de RNF-02).
- **X.3** Licencia (por ahora: privada, por decidir).
- **X.4** Prioridad de la primera entrega usable (por ahora: CLI + resultados en Excel antes que la UI; ver `ROADMAP.md`).
