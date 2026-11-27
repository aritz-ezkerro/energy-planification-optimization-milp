# ADR 0006 — Holguras penalizadas por bus para diagnosticar infactibilidades

- Estado: aceptada · 2026-11-27

## Contexto

Con HiGHS no hay un IIS fiable integrado en el flujo de solph, y un "infeasible" sin explicación deja al usuario bloqueado.

## Decisión

Cada bus puede tener holguras de déficit y exceso (`Source` y `Sink` de solph) con penalización $M^{slack}$ (10⁵ EUR/MWh por defecto). Por defecto **no** están activas en la primera resolución (`solver.slack.enabled: false`): si el modelo sin holgura resulta infactible, se reintenta automáticamente con ella (`auto_retry: true`). Activarlas desde el inicio solo tiene sentido para diagnosticar, y `validation` lo avisa. Una ejecución con holgura > 0 se marca como `succeeded_with_slack` (no física) y la UI muestra los buses y las horas afectadas.

## Consecuencias

- Diagnóstico inmediato y localizado en el tiempo y en el bus.
- Riesgo: que la penalización sea menor que algún coste real del modelo y el solver "prefiera" la holgura. `validation` comprueba que $M^{slack}$ supera en al menos 10 veces el mayor coste variable. Los costes de inversión, fijos y de arranque no se pueden acotar por MWh, de modo que con la holgura activa desde el inicio una inversión cara puede perder frente a la holgura (caso RC-12, detectado en la revisión de la Fase 2). Por eso la holgura está desactivada por defecto y solo entra al reintentar un modelo ya infactible, donde ninguna solución física existe.
- Infactibilidades que no son de balance (p. ej. un tope de CO₂ imposible) no se capturan con estas holguras. Para ellas, una holgura opcional en C-CO2 con la misma penalización.
