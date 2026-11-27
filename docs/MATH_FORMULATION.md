# Formulación matemática — milp_energy (MVP)

Cada restricción y término del objetivo tiene un ID. El código que lo implementa lo cita en un comentario (`# C-BAL`). La columna "solph" indica si lo genera `oemof.solph` de forma nativa o si es una restricción propia que añade `compiler/constraints/`.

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
| $a_f = \dfrac{r(1+r)^{n_f}}{(1+r)^{n_f}-1}$ | 1/a | factor de anualidad (si $r=0$: $1/n_f$) |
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

Implementación en solph: `Investment(ep_costs = a·capex + fom, offset = a·c_fix, nonconvex = ...)`; O-VAR y O-CO2 se combinan en `variable_costs = c_var + p_CO2·e` del flujo. O-FOM-EX es constante: se suma en el postproceso y **no** entra en el modelo.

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
| **C-OP-NC-3** | $v_{f,t} \ge u_{f,t} - u_{f,t-1}$ (arranques) | `NonConvex(startup_costs / maximum_startups)` |
| **C-STO-1** | $E_{s,t} = E_{s,t-1}(1-\lambda_s)^{\Delta t} + \eta^{c}_s P^{c}_{s,t}\Delta t - \dfrac{P^{d}_{s,t}}{\eta^{d}_s}\Delta t$ | `GenericStorage` |
| **C-STO-2** | $\underline{e}_s\,\overline{E}_s \le E_{s,t} \le \overline{E}_s$, con $\overline{E}_s = \overline{E}^{ex}_s + \hat E_s$ | `GenericStorage(min/max_storage_level)` |
| **C-STO-3** | $E_{s,T-1} = E_{s,-1}$ (ciclo anual cerrado, nivel inicial libre) | `GenericStorage(balanced=True, initial_storage_level=None)` |
| **C-STO-4** | $\overline{P}^{c}_s = \gamma^{c}_s\,\overline{E}_s,\ \overline{P}^{d}_s = \gamma^{d}_s\,\overline{E}_s$ | `invest_relation_input/output_capacity` |
| **C-CO2** | $\sum_{t}\sum_{f\in F^{em}} e_{f,t}\, P_{f,t}\,\Delta t \le \overline{E}^{CO_2}$ | propia (`compiler/constraints/co2_cap.py`), equivalente a `constraints.emission_limit` con factores horarios |
| **C-GRID** | $P_{imp,t} \le \overline{P}^{grid}_{imp},\ P_{exp,t} \le \overline{P}^{grid}_{exp}$ | `Flow(nominal_capacity)` |

### Combinaciones y big-M

- **Inversión + operación no convexa en el mismo flujo** (p. ej. una bomba de calor invertible con carga mínima): solph usa el bloque `InvestNonConvexFlow`, que linealiza el producto $u_{f,t}\hat P_f$ con big-M $=\overline{P}^{ex}_f + \overline{P}^{max}_f$. Por eso **toda inversión debe tener un máximo finito** (lo comprueba `validation`).
- **Importación y exportación simultáneas:** si $c^{var}_{exp} < c^{var}_{imp}$ en todo $t$, el óptimo no las combina y no se añade binaria. Si algún precio de exportación supera al de importación en la misma hora, `validation` lanza un aviso. Opción futura: binaria de exclusión (`C-GRID-EXCL`, fuera del MVP).

## 6. Preprocesado (fuera del solver)

| ID | Cálculo |
|---|---|
| **P-COP** | $COP_t = \eta^{Carnot}_{q}\cdot \dfrac{T^{sink}+273.15}{T^{sink}-T^{src}_t}$, acotado a $[1, COP^{max}]$. $T^{src}_t$ es la temperatura exterior (°C); $\eta^{Carnot}_q$ y $T^{sink}$ vienen del catálogo y el escenario. Si el usuario da una serie `cop` explícita, se usa esa. |
| **P-ANN** | factor de anualidad $a_f$ (§2). |
| **P-LEAP** | las series de 8784 h se recortan eliminando el 29 de febrero (con aviso). |

## 7. Postproceso (KPIs)

| ID | KPI | Definición |
|---|---|---|
| K-COST | Coste total anualizado | $Z$ − O-SLACK + O-FOM-EX (EUR/a) |
| K-CO2 | Emisiones | $\sum_{t,f\in F^{em}} e_{f,t}P_{f,t}\Delta t$ (tCO2eq/a), con desglose por fuente |
| K-LCOE | Coste nivelado de la electricidad del sistema | costes asignados al bus eléctrico / energía eléctrica a la demanda (EUR/MWh) |
| K-LCOH | Coste nivelado del calor | análogo para el bus de calor |
| K-SC | Autoconsumo | (generación local consumida in situ) / (generación local) |
| K-SS | Autosuficiencia | 1 − importación de red / demanda eléctrica total (incluida la de conversores) |
| K-CURT | Curtailment | $\sum(\overline{P}_f\pi_{f,t} - P_{f,t})\Delta t$ para las renovables curtailables |
| K-FLH | Horas equivalentes | $\sum_t P_{f,t}\Delta t / \overline{P}_f$ |
| K-SLACK | Energía de holgura | $\sum \sigma\Delta t$ por bus. Si > 0, la ejecución es "no física" |

La regla de asignación de costes compartidos para LCOE y LCOH (p. ej. en CHP) se define en `results/kpis.py`, y el método elegido se documenta aquí cuando se implemente (pendiente: método de la energía).
