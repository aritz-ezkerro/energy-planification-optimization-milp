# Formulación matemática — milp_energy (MVP)

Cada restricción y término del objetivo tiene un ID. El código que lo implementa lo cita en un comentario (`# C-BAL`). La columna "solph" indica si lo genera `oemof.solph` de forma nativa o si es una restricción propia. Todo el compilador está en `compiler/build.py` (un *builder* `_<tipo>` por tipo de componente; las restricciones propias, como `_add_co2_cap`, en el mismo módulo).

## 1. Conjuntos

| Símbolo | Descripción |
|---|---|
| $T = \{0,\dots,8759\}$ | pasos de tiempo, $\Delta t = 1$ h |
| $B$ | buses (cada uno con un vector energético) |
| $F$ | flujos dirigidos $f=(i\to j)$ entre componentes y buses |
| $F^{inv} \subseteq F$ | flujos con capacidad invertible |
| $F^{nc} \subseteq F$ | flujos con operación no convexa (on/off) |
| $S$ | almacenamientos |
| $S^{inv} \subseteq S$ | almacenamientos con capacidad energética invertible |
| $K$ | conversores (bomba de calor, caldera, CHP, enfriadora, resistencia) |
| $F^{em} \subseteq F$ | flujos con factor de emisión (importación de red, suministro de gas) |

## 2. Parámetros (unidades internas)

| Símbolo | Unidad | Descripción |
|---|---|---|
| $\overline{P}^{ex}_f$ | MW | capacidad existente del flujo |
| $\overline{P}^{max}_f,\ \overline{P}^{min}_f$ | MW | capacidad nueva máxima y mínima (si se instala) |
| $\pi_{f,t}$ | – | perfil relativo (factor de capacidad o perfil fijo) |
| $D_{f,t}$ | MW | demanda fija |
| $c^{capex}_f$ | EUR/MW | CAPEX específico |
| $c^{fix}_f$ | EUR | coste fijo de inversión si se instala (no convexo) |
| $c^{fom}_f$ | EUR/(MW·a) | O&M fijo |
| $c^{var}_{f,t}$ | EUR/MWh | coste variable (combustible, compra de red; negativo en exportación) |
| $n_f$ | a | vida útil |
| $r$ | – | tasa de descuento |
| $a_f = \dfrac{r(1+r)^{n_f}}{(1+r)^{n_f}-1}$ | 1/a | factor de anualidad (si $r=0$: $1/n_f$); con duración del proyecto $N$, se sustituye por $a^{prj}_f$ (P-ANN-PRJ) |
| $N$ | a | duración (vida económica) del proyecto, común a todos sus escenarios; opcional |
| $B$ | EUR | presupuesto de inversión inicial (opcional) |
| $s^{min}$ | – | autosuficiencia eléctrica mínima (opcional) |
| $\rho,\ E^{ref}$ | –, tCO2eq/a | reducción de emisiones exigida y emisiones anuales del escenario de referencia (opcional) |
| $\eta_{k,o,t}$ | – | eficiencia del conversor $k$ hacia la salida $o$ (COP en la bomba de calor) |
| $\eta^{c}_s,\ \eta^{d}_s,\ \lambda_s$ | –, –, 1/h | eficiencias de carga y descarga, pérdida por autodescarga |
| $\gamma^{c}_s,\ \gamma^{d}_s$ | 1/h | ratio potencia/energía (C-rate) de carga y descarga |
| $\underline{u}_f$ | – | carga mínima relativa (operación no convexa) |
| $e_{f,t}$ | tCO2eq/MWh | factor de emisión |
| $p^{CO_2}$ | EUR/tCO2eq | precio del CO₂ |
| $\overline{E}^{CO_2}$ | tCO2eq/a | tope anual de emisiones (opcional) |
| $M^{slack}$ | EUR/MWh | penalización de holgura (por defecto $10^5$) |

## 3. Variables

| Símbolo | Tipo | Descripción |
|---|---|---|
| $P_{f,t} \ge 0$ | continua | flujo (potencia media del paso), MW |
| $\hat P_f \ge 0$ | continua | capacidad nueva del flujo, MW ($f\in F^{inv}$) |
| $y_f \in \{0,1\}$ | binaria | se instala o no ($f\in F^{inv}$ con inversión no convexa) |
| $u_{f,t} \in \{0,1\}$ | binaria | estado on/off ($f\in F^{nc}$) |
| $v_{f,t} \in \{0,1\}$ | binaria | arranque ($f\in F^{nc}$ con coste o límite de arranques) |
| $E_{s,t} \ge 0$ | continua | energía almacenada al final del paso $t$, MWh |
| $\hat E_s \ge 0$ | continua | capacidad energética nueva, MWh |
| $\sigma^{-}_{b,t},\ \sigma^{+}_{b,t} \ge 0$ | continua | holgura de déficit y exceso en el bus $b$ (solo si está activada), MW |

Capacidad total de un flujo: $\overline{P}_f = \overline{P}^{ex}_f + \hat P_f$ (si no es invertible, $\hat P_f = 0$).

## 4. Función objetivo

$$
\min\ Z = \underbrace{\sum_{f\in F^{inv}} \left(a_f\, c^{capex}_f + c^{fom}_f\right)\hat P_f + a_f\, c^{fix}_f\, y_f}_{\text{O-CAPEX}}
+ \underbrace{\sum_{s\in S^{inv}} \left(a_s\, c^{capex,E}_s + c^{fom,E}_s\right)\hat E_s}_{\text{O-CAPEX-STO}}
+ \underbrace{\sum_{f} c^{fom}_f\, \overline{P}^{ex}_f}_{\text{O-FOM-EX (constante)}}
$$
$$
+ \underbrace{\sum_{t\in T}\sum_{f\in F} c^{var}_{f,t}\, P_{f,t}\,\Delta t}_{\text{O-VAR}}
+ \underbrace{\sum_{t\in T}\sum_{f\in F^{em}} p^{CO_2}\, e_{f,t}\, P_{f,t}\,\Delta t}_{\text{O-CO2}}
+ \underbrace{\sum_{t,b} M^{slack}\left(\sigma^{-}_{b,t}+\sigma^{+}_{b,t}\right)\Delta t}_{\text{O-SLACK}}
$$

$$
+ \underbrace{\sum_{t\in T}\sum_{f\in F^{nc}} c^{start}_f\, v_{f,t}}_{\text{O-START}}
$$

Implementación en solph: `Investment(ep_costs = w·(a + fom)·capex, offset = w·a·c_fix, nonconvex = ...)`; O-VAR y O-CO2 se combinan en `variable_costs = c_var + p_CO2·e` del flujo; O-START es `NonConvex(startup_costs=...)`. O-FOM-EX es constante: se suma en el postproceso y **no** entra en el modelo. El O&M fijo (`fom`) se expresa como fracción del CAPEX por año.

**Prorrateo de términos anuales (W-PRORATE).** Si el horizonte no es un año completo, los términos anuales (O-CAPEX, O-CAPEX-STO, incluido el `offset` de coste fijo, y O-FOM-EX en el postproceso) y el tope de CO₂ (C-CO2) se multiplican por $w = |T|\,\Delta t / 8760$. El número máximo de arranques por año (C-OP-NC-3) se convierte en $\lceil w \cdot N^{start}\rceil$ arranques en el horizonte (redondeo hacia arriba, para que un horizonte corto conserve al menos el arranque inicial). Así, un caso de 48 h compara el coste de capital de esas 48 h con la operación de esas 48 h. Con 8760 pasos, $w = 1$.

**Almacenamiento:** el CAPEX de energía (`capex_energy`) va sobre $\hat E_s$; el de potencia (`capex_power`), si existe, sobre la capacidad de descarga.

El coste total anualizado que se informa es $Z$ − O-SLACK + O-FOM-EX.

## 5. Restricciones

| ID | Expresión | solph |
|---|---|---|
| **C-BAL** | $\sum_{f\in in(b)} P_{f,t} - \sum_{f\in out(b)} P_{f,t} + \sigma^{-}_{b,t} - \sigma^{+}_{b,t} = 0 \quad \forall b,t$ | `Bus` (holguras = `Source`/`Sink` de déficit y exceso con coste $M^{slack}$) |
| **C-CONV** | $P_{k\to o,t} = \eta_{k,o,t}\, P_{i\to k,t} \quad \forall k,o,t$ (una entrada principal) | `Converter(conversion_factors=...)` |
| **C-CAP** | $P_{f,t} \le \overline{P}_f \cdot \max(\pi_{f,t},1_{[\pi\ \text{no definido}]})$ | `Flow(nominal_capacity, max)` |
| **C-FIX** | $P_{f,t} = \overline{P}_f\,\pi_{f,t}$ (renovables no curtailables; demandas con $\overline{P}_f$=1 y $\pi = D$) | `Flow(fix=...)` |
| **C-INV-NC** | $\overline{P}^{min}_f\, y_f \le \hat P_f \le \overline{P}^{max}_f\, y_f$ | `Investment(nonconvex=True, minimum, maximum)` |
| **C-INV** | $0 \le \hat P_f \le \overline{P}^{max}_f$ (convexa) | `Investment(maximum)` |
| **C-OP-NC-1** | $P_{f,t} \le \overline{P}_f\, u_{f,t}$ | `NonConvex` |
| **C-OP-NC-2** | $P_{f,t} \ge \underline{u}_f\,\overline{P}_f\, u_{f,t}$ | `NonConvex` + `Flow(min)` |
| **C-OP-NC-3** | $v_{f,t} \ge u_{f,t} - u_{f,t-1}$, con $u_{f,-1} = 0$ (la unidad está apagada antes de $t=0$, así que encenderla en $t=0$ cuenta un arranque); $\sum_t v_{f,t} \le \lceil w\,N^{start}_f\rceil$ | `NonConvex(startup_costs / maximum_startups)` (solph usa `initial_status=0`) |
| **C-STO-1** | $E_{s,t} = E_{s,t-1}(1-\lambda_s)^{\Delta t} + \eta^{c}_s P^{c}_{s,t}\Delta t - \dfrac{P^{d}_{s,t}}{\eta^{d}_s}\Delta t$ | `GenericStorage` |
| **C-STO-2** | $\underline{e}_s\,\overline{E}_s \le E_{s,t} \le \overline{E}_s$, con $\overline{E}_s = \overline{E}^{ex}_s + \hat E_s$ | `GenericStorage(min/max_storage_level)` |
| **C-STO-3** | $E_{s,T-1} = E_{s,-1}$ (ciclo anual cerrado, nivel inicial libre) | `GenericStorage(balanced=True, initial_storage_level=None)` |
| **C-STO-4** | $\overline{P}^{c}_s = \gamma^{c}_s\,\overline{E}_s,\ \overline{P}^{d}_s = \gamma^{d}_s\,\overline{E}_s$ (capacidades totales, existente incluida) | `invest_relation_input/output_capacity`; sin inversión, `nominal_capacity` fija $=\gamma\,\overline{E}^{ex}_s$ |
| **C-CO2** | $\sum_{t}\sum_{f\in F^{em}} e_{f,t}\, P_{f,t}\,\Delta t \le w\,\overline{E}^{CO_2}$ | propia (`compiler/build.py::_add_co2_cap`), sobre `model.flow` con factores horarios |
| **C-CO2-RED** | el tope de C-CO2 es $\min\big(\overline{E}^{CO_2},\ (1-\rho)\,E^{ref}\big)$ cuando se pide una reducción $\rho$ respecto al escenario de referencia; $E^{ref}$ se toma de una ejecución válida de ese escenario y se guarda en el escenario (`constraints.co2_reference`), así el modelo sigue siendo reproducible | `Constraints.effective_co2_cap()` + `_add_co2_cap` |
| **C-BUDGET** | $\sum_{f} c^{capex}_f\,\hat P_f + \sum_s c^{capex,E}_s\,\hat E_s + \sum_{s} c^{capex,P}_s\,\hat P^{d}_s + \sum_{f\in F^{nc}} c^{fix}_f\, y_f \le B$: inversión inicial (sin anualizar ni prorratear) en capacidad nueva | propia (`compiler/build.py::_add_budget`), sobre las variables `invest` (en `InvestNonConvexFlowBlock`, `invest` − existente) y `invest_status` |
| **C-SS** | $\sum_t\sum_{f\in F^{imp}_{el}} P_{f,t}\Delta t \le (1-s^{min})\sum_t\sum_{f\in F^{dem}_{el}\cup F^{in}_{el}} P_{f,t}\Delta t$: la importación de red de los buses eléctricos no supera la fracción $1-s^{min}$ del consumo eléctrico (demandas + entradas de conversores), es decir, K-SS ≥ $s^{min}$ | propia (`compiler/build.py::_add_self_sufficiency`) |
| **C-GRID** | $P_{imp,t} \le \overline{P}^{grid}_{imp},\ P_{exp,t} \le \overline{P}^{grid}_{exp}$ | `Flow(nominal_capacity)` |

### Combinaciones y big-M

- **Inversión + operación no convexa en el mismo flujo** (p. ej. una bomba de calor invertible con carga mínima): solph usa el bloque `InvestNonConvexFlowBlock`, que linealiza el producto $u_{f,t}\hat P_f$ con big-M $=\overline{P}^{max}_f$. Por eso **toda inversión debe tener un máximo finito** (lo comprueba `validation`). En ese bloque la variable `invest` es la capacidad **total**.
- **Limitaciones de solph 0.6 que impone `validation`:**
  - una inversión no convexa (C-INV-NC: `min`, `fixed_cost`, o `fixed_cost`/`min_size` del catálogo) exige $\overline{P}^{ex}_f = 0$;
  - inversión + operación no convexa en el mismo flujo también exige $\overline{P}^{ex}_f = 0$;
  - en almacenamiento, una inversión no convexa exige $\overline{E}^{ex}_s = 0$.

  En todos los casos, la unidad existente se modela como un componente aparte.
- **Holguras (C-BAL):** se implementan como una `Source` `_slack_shortage__<bus>` y un `Sink` `_slack_excess__<bus>` por bus, con coste $M^{slack}$. Las holguras no emiten, así que un tope de CO₂ imposible de cumplir aparece como uso de holgura de déficit.
- **Importación y exportación simultáneas:** si $c^{var}_{exp} < c^{var}_{imp}$ en todo $t$, el óptimo no las combina y no se añade binaria. Si algún precio de exportación supera al de importación en la misma hora, `validation` lanza un aviso. Opción futura: binaria de exclusión (`C-GRID-EXCL`, fuera del MVP).

### Estrategia de resolución (S-WARM)

No cambia el modelo ni su óptimo; solo cómo llega HiGHS a él. Con binarias on/off (C-OP-NC), la relajación LP satisface trivialmente la carga mínima: basta con $u_{f,t} = P_{f,t}/\overline{P}^{max}_f$ fraccionario. En horizontes de 8760 h, los heurísticos de HiGHS pueden quedarse con un primer incumbente pobre. Por eso, con `solver.warm_start: true` (por defecto) y HiGHS:

1. Se resuelve la relajación LP, con las binarias en $[0,1]$ y como mucho la mitad de `time_limit`.
2. Se redondean las binarias: $u_{f,t} = 1$ si $P^{LP}_{f,t} > 0$ y $P^{LP}_{f,t} \ge \tfrac{1}{2}\,\underline{u}_f\,\overline{P}^{LP}_f$, y 0 en otro caso. Los arranques y paradas se derivan de $u$ (con $u_{f,-1}=0$). Las binarias de inversión valen $y_f = 1$ si $\hat P^{LP}_f > 0$.
3. Solo esos valores enteros se pasan a HiGHS como solución inicial. HiGHS completa las variables continuas con un LP y, si la solución resultante es factible, la usa como incumbente. Después resuelve el MILP con el tiempo restante.

Si la relajación es infactible o no acotada, el MILP también lo es y no se resuelve de nuevo. En el demo de distrito (8760 binarias), el gap pasa del 1,76 % (sin solución inicial, al agotar los 600 s) a < 0,01 %.

## 6. Preprocesado (fuera del solver)

| ID | Cálculo |
|---|---|
| **P-COP** | $COP_t = \eta^{Carnot}_{q}\cdot \dfrac{T^{sink}+273.15}{T^{sink}-T^{src}_t}$, acotado a $[1, COP^{max}]$. $T^{src}_t$ es la temperatura exterior (°C); $\eta^{Carnot}_q$ y $T^{sink}$ vienen del catálogo y el escenario. Si el usuario da una serie `cop` explícita, se usa esa. |
| **P-ANN** | factor de anualidad $a_f$ (§2). |
| **P-ANN-PRJ** | Con duración del proyecto $N$ (`economics.project_lifetime`, heredada de `project.yaml`): la unidad se compra en $t=0$ y se repone en $n_f, 2n_f, \dots$ mientras $k\,n_f < N$ ($K+1 = \lceil N/n_f\rceil$ compras); la parte no usada de la última unidad en $N$ se descuenta como valor residual lineal. $PV_f = \sum_{k=0}^{K}(1+r)^{-k n_f} - \dfrac{(K+1)n_f-N}{n_f}(1+r)^{-N}$ y $a^{prj}_f = PV_f\cdot a(r, N)$. Sustituye a $a_f$ en O-CAPEX y O-CAPEX-STO (también en el `offset` de coste fijo). Propiedades: $N = n_f$, $N = k\,n_f$ o $r = 0$ dan exactamente $a_f$; con $N < n_f$ el coste anual es mayor que $a_f$ (el capital neto del valor residual se recupera en menos años), y con $N$ no múltiplo de $n_f$ la última reposición se paga entera y solo se recupera su parte no usada (RC-13). El horizonte simulado sigue siendo un año ($w$ no cambia). |
| **P-ROOF** | Límite de FV de cubierta de una celda: $\bar P = A\,\rho\,u$ (A: m² de cubierta del tipo, ρ = 0,2 kWp/m², u = 0,5). Solo propone el `capacity.max` de la FV de cubierta al añadirla a una celda; no entra en el modelo. |
| **P-LEAP** | las series de 8784 h se recortan eliminando el 29 de febrero (con aviso). |

## 7. Postproceso (KPIs)

| ID | KPI | Definición |
|---|---|---|
| K-COST | Coste total | $Z$ − O-SLACK + O-FOM-EX en el horizonte (EUR), y anualizado dividiendo por $w$ (EUR/a) |
| K-CO2 | Emisiones | $\sum_{t,f\in F^{em}} e_{f,t}P_{f,t}\Delta t$ (tCO2eq/a), con desglose por fuente |
| K-LCOE | Coste nivelado de la electricidad del sistema | $\lambda_b$ del bus eléctrico por el método de la energía (abajo), en EUR/MWh |
| K-LCOH | Coste nivelado del calor | $\lambda_b$ del bus de calor |
| K-SC | Autoconsumo | $\sum_t \max(0, G_t - X_t) / \sum_t G_t$, con $G$ la generación eléctrica local (renovables y salidas eléctricas de conversores, p. ej. CHP) y $X$ la exportación |
| K-SS | Autosuficiencia | 1 − importación de red / demanda eléctrica total (incluida la de conversores) |
| K-REN | Parte renovable | $(\sum_{f\in F^{res}} E_f + \sum_{f\in F^{bio}} E_f + \rho^{red}\sum_{f\in F^{imp}} E_f) / (\sum_{f\in F^{res}} E_f + \sum_{f\in F^{com}} E_f + \sum_{f\in F^{imp}} E_f)$ con $E_f=\sum_t P_{f,t}\Delta t$ (detalle abajo). Indefinido sin suministro |
| K-CURT | Curtailment | $\sum(\overline{P}_f\pi_{f,t} - P_{f,t})\Delta t$ para las renovables curtailables |
| K-FLH | Horas equivalentes | $\sum_t P_{f,t}\Delta t / (\overline{P}_f\, w)$ (h/a) para renovables, salidas de conversores y descarga de almacenamiento |
| K-INV | Inversión inicial | $\sum c^{capex}\hat P + c^{fix} y$ en EUR (los términos de C-BUDGET), sin anualizar |
| K-SLACK | Energía de holgura | $\sum \sigma\Delta t$ por bus. Si > 0, la ejecución es "no física" |
| K-ABAT | Coste de abatimiento frente a una ejecución de referencia | $(C_s - C_{ref}) / (E_{ref} - E_s)$ en EUR/tCO2eq, con $C$ = K-COST anualizado sin el término O-CO2 y $E$ = K-CO2 anualizado. Indefinido si $|E_{ref} - E_s| \le 10^{-6}$ t. Se calcula al comparar (`api.abatement_costs`), no en cada ejecución |

**Parte renovable K-REN** (`results/supply.py`). Se mide sobre la energía **primaria** que entra al sistema: generación renovable local efectivamente producida ($F^{res}$, sin vertidos), suministros de combustible ($F^{com}$, componentes `commodity`, de los que $F^{bio}\subseteq F^{com}$ son biocombustibles) e importaciones de red ($F^{imp}$), de todos los vectores y sumados en MWh sin ponderar.

- Son renovables: los componentes `renewable` (FV, eólica y cualquier otro) y los `commodity` reconocidos como biomasa (incluidas leña, pellets y astillas), biogás o biometano y biocombustibles (HVO, biodiésel, bioetanol...).
- La compra a red es renovable en la fracción $\rho^{red} = 0{,}503$ (50,3 %; referencia Red Eléctrica, dato del usuario: `defaults.GRID_RENEWABLE_SHARE`). Es la misma en todos los escenarios, también los de 2050 (red estable); no depende de la serie del factor de emisión ni lo modifica.
- No son renovables: el resto de la compra a red, el gas natural, los derivados del petróleo y **cualquier `commodity` no reconocido** (p. ej. hidrógeno).
- El dominio no tiene un atributo «renovable» para los combustibles: se clasifican por las palabras del id y de la descripción del componente, no por su factor de emisión.
- No se cuentan las salidas de conversores ni la descarga de almacenamientos (sería contar dos veces), el calor ambiental de las bombas de calor ni la holgura. La energía exportada no se descuenta.
- Se calcula en cada ejecución (`kpis.json`) y la pantalla «Resultados» lo recalcula a partir de `flows.parquet` y `scenario.resolved.yaml`, así que vale también para ejecuciones guardadas antes de existir.

**Método de la energía para LCOE y LCOH** (`results/kpis.py::levelised_costs`). Para cada bus $b$, el coste nivelado $\lambda_b$ cumple

$$\lambda_b\,U_b = C_b + \sum_{k} s_{k,b} \sum_{i} \lambda_i\, E_{i\to k}$$

- $U_b$: energía que retiran del bus las demandas y las entradas de conversores (no la carga de almacenamientos ni la exportación).
- $C_b$: costes propios (capex, fom, var, co2 y arranques; sin holgura) de los componentes que suministran a $b$. Un componente con varias salidas (CHP) reparte su coste en proporción a la energía entregada a cada bus. Si no entrega energía, lo reparte a partes iguales entre sus buses de salida. La exportación descuenta su ingreso del bus en que exporta.
- $s_{k,b}$: fracción de la salida del conversor $k$ que va al bus $b$; $E_{i\to k}$: energía que toma de $i$.

Es un sistema lineal en $\lambda$. Por construcción, $\sum_b \lambda_b D_b$ = K-COST, siendo $D_b$ la demanda final del bus, salvo el coste de buses sin retiradas, cuyo $\lambda$ queda indefinido. Lo comprueba `tests/unit/test_kpis.py`.
