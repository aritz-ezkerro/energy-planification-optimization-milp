# Resumen metodológico — milp_energy

<!-- BEGIN RESUMEN METODOLOGICO -->

## 1. Objetivo metodológico

Determinar, para un edificio o un distrito, la combinación de tecnologías de mínimo coste total anualizado y su operación hora a hora durante un año: qué capacidades instalar (FV, bomba de calor, almacenamiento…) y cómo despacharlas para cubrir las demandas de electricidad, calor y frío. Se respetan los límites físicos y, opcionalmente, un tope de emisiones de CO₂. El problema se formula como un **programa lineal entero mixto (MILP)** y se resuelve con un solver de optimización. Después se verifica físicamente la solución y se calculan los indicadores.

## 2. Flujo metodológico general

```text
FASE 1. Definición del sistema y del escenario
            ↓
FASE 2. Datos de entrada (series horarias + catálogo tecnológico) en unidades internas
            ↓
FASE 3. Validación previa del escenario
            ↓
FASE 4. Preprocesado (anualidad, COP, prorrateo w)
            ↓
FASE 5. Formulación MILP (objetivo + restricciones)
            ↓
FASE 6. Resolución ──(infactible)──► reintento con holguras ──► diagnóstico
            ↓
FASE 7. Verificación física posterior (V-*)
            ↓
FASE 8. Indicadores (K-*) y asignación de costes
            ↓
FASE 9. Análisis de escenarios: variantes y barridos (fases 1-8 por escenario) y comparación (K-ABAT)

FASE 10 (transversal). Validación del método: casos analíticos (RC-*), propiedades (PR-*) y benchmarks
```

## 3. Desarrollo por fases

### FASE 1. Definición del sistema y del escenario

**Objetivo:** describir el sistema energético como una red de nodos.

**Procedimiento:** se definen los **buses** (nodos de balance), cada uno con un vector energético (electricidad, calor de baja temperatura, frío, gas natural). Después se conectan los **componentes**: importación y exportación de red, suministro de combustible, renovables, conversores (bomba de calor, caldera, resistencia, enfriadora, CHP), almacenamientos y demandas. A cada componente se le asigna una capacidad existente, o invertible hasta un máximo, y opcionalmente una operación on/off con carga mínima y arranques. Por último se fijan el horizonte (8760 pasos de 1 h), la tasa de descuento $r$, el precio del CO₂ y el tope anual de emisiones.

**Proyecto y escenarios (ADR 0008):** un proyecto fija los parámetros comunes (nombre, descripción y duración en años) y contiene varios escenarios, uno de ellos el «Escenario actual», que es la referencia de las comparaciones. En cada escenario, primero se recogen los **consumos** (entidades que representan $N$ unidades iguales, con consumos de un vector, un valor anual $A$ por unidad y un perfil horario normalizado $p_t$, $\sum p_t = 1$), que generan demandas $D_t = A N p_t/\Delta t$; después se diseña el suministro. Cada consumo llega con su propio bus, y varios buses del mismo vector se pueden **agrupar** en uno (o disolver el grupo) para que compartan un sistema; sigue siendo un modelo de un solo nodo.

**Información utilizada:** escenario YAML definido por el usuario (o generado por el asistente). Cada magnitud lleva su unidad explícita.

**Variantes y barridos:** un escenario derivado declara un escenario `base` y lo modifica por rutas de campo, p. ej. `constraints.co2_cap` o `components[pv].capacity.max`:
- una **variante** aplica un conjunto de cambios;
- un **barrido** genera un escenario por cada valor de un parámetro.

Cada escenario derivado se resuelve a un escenario completo antes de la fase 2, así que sigue exactamente el mismo método que el base.

**Resultado:** sistema completamente especificado, con referencias a series temporales y a tecnologías del catálogo.

**Continuidad:** las referencias se resuelven con los datos de la fase 2.

### FASE 2. Datos de entrada y normalización de unidades

**Objetivo:** reunir los datos horarios y tecnoeconómicos en un sistema de unidades único.

**Procedimiento e información:**

- **Series horarias:**
  - Contenido: precios de importación y exportación, factor de emisión de la red, factor de capacidad FV, temperatura exterior y demandas.
  - Procedencia: el usuario las aporta en CSV o Excel, con la unidad en la cabecera.
  - Transformaciones al importar:
    - conversión a unidades internas con *pint*;
    - localización de marcas horarias y cambio de hora;
    - eliminación del 29 de febrero en años de 8784 h (P-LEAP);
    - huecos rechazados o, si se pide, interpolados linealmente.
  - Cada columna guarda su unidad original y su fuente.
- **Catálogo tecnológico:** CAPEX, O&M fijo (fracción del CAPEX por año), coste variable, vida útil, eficiencias, C-rate, autodescarga y parámetros de Carnot. Los **valores actuales son provisionales**: órdenes de magnitud que hay que contrastar, por ejemplo con *DEA Technology Data*. Cada componente puede sobrescribirlos (*overrides*), y un proyecto puede usar su propia copia del catálogo con valores revisados.
- **Proyectos demo:** usan series **sintéticas**, deterministas (semilla 42) y de clima mediterráneo. La temperatura y la FV siguen ciclos estacionales y diarios con ruido. La demanda de calor es proporcional a $\max(0, 17-T)$ y la de frío a $\max(0, T-23)$. El precio de importación es el precio mayorista más 60 €/MWh de peajes, y el de exportación, el mayorista.

**Unidades internas fijas:** MW, MWh, EUR, tCO₂eq, EUR/MWh, tCO₂eq/MWh y EUR/MW. Fuera de la entrada y la salida no hay conversiones.

**Resultado:** escenario, series y catálogo coherentes, en unidades internas.

### FASE 3. Validación previa

**Objetivo:** detectar errores e infactibilidades evidentes antes de optimizar.

**Criterios:** los errores se acumulan y se devuelven todos juntos.

- **Topología:**
  - identificadores únicos;
  - buses existentes y del vector correcto;
  - ningún bus sin fuente o sin sumidero.
- **Datos:**
  - tecnologías con todos sus campos;
  - columnas presentes, con la unidad esperada, sin huecos y del número de pasos del escenario;
  - rangos físicos: factor de capacidad en [0, 1], COP en [1, 10], factor de emisión en [0, 2] t/MWh, precio en [−500, 5000] €/MWh y temperatura en [−40, 50] °C.
- **Coherencia del modelo:**
  - capacidad mínima ≤ máxima;
  - limitaciones del formulador (una inversión no convexa no admite capacidad existente);
  - penalización de holgura ≥ 10 × el mayor coste variable;
  - exportación pagada por encima del coste de importación (precio + CO₂) sin límite de potencia: error, porque el modelo sería no acotado.
- **Avisos:** demanda punta por encima de la oferta máxima posible del bus.

**Resultado:** escenario apto para formular, o informe de problemas.

### FASE 4. Preprocesado

**Objetivo:** convertir los parámetros a la forma que necesita el modelo.

**Fórmulas:**

- **Factor de anualidad (P-ANN):** $a = \dfrac{r(1+r)^n}{(1+r)^n-1}$ (si $r=0$: $1/n$), con $n$ la vida útil en años.
- **Duración del proyecto (P-ANN-PRJ):** con duración $N$ (heredada de `project.yaml`), la inversión se repone cada $n$ años dentro de $N$ y la parte no usada de la última unidad se descuenta como valor residual lineal: $a^{prj} = \big[\sum_{k=0}^{K}(1+r)^{-kn} - \tfrac{(K+1)n-N}{n}(1+r)^{-N}\big]\,a(r,N)$. Con $N$ múltiplo de $n$ o $r=0$ coincide con P-ANN. No cambia el horizonte simulado (un año).
- **COP horario de la bomba de calor (P-COP):** $COP_t = \eta^{Carnot}\,\dfrac{T^{sink}+273.15}{T^{sink}-T^{ext}_t}$, acotado a $[1, COP^{max}]$. Si el usuario da una serie de COP, se usa esa.
- **Prorrateo (W-PRORATE):** $w = |T|\,\Delta t/8760$. Los costes anuales (capital, O&M fijo y coste fijo de inversión) y el tope de CO₂ se multiplican por $w$, y el máximo de arranques anual pasa a $\lceil w\,N^{start}\rceil$. Con un año completo, $w=1$.

**Resultado:** costes anualizados y prorrateados, eficiencias horarias y perfiles por flujo.

### FASE 5. Formulación MILP

**Objetivo:** expresar la decisión de inversión y de operación como un problema de optimización.

**Variables:**

- flujos horarios $P_{f,t}$ (MW);
- capacidades nuevas $\hat P_f$ y $\hat E_s$;
- binarias de instalación $y_f$, de estado on/off $u_{f,t}$ y de arranque $v_{f,t}$;
- energía almacenada $E_{s,t}$;
- holguras $\sigma^{\pm}_{b,t}$, solo si están activas.

**Función objetivo:**

$$\min Z = \sum_f\big[(a\,c^{capex}+c^{fom})\hat P_f + a\,c^{fix}y_f\big]w + \sum_{t,f}(c^{var}_{f,t}+p^{CO_2}e_{f,t})P_{f,t}\Delta t + \sum_{t,f}c^{start}_f v_{f,t} + \sum_{t,b}M^{slack}(\sigma^-_{b,t}+\sigma^+_{b,t})\Delta t$$

El término de capital tiene la misma forma para la energía de los almacenamientos. El O&M de la capacidad existente (O-FOM-EX) es constante: se suma después y no influye en la decisión.

**Restricciones principales:**

| ID | Expresión |
|---|---|
| C-BAL | $\sum_{in}P - \sum_{out}P + \sigma^- - \sigma^+ = 0$ por bus y hora |
| C-CONV | $P_{out,t} = \eta_t\,P_{in,t}$ (la CHP con dos salidas acopladas) |
| C-CAP / C-FIX | $P_{f,t}\le \overline{P}_f\,\pi_{f,t}$ (renovables con vertido) o $P_{f,t}=\overline{P}_f\,\pi_{f,t}$ (demandas y renovables fijas) |
| C-INV / C-INV-NC | $0\le\hat P_f\le\overline{P}^{max}_f$; si hay tamaño mínimo o coste fijo: $\overline{P}^{min}_f y_f\le\hat P_f\le\overline{P}^{max}_f y_f$ |
| C-OP-NC | $\underline{u}_f\overline{P}_f u_{f,t}\le P_{f,t}\le\overline{P}_f u_{f,t}$; $v_{f,t}\ge u_{f,t}-u_{f,t-1}$ con $u_{f,-1}=0$ |
| C-STO | $E_{t}=E_{t-1}(1-\lambda)^{\Delta t}+\eta^c P^c_t\Delta t - P^d_t\Delta t/\eta^d$; $\underline e\,\overline E\le E_t\le\overline E$; ciclo anual cerrado $E_{T-1}=E_{-1}$; potencia = C-rate × energía |
| C-CO2 | $\sum_{t,f}e_{f,t}P_{f,t}\Delta t\le w\,\overline E^{CO_2}$; con reducción $\rho$ frente al escenario actual (C-CO2-RED), el tope es $\min(\overline E^{CO_2}, (1-\rho)E^{ref})$ |
| C-BUDGET | $\sum c^{capex}\hat P + \sum c^{fix} y \le B$ (inversión inicial, sin anualizar) |
| C-SS | importación de red $\le (1-s^{min})\times$ consumo eléctrico (demandas + conversores), es decir, K-SS $\ge s^{min}$ |

**Criterios:**

- Una inversión es **no convexa** (binaria $y_f$) solo si tiene tamaño mínimo o coste fijo.
- Las binarias de operación solo existen si el usuario las pide.
- Toda inversión tiene un máximo finito, del que se derivan los big-M.

**Herramienta:** *oemof.solph* traduce la red y las restricciones a un modelo Pyomo. El tope de CO₂ se añade como restricción propia.

### FASE 6. Resolución

**Objetivo:** obtener la solución óptima, o la mejor posible, con su gap.

**Procedimiento:**

1. Se resuelve con **HiGHS**, o con Gurobi si está disponible. Por defecto, el gap MIP es del 1 % y el límite de tiempo de 600 s.
   - **Arranque MIP (S-WARM)**, solo si hay binarias on/off:
     - primero se resuelve la relajación LP;
     - las binarias se redondean: $u_t=1$ si $P^{LP}_t>0$ y $P^{LP}_t\ge \tfrac12\,\underline u\,\overline P^{LP}$; los arranques se derivan de $u$, y las inversiones binarias valen 1 si $\hat P^{LP}>0$;
     - HiGHS recibe esos valores como solución inicial, completa el resto con un LP y resuelve el MILP.

     No cambia el óptimo, solo la rapidez con que se alcanza y se demuestra.
2. Las **holguras** están desactivadas por defecto. Su penalización solo domina los costes variables, no los de inversión, así que con holguras activas el optimizador podría preferirlas a invertir.
3. Si el modelo es **infactible**, se reintenta automáticamente con holguras en todos los buses. Esa segunda resolución localiza qué buses y horas carecen de energía o tienen energía de sobra.
4. Un modelo no acotado, o sin solución dentro del límite de tiempo, se notifica como error.

**Resultado:** flujos, capacidades, contenidos de almacenamiento, binarias, objetivo, cota y gap. Si el solver para antes de alcanzar el gap objetivo, la ejecución se marca `succeeded_suboptimal`.

### FASE 7. Verificación física posterior

**Objetivo:** comprobar, de forma independiente del formulador, que la solución es físicamente correcta.

**Procedimiento:** se recalcula la física a partir de los resultados.

| ID | Comprobación | Tolerancia |
|---|---|---|
| V-BAL | balance de cada bus | 1e-6 · máx(1, pico) |
| V-STO / V-CYC | evolución del almacenamiento y ciclo cerrado | 1e-6 · máx(1, capacidad) |
| V-CAP | flujos dentro de su capacidad | – |
| V-CONV / V-FIX | conversión con $\eta$ y perfiles fijos | 1e-6 · máx(1, pico) |
| V-OBJ | objetivo recalculado = objetivo del solver | 1e-6 relativo |
| V-CO2 | emisiones ≤ tope | 1e-6 relativo |
| V-BUDGET / V-SS | inversión ≤ presupuesto; importación ≤ (1 − s)·consumo | 1e-6 relativo |
| V-SLACK | holgura total ≤ 1e-6 MWh (informativa) | – |

**Criterio:** cualquier fallo, salvo V-SLACK, invalida la ejecución (`failed`). Si V-SLACK falla, la solución se marca como «no física» (`succeeded_with_slack`).

### FASE 8. Indicadores y asignación de costes

**Objetivo:** traducir la solución en indicadores de decisión.

**Procedimiento:**

- **Desglose de costes** por componente y tipo (capex, fom, var, co2, arranques, holgura). La suma, sin holgura y sin O-FOM-EX, reproduce el objetivo.
- **K-COST** $= Z - $ O-SLACK $+$ O-FOM-EX. Se da en el horizonte y anualizado ($/w$).
- **K-CO2:** $\sum e\,P\,\Delta t$, por fuente.
- **K-LCOE / K-LCOH (método de la energía):** $\lambda_b U_b = C_b + \sum_k s_{k,b}\sum_i\lambda_i E_{i\to k}$.
  - $U_b$: energía retirada del bus por demandas y conversores.
  - $C_b$: costes propios asignados por energía entregada.
  - $s_{k,b}$: reparto de las salidas del conversor $k$.
  - $E_{i\to k}$: entrada del conversor $k$ desde el bus $i$.
  - Cumple $\sum_b\lambda_b D_b =$ K-COST.
- **Autoconsumo:** K-SC $=\sum\max(0,G_t-X_t)/\sum G_t$.
- **Autosuficiencia:** K-SS $=1-$ importación / consumo eléctrico total.
- **Vertido** (K-CURT), **horas equivalentes** (K-FLH, anualizadas) y **holgura por bus** (K-SLACK).

**Resultado:** capacidades óptimas, despacho horario, costes, emisiones e indicadores. Se guardan junto con un manifiesto (hash de las entradas, versiones, estado, gap) que permite reproducir la ejecución.

### FASE 9. Análisis de escenarios y comparación

**Objetivo:** cuantificar cómo cambian la solución y su coste al variar un supuesto (precio o tope de CO₂, límites de capacidad, precios…).

**Procedimiento:**

1. Cada variante o punto de barrido se optimiza por separado con las fases 1 a 8, sin compartir información entre ellos.
2. Se comparan sus KPIs, sus capacidades y sus costes anualizados por tipo.
3. Respecto a una ejecución de referencia, se calcula el **coste de abatimiento (K-ABAT)**: $\dfrac{C_s - C_{ref}}{E_{ref} - E_s}$ (EUR/tCO₂eq).
   - $C$ es el K-COST anualizado **sin el término O-CO2**, para que ejecuciones con precios de CO₂ distintos comparen solo el coste de los recursos.
   - $E$ es el K-CO2 anualizado.
   - Queda indefinido si $|E_{ref}-E_s|\le 10^{-6}$ t.

**Variabilidad (ADR 0008):** un caso cambia un único parámetro (precio, consumo, CAPEX, capacidad, CO₂…) en un porcentaje; se resuelve como un escenario completo y sus KPIs se comparan con el resultado base del escenario de origen. La comparación de escenarios del proyecto usa la última ejecución válida de cada uno, con el escenario actual como referencia de K-ABAT.

**Resultado:** una tabla comparativa de escenarios y la relación coste–emisiones. Un barrido de precio de CO₂ da puntos de esa curva y sus costes de abatimiento medios.

### FASE 10 (transversal). Validación del método

**Objetivo:** demostrar que el modelo reproduce resultados conocidos.

**Procedimiento:** quince **casos de referencia** con solución analítica (RC-1 a RC-15), resueltos con gap 0 y con todas las V-* activas:

- solo red;
- umbral de rentabilidad FV;
- arbitraje con batería;
- bomba de calor frente a caldera, con tope de CO₂;
- carga mínima;
- infactibilidad y holgura;
- inversión no convexa;
- CHP acoplada;
- almacenamiento no convexo con $w<1$;
- arranques prorrateados;
- CHP invertible;
- holgura frente a inversión;
- duración del proyecto (P-ANN-PRJ);
- presupuesto de inversión;
- autosuficiencia mínima.

Además, una identidad de control para el método de la energía y **benchmarks** con los demos de 8760 h (objetivo: menos de 10 min y gap ≤ 1 %).

**Propiedades (PR-1 a PR-4):** se comprueban sobre sistemas LP aleatorios de 48 h, generados con *hypothesis* de forma reproducible (25 ejemplos por propiedad). Esos sistemas pueden llegar a cero emisiones, así que cualquier tope ≥ 0 es factible sin holgura.

- **PR-1:** subir el precio del CO₂ nunca aumenta las emisiones.
- **PR-2:** endurecer el tope nunca reduce el coste.
- **PR-3:** escalar por $k$ las demandas y todas las capacidades escala el objetivo por $k$ (tolerancia 10⁻⁵).
- **PR-4:** todo sistema factible cumple V-BAL sin holgura.

## 4. Fórmulas, criterios y herramientas (resumen)

| Elemento | Referencia |
|---|---|
| Notación completa, objetivo O-*, restricciones C-*, preprocesado P-*, W-PRORATE y KPIs K-* | `docs/MATH_FORMULATION.md` |
| Unidades, series, catálogo y ficheros de resultados | `docs/DATA_SCHEMA.md` |
| Comprobaciones V-*, casos RC-*, propiedades PR-* y benchmarks | `docs/VALIDATION_PLAN.md` |
| Variantes y barridos (rutas de override, puntos de un barrido) | `docs/DATA_SCHEMA.md` §3 |
| Decisiones (dominio propio compilado a solph, HiGHS, unidades fijas, holguras de diagnóstico) | `docs/adr/` |
| Herramientas | *oemof.solph* (formulación), Pyomo (modelo algebraico), HiGHS o Gurobi (MILP), *pint* (unidades) |

## 5. Resultado metodológico

La cadena completa está operativa, de los datos a los indicadores verificados: escenario → validación → preprocesado → MILP → resolución con reintento → verificación V-* → KPIs y resultados persistidos con manifiesto reproducible. Los quince casos analíticos se reproducen con precisión de 1e-9. El demo de edificio (8760 h) alcanza el óptimo con gap 0. El demo de distrito (8760 h, 8760 binarias de operación) también cumple el criterio: con el arranque MIP alcanza un gap del 0,006 % en menos de 10 min (sin él, se quedaba en el 1,76 % al agotar el tiempo). Si una ejecución para antes del gap objetivo, se marca como `succeeded_suboptimal`. Las propiedades PR-1 a PR-4 se cumplen en todos los ejemplos generados.

Un barrido de cinco precios de CO₂ (0 a 200 EUR/t) sobre el demo de distrito da resultados coherentes con la teoría:
- las emisiones bajan de forma monótona, de 2318 a 1280 tCO₂/a;
- el coste sin CO₂ sube de 1,137 a 1,208 M EUR/a;
- el coste de abatimiento medio respecto a 0 EUR/t crece de 23 a 69 EUR/t;
- el coste marginal entre dos puntos seguidos queda entre sus dos precios (p. ej. unos 124 EUR/t entre 100 y 150).

## 6. Aspectos pendientes

- Sustituir los valores provisionales del catálogo por datos con fuente verificada.
- Un barrido varía un solo parámetro cada vez: no hay barridos multiparámetro ni análisis de sensibilidad o de incertidumbre.
- Fuera del MVP: días tipo, multinodo y redes de calor, inversión multiperiodo, nuevos vectores, tarifas con término de potencia, frontera de Pareto coste–CO₂ y conectores de datos reales.

<!-- END RESUMEN METODOLOGICO -->
