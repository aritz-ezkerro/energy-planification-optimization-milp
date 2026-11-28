# Plan de validación — milp_energy

## 1. Niveles de test

| Nivel | Carpeta | Qué cubre | Solver |
|---|---|---|---|
| Unitario | `tests/unit/` | esquemas pydantic, conversión de unidades, importación de series (DST, 8784, NaN), anualidad, P-COP, overrides, arquitectura (imports) | no |
| Integración | `tests/integration/` | escenario YAML → resultados persistidos; holguras; registro de ejecuciones; CLI; páginas de Streamlit con `streamlit.testing.v1.AppTest` | sí |
| Referencia | `tests/reference_cases/` | casos con solución analítica conocida (§3) | sí |
| Propiedades | `tests/properties/` | invariantes con `hypothesis` (§4) | sí, `slow` |

Marcadores de pytest: `solver`, `slow`. La CI y los pre-commit rápidos ejecutan `-m "not slow"`.

## 2. Comprobaciones automáticas tras cada resolución (`results/checks.py`)

| ID | Comprobación | Tolerancia |
|---|---|---|
| V-BAL | Balance por bus y paso: $\lvert\sum in - \sum out + \sigma^- - \sigma^+\rvert$ | ≤ 1e-6 · máx(1, pico del bus) MW |
| V-STO | Evolución del almacenamiento coherente con C-STO-1 recalculada fuera del solver | ≤ 1e-6 · máx(1, capacidad) MWh |
| V-CYC | Nivel final = nivel inicial | ≤ 1e-6 · capacidad |
| V-CAP | $P_{f,t} \le \overline{P}_f(1+10^{-6})$ | – |
| V-CONV | Salidas de cada conversor = $\eta \cdot$ entrada (C-CONV) | ≤ 1e-6 · máx(1, pico) MW |
| V-FIX | Flujos fijos (demandas, renovables no curtailables) = perfil (C-FIX) | ≤ 1e-6 · máx(1, pico) MW |
| V-OBJ | Objetivo recalculado desde los resultados (costes de `costs.parquet`) = objetivo del solver | ≤ 1e-6 relativo |
| V-CO2 | Emisiones recalculadas ≤ tope (efectivo, con C-CO2-RED) | ≤ 1e-6 relativo |
| V-BUDGET | Inversión inicial recalculada (capacidad nueva × CAPEX + costes fijos de lo instalado) ≤ presupuesto (C-BUDGET) | ≤ 1e-6 · máx(1, B) |
| V-SS | Importación ≤ (1 − s) · consumo eléctrico, recalculado desde los flujos (C-SS) | ≤ 1e-6 · máx(1, consumo) |
| V-SLACK | Holgura total > 1e-6 MWh → estado `succeeded_with_slack` (informativa, no hace fallar la ejecución) | – |

Todas salvo V-SLACK son **fatales** (`results.FATAL_CHECKS`): si falla una, la ejecución se marca como `failed` (posible error del compilador) y se conservan todos los ficheros para depurar.

## 3. Casos de referencia (solución analítica)

Parámetros redondos y `mip_gap = 0`. Cada caso es un test de Python en `tests/reference_cases/test_rc*.py`. El escenario se construye en modo programático (unidades internas) con `tests/reference_cases/helpers.py`, y la derivación de la solución esperada va en el docstring del test. `helpers.solve` exige validación sin errores y ejecuta todas las comprobaciones V-* tras resolver. Para que el coste anualizado de una tecnología sea exactamente el CAPEX indicado, los casos usan $r = 0$, vida útil de 1 año y `fom` 0 (`UNIT_ANNUITY`).

| ID | Sistema | Solución esperada |
|---|---|---|
| **RC-1** Solo red | Demanda eléctrica constante de 1 MW, importación a 100 EUR/MWh, ef = 0.2 t/MWh | Coste = 876 000 EUR; CO₂ = 1752 t |
| **RC-2** Umbral FV | RC-1 + FV invertible (máx. 5 MW, curtailable) con perfil de 0.5 en las horas pares y 0 en las impares, exportación a 0, CAPEX anualizado + O&M = $A$ EUR/(MW·a). Ahorro por MW mientras $0.5\,X \le 1$: 4380 · 0.5 · 100 = 219 000 EUR/(MW·a) | Si $A$ < 219 000 → FV = 2 MW (cubre exactamente 1 MW en las horas con sol; el excedente no tiene valor); si $A$ > 219 000 → 0. Se prueban $A$ = 150 000 y 250 000 |
| **RC-3** Arbitraje batería | 48 h con 2 precios alternos cada 12 h (20 y 200 EUR/MWh), batería con η_c = η_d = 0.9, autodescarga 0, min_soc 0, capacidad fija 1 MWh y C-rate 1; sin demanda; importación y exportación al mismo precio horario | Un ciclo completo por cada bloque barato→caro: entra 1/0.9 MWh y sale 0.9 MWh. Beneficio por ciclo = 200·0.9 − 20/0.9 = 157.78 EUR; en 48 h, 2 ciclos → −315.56 EUR de coste |
| **RC-4** Bomba de calor vs caldera | Demanda de calor de 1 MW constante; electricidad a 100 EUR/MWh y COP = 3 (33.3 EUR/MWh_th); gas a 40 EUR/MWh y η = 0.9 (44.4 EUR/MWh_th); capacidades existentes de 1 MW | Todo el calor con la bomba de calor. Variante con gas a 25 EUR/MWh (27.8): todo con caldera. Variante con tope de CO₂ que obliga a usar la bomba de calor: se verifica el valor del tope alcanzado |
| **RC-5** Carga mínima | Demanda de calor de 0.2 MW en las horas impares y 1 MW en las pares; caldera A de 1 MW con min_load 0.5 (más barata) y caldera B de respaldo sin carga mínima (más cara); sin almacenamiento ni salida de excedentes | En las horas de 0.2 MW, A está apagada ($u=0$) y cubre B; en las de 1 MW, A está encendida a plena carga. Comprueba las binarias C-OP-NC |
| **RC-6** Infactible → holgura | 48 h. Demanda de 6 MW durante 10 h concretas y red limitada a 5 MW, sin más tecnologías | Con holgura: déficit = 1 MW exactamente en esas 10 h y objetivo con 10 MWh·$M^{slack}$. Con holgura desactivada y `auto_retry`: se resuelve de nuevo con holgura (`retried_with_slack`). Sin holgura ni reintento: `InfeasibleModelError` que indica cómo activar la holgura para diagnosticar |
| **RC-7** Inversión no convexa | Como RC-2 con coste fijo $F$ o tamaño mínimo | $F$ = 100 000 → se instalan 2 MW (838 000 €); $F$ = 200 000 → no se instala (876 000 €); tamaño mínimo de 3 MW sin coste fijo → no se instala (un LP instalaría 2 MW) |
| **RC-8** CHP | 48 h. CHP de 1 MW eléctrico con η_el = 0,38 y η_th = 0,47, única fuente de calor; demanda de calor = 0,47/0,38 MW, eléctrica = 1 MW; red a 200 €/MWh | La CHP produce exactamente 1 MW eléctrico y 0,47/0,38 MW de calor, y consume 1/0,38 MW de gas; coste = 48·20/0,38 € |
| **RC-9** Almacenamiento con inversión no convexa | Como RC-3 (48 h, $w$ = 48/8760) con energía invertible hasta 5 MWh, CAPEX de 1000 €/MWh y 500 €/MW (descarga, C-rate 1) y coste fijo $F$ | $F$ = 1000 → se instalan 5 MWh y el objetivo es −5·315,56 + (5·1500 + 1000)·$w$ = −1531,20 €. $F$ = 400 000 → no se instala (objetivo 0), aunque un LP sí lo haría |
| **RC-10** Arranques | 48 h. Calor de 1 MW en 4 bloques de 6 h separados por 6 h sin demanda; caldera A (η 0,9, min_load 0,5, 10 €/arranque) y caldera B de respaldo (η 0,5); gas a 30 €/MWh | A arranca 4 veces (también en $t=0$, porque $u_{-1}=0$) y el coste es 4·(6·30/0,9 + 10) = 840 €. Con `max_startups` 547/año → ⌈547·48/8760⌉ = 3 arranques: un bloque lo cubre B y el coste es 990 € |
| **RC-11** CHP con inversión no convexa | Como RC-8, pero la CHP es invertible (máx. 3 MW, CAPEX 100 000 €/MW, coste fijo $F$, min_load 0,4, 50 €/arranque), con caldera de respaldo (η 0,9) | $F$ = 50 000 → se instala 1 MW, que funciona a plena carga, con un arranque: 2526,32 + 150 000·$w$ + 50 €. $F$ = 2·10⁶ → no se instala: red + caldera = 10 919,30 € |
| **RC-13** Duración del proyecto (P-ANN-PRJ) | 24 h. Fuente firme (perfil 1) invertible de 1000 €/MW, vida útil 20 a, fom 0, $r$ = 5 %, que debe cubrir 1 MW | Objetivo = 1000·$a^{prj}$·$w$ para $N$ = —, 10 y 40 a; además, identidades de P-ANN-PRJ: $N=n$, $N=k\,n$ y $r=0$ dan P-ANN, y dos valores calculados a mano ($n$=20, $N$=10; $n$=15, $N$=20) |
| **RC-14** Presupuesto (C-BUDGET) | 48 h. Red a 100 €/MWh, demanda de 1 MW, FV (CF 0,5 en horas pares) a 100 000 €/MW con vida 1 a y $r$=0 | Sin presupuesto se instalan 2 MW; con $B$ = 150 000 € se instalan 1,5 MW, la inversión es exactamente $B$ y el objetivo 4800 − 1,5·1200 + 150 000·$w$ |
| **RC-15** Autosuficiencia (C-SS) | Como RC-14 con FV a 300 000 €/MW (no rentable) | Sin objetivo no se instala; con $s^{min}$ = 25 % la importación queda en 36 MWh, se instala 1 MW y el objetivo es 3600 + 300 000·$w$ |
| **RC-12** Holgura frente a inversión | 8760 h. Demanda de 1 MW con un pico de 2 MW en una hora, red limitada a 1 MW y un generador invertible (perfil 1 solo en esa hora) con 150 000 €/(MW·a) | Con la configuración por defecto (holgura desactivada y `auto_retry`) se instala 1 MW y el coste es 1 026 000 €, sin holgura. Con la holgura activada desde el inicio, el solver prefiere la holgura (10⁵ €), y por eso la validación lo avisa |

## 4. Propiedades (`hypothesis`, problemas pequeños de 48 h y LP)

- **PR-1:** subir el precio de CO₂ nunca aumenta las emisiones óptimas (LP, gap 0).
- **PR-2:** endurecer el tope de CO₂ nunca reduce el coste óptimo.
- **PR-3:** escalar todas las demandas y capacidades máximas por $k$ escala el objetivo por $k$ (homogeneidad, sin costes fijos).
- **PR-4:** con holgura desactivada, cualquier escenario generado factible cumple V-BAL.

Implementación: `tests/reference_cases/test_pr_properties.py`, con 25 ejemplos por propiedad y `derandomize=True` para que sean reproducibles.
- **Sistema generado:** red y gas con precios y factores de emisión aleatorios; FV, batería y bomba de calor invertibles (convexas, sin costes fijos); caldera existente; demandas eléctrica y térmica aleatorias. Puede llegar a cero emisiones, así que cualquier tope ≥ 0 es factible sin holgura.
- **PR-2:** usa topes que son fracciones de las emisiones sin tope.
- **PR-3:** escala por $k$ las demandas, las capacidades máximas y la existente.
- **Comprobaciones comunes:** cada resolución pasa todas las V-*, sin holgura y sin binarias.
- **Tolerancia:** relativa de 10⁻⁶ (PR-3: 10⁻⁵).

## 5. Diagnóstico de infactibilidad (flujo)

1. `validation` previa: demanda pico frente a la suma de capacidades máximas posibles por bus; buses sin fuente o sin sumidero; series fuera de rango.
2. Si el solver devuelve infactible con la holgura desactivada → se vuelve a resolver automáticamente con la holgura activada (si `solver.slack.auto_retry: true`, por defecto) y se informa de qué buses y horas tienen holgura.
3. Si se usa Gurobi, opción de calcular el IIS y traducir los nombres de las restricciones de Pyomo a los ids de componente.

## 6. Rendimiento (benchmark, no bloqueante)

`tests/benchmarks/` con los proyectos demo de edificio y distrito (8760 h, datos sintéticos de `scenarios/templates.py`): se registran el tiempo y el gap en `tests/benchmarks/benchmarks.csv` (local, no versionado) para detectar regresiones de rendimiento. Están excluidos de la ejecución por defecto y se lanzan con `uv run pytest -m benchmark`. Límites: < 10 min y gap ≤ 1 %.
