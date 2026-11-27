# Plan de validación — milp_energy

## 1. Niveles de test

| Nivel | Carpeta | Qué cubre | Solver |
|---|---|---|---|
| Unitario | `tests/unit/` | esquemas pydantic, conversión de unidades, importación de series (DST, 8784, NaN), anualidad, P-COP, overrides, arquitectura (imports) | no |
| Integración | `tests/integration/` | escenario YAML → resultados persistidos; holguras; registro de ejecuciones; CLI | sí |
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
| V-OBJ | Objetivo recalculado desde los resultados (costes de `costs.parquet`) = objetivo del solver | ≤ 1e-6 relativo |
| V-CO2 | Emisiones recalculadas ≤ tope | ≤ 1e-6 relativo |
| V-SLACK | Holgura total > 1e-6 MWh → estado `succeeded_with_slack` y aviso en la UI | – |

Si falla V-BAL, V-STO, V-OBJ o V-CO2, la ejecución se marca como `failed` (posible error del compilador) y se conservan todos los ficheros para depurar.

## 3. Casos de referencia (solución analítica)

Todos con 8760 h salvo que se indique otra cosa, parámetros redondos y `mip_gap = 0`. Cada caso es un YAML en `tests/reference_cases/<id>/` más un `expected.yaml` con los valores y tolerancias.

| ID | Sistema | Solución esperada |
|---|---|---|
| **RC-1** Solo red | Demanda eléctrica constante de 1 MW, importación a 100 EUR/MWh, ef = 0.2 t/MWh | Coste = 876 000 EUR; CO₂ = 1752 t |
| **RC-2** Umbral FV | RC-1 + FV invertible (máx. 5 MW, curtailable) con perfil de 0.5 en las horas pares y 0 en las impares, exportación a 0, CAPEX anualizado + O&M = $A$ EUR/(MW·a). Ahorro por MW mientras $0.5\,X \le 1$: 4380 · 0.5 · 100 = 219 000 EUR/(MW·a) | Si $A$ < 219 000 → FV = 2 MW (cubre exactamente 1 MW en las horas con sol; el excedente no tiene valor); si $A$ > 219 000 → 0. Se prueban $A$ = 150 000 y 250 000 |
| **RC-3** Arbitraje batería | 48 h con 2 precios alternos cada 12 h (20 y 200 EUR/MWh), batería con η_c = η_d = 0.9, autodescarga 0, min_soc 0, capacidad fija 1 MWh y C-rate 1; sin demanda; importación y exportación al mismo precio horario | Un ciclo completo por cada bloque barato→caro: entra 1/0.9 MWh y sale 0.9 MWh. Beneficio por ciclo = 200·0.9 − 20/0.9 = 157.78 EUR; en 48 h, 2 ciclos → −315.56 EUR de coste |
| **RC-4** Bomba de calor vs caldera | Demanda de calor de 1 MW constante; electricidad a 100 EUR/MWh y COP = 3 (33.3 EUR/MWh_th); gas a 40 EUR/MWh y η = 0.9 (44.4 EUR/MWh_th); capacidades existentes de 1 MW | Todo el calor con la bomba de calor. Variante con gas a 25 EUR/MWh (27.8): todo con caldera. Variante con tope de CO₂ que obliga a usar la bomba de calor: se verifica el valor del tope alcanzado |
| **RC-5** Carga mínima | Demanda de calor de 0.2 MW en las horas impares y 1 MW en las pares; caldera A de 1 MW con min_load 0.5 (más barata) y caldera B de respaldo sin carga mínima (más cara); sin almacenamiento ni salida de excedentes | En las horas de 0.2 MW, A está apagada ($u=0$) y cubre B; en las de 1 MW, A está encendida a plena carga. Comprueba las binarias C-OP-NC |
| **RC-6** Infactible → holgura | Demanda de 6 MW durante 10 h concretas y red limitada a 5 MW, sin más tecnologías | Con holgura: déficit = 1 MW exactamente en esas 10 h; estado `succeeded_with_slack`. Sin holgura: `InfeasibleModelError` con un mensaje que menciona el bus `el` |
| **RC-7** Inversión no convexa | Como RC-2 con tamaño mínimo de FV de 2 MW y coste fijo | Comparación con la solución enumerada a mano (instalar 2 MW o 0) |

## 4. Propiedades (`hypothesis`, problemas pequeños de 48 h y LP)

- **PR-1:** subir el precio de CO₂ nunca aumenta las emisiones óptimas (LP, gap 0).
- **PR-2:** endurecer el tope de CO₂ nunca reduce el coste óptimo.
- **PR-3:** escalar todas las demandas y capacidades máximas por $k$ escala el objetivo por $k$ (homogeneidad, sin costes fijos).
- **PR-4:** con holgura desactivada, cualquier escenario generado factible cumple V-BAL.

## 5. Diagnóstico de infactibilidad (flujo)

1. `validation` previa: demanda pico frente a la suma de capacidades máximas posibles por bus; buses sin fuente o sin sumidero; series fuera de rango.
2. Si el solver devuelve infactible con la holgura desactivada → se vuelve a resolver automáticamente con la holgura activada (si `solver.slack.auto_retry: true`, por defecto) y se informa de qué buses y horas tienen holgura.
3. Si se usa Gurobi, opción de calcular el IIS y traducir los nombres de las restricciones de Pyomo a los ids de componente.

## 6. Rendimiento (benchmark, no bloqueante)

`tests/benchmarks/` con los proyectos demo de edificio y distrito: se registran el tiempo y el gap en `benchmarks.csv` para detectar regresiones de rendimiento.
