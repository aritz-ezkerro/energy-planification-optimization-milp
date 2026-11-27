# ADR 0003 — Núcleo como librería + CLI, Streamlit como primera UI

- Estado: aceptada · 2026-11-27

## Contexto

Los usuarios iniciales son técnicos y trabajan en local. Hay que iterar rápido sobre el modelado, y la UI no debe frenar el desarrollo del núcleo.

## Decisión

El núcleo es un paquete Python (`milp_energy`) con una fachada `api.py`. Encima van una CLI (`typer`) y una app Streamlit multipágina que solo llama a `api` y a `viz`. Las optimizaciones se ejecutan en procesos hijo (ver `ARCHITECTURE.md` §3).

## Alternativas descartadas

- **FastAPI + React:** UI más rica (editor de grafos, multiusuario), pero multiplica el esfuerzo de frontend. Sigue siendo viable más adelante, porque `api.py` se puede exponer por HTTP sin tocar el núcleo.
- **Escritorio (PySide6 o Tauri):** empaquetado y distribución más costosos sin ventaja clara para usuarios técnicos.

## Consecuencias

- Prototipado rápido y gráficos Plotly nativos.
- Limitaciones de Streamlit (el script se re-ejecuta en cada interacción) que obligan a cachear y a no guardar estado pesado en `session_state`.
