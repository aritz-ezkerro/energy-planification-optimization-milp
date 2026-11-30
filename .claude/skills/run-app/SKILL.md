---
name: run-app
description: Arranca, comprueba, simula y para la app de MILP Energy (Streamlit) sin leer el código. Úsala con /run-app o cuando pidan lanzar, probar o ver la app.
---

# /run-app

Todo lo necesario está aquí: **no leas código, `docs/` ni `launch.json`** salvo que un paso falle y la tabla de fallos no lo resuelva. Ejecuta en PowerShell desde la raíz del repositorio.

## 1. Comprobar

```powershell
uv run --no-sync python .claude/skills/run-app/smoke.py
```

`OK` = la pantalla de inicio se dibuja. Solo cubre esa pantalla.

## 2. Arrancar (en segundo plano, `run_in_background: true`)

```powershell
uv run --no-sync streamlit run app/streamlit_app.py --server.headless true --server.port 8501 --server.address localhost
```

Esperar a que responda:

```powershell
$ok=$false; for($i=0;$i -lt 40 -and -not $ok;$i++){try{$ok=(Invoke-WebRequest http://127.0.0.1:8501/_stcore/health -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200}catch{Start-Sleep -Milliseconds 800}}; "healthy=$ok"
```

Da al usuario http://localhost:8501. Abre el navegador integrado solo si piden revisar la interfaz y está disponible.

## 3. Simular sin interfaz (solo si lo piden)

No hay proyectos de ejemplo: usa el del usuario o crea uno temporal con la plantilla.

```powershell
uv run --no-sync milp-energy init projects/zz_prueba --template building
uv run --no-sync milp-energy validate projects/zz_prueba/scenarios/base.yaml
uv run --no-sync milp-energy run projects/zz_prueba/scenarios/base.yaml   # 8760 h, tarda minutos
uv run --no-sync milp-energy list-runs projects/zz_prueba
```

Borra `projects/zz_prueba` al terminar.

## 4. Parar

Usa la skill `/stop-app`. Hazlo solo cuando el usuario haya terminado.

## Mapa de pantallas (para situar el feedback)

URL `http://localhost:8501/<clave>`; fichero `app/views/<clave>.py`:
`inicio` → `proyectos` → `proyecto` → `escenarios` → `parametros` → `consumos` → `diseno` → `restricciones` → `variabilidad` → `ejecutar` → `resultados` → `comparar`.
Cada paso se desbloquea al completar el anterior. Menú lateral: `app/ui_state.py`.

Con feedback del usuario, abre solo el fichero de la pantalla afectada.

## Fallos conocidos

| Síntoma | Solución |
|---|---|
| `uv trampoline failed to canonicalize script path` o `No module named 'milp_energy'` (entorno de una carpeta antigua) | `uv sync --extra ui --reinstall` |
| Puerto 8501 ocupado | usa 8502 (y cámbialo en la URL) |
| `uv` no se reconoce | `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')` |
