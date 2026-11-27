# ADR 0004 — Persistencia: YAML + Parquet + SQLite en carpeta de proyecto

- Estado: aceptada · 2026-11-27

## Contexto

Los escenarios deben ser legibles, versionables con git y reproducibles. Las series de 8760 valores y los resultados horarios deben leerse rápido.

## Decisión

- Definición de escenarios, variantes, barridos y catálogo en **YAML**.
- Series y resultados horarios en **Parquet** (formato ancho para las entradas y largo para los flujos de resultados).
- Registro de ejecuciones (estado, métricas resumen) en **SQLite** (`runs.sqlite`) por proyecto.
- Todo dentro de `projects/<proyecto>/`.

## Alternativas descartadas

- **DuckDB para todo:** consultas entre escenarios muy cómodas, pero menos legible y menos amigable con git. DuckDB puede leer los Parquet directamente cuando haga falta comparar.
- **oemof-tabular / datapackage (CSV + JSON):** interoperable con el ecosistema oemof, pero los CSV son más lentos y el esquema es menos expresivo para nuestra UI. Se podrá añadir un exportador.

## Consecuencias

- Los proyectos se copian, versionan y comparten como carpetas.
- Hay que mantener la coherencia entre el YAML y el Parquet; el hash de las entradas en el manifest lo detecta.
