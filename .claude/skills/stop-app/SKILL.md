---
name: stop-app
description: Para la app de MILP Energy (Streamlit) de la forma más directa, sin leer código. Úsala con /stop-app o cuando pidan parar, cerrar o apagar la app.
---

# /stop-app

**Un solo comando**, en PowerShell. No leas ficheros ni busques el proceso de otra forma. Sirve para cualquier puerto, aunque la app la arrancara otra sesión.

```powershell
$f={ Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^(uv|streamlit|python)\.exe$' -and $_.CommandLine -match 'streamlit.+streamlit_app\.py' } }
$p=@(& $f); $ids=$p.ProcessId
$jobs=@(Get-CimInstance Win32_Process | Where-Object { $ids -contains $_.ParentProcessId -and $ids -notcontains $_.ProcessId -and $_.Name -match '^python' })
$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500
# ventana de escritorio (perfil propio de Edge); al cerrarse termina tambien el lanzador
$e={ Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -match 'MILPEnergy' } }
$w=@(& $e)
if($w){ Get-Process -Id $w.ProcessId -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | ForEach-Object { [void]$_.CloseMainWindow() }; Start-Sleep -Seconds 3; @(& $e) | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }
"ventana=$([int][bool]$w)"
"paradas=$($p.Count) quedan=$(@(& $f).Count)"
$jobs | ForEach-Object { "hijo (posible optimizacion en curso): PID $($_.ProcessId)" }
```

## Resultado

| Salida | Qué decir |
|---|---|
| `paradas=N quedan=0` | La app está parada. |
| `paradas=0 quedan=0` | La app no estaba en marcha. |
| `ventana=1` | Además se ha cerrado la ventana de escritorio. |
| `quedan` mayor que 0 | Repite una vez; si sigue, informa con los PID. |
| líneas `hijo (...)` | Esos procesos no se han detenido. Avisa y páralos solo si el usuario lo pide. |

Si la app se arrancó en esta sesión, su tarea en segundo plano aparecerá como fallida: es lo esperado, no lo investigues.
