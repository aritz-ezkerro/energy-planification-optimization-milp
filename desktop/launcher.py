"""Open MILP Energy in its own window and stop the server when it is closed (Windows).

Run with ``pythonw.exe`` from the project environment (see ``create_shortcut.py``). If the app
was already running, only a window is opened and the server is left alone.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 8501
URL = f"http://localhost:{PORT}"
HEALTH = f"http://127.0.0.1:{PORT}/_stcore/health"
DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MILPEnergy"
EDGE_PATHS = [
    Path(os.environ.get(var, "")) / "Microsoft/Edge/Application/msedge.exe"
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES")
]
START_TIMEOUT_S = 90.0

log = logging.getLogger("milp_energy.desktop")


def healthy() -> bool:
    try:
        with urllib.request.urlopen(HEALTH, timeout=2) as response:
            return bool(response.status == 200)
    except OSError:
        return False


def start_server() -> subprocess.Popen[bytes]:
    python = Path(sys.executable).with_name("python.exe")
    command = [str(python), "-m", "streamlit", "run", "app/streamlit_app.py"]
    command += ["--server.headless", "true", "--server.port", str(PORT)]
    command += ["--server.address", "localhost"]
    with (DATA / "server.log").open("wb") as output:
        return subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )


def wait_until_ready(server: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + START_TIMEOUT_S
    while not healthy():
        if server.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"La app no ha arrancado. Detalle en {DATA / 'server.log'}")
        time.sleep(0.5)


def stop_server() -> None:
    """Stop the Streamlit processes only: optimisations running in child processes go on."""
    script = (
        "Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python\\.exe$' -and "
        "$_.CommandLine -match 'streamlit.+streamlit_app\\.py' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def open_window() -> None:
    """Show the app in an Edge application window and return when it is closed."""
    edge = next((p for p in EDGE_PATHS if p.is_file()), None)
    if edge is None:
        raise RuntimeError("No se encuentra Microsoft Edge.")
    # A profile of its own, so the process lasts exactly as long as this window.
    subprocess.run(
        [
            str(edge),
            f"--app={URL}",
            f"--user-data-dir={DATA / 'edge'}",
            "--no-first-run",
            "--disable-background-mode",
        ],
        check=False,
    )


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=DATA / "launcher.log", level=logging.INFO, format="%(asctime)s %(message)s"
    )
    owner = False
    try:
        if not healthy():
            server = start_server()
            owner = True
            wait_until_ready(server)
        log.info("window opened (server started here: %s)", owner)
        open_window()
        log.info("window closed")
    except Exception as exc:  # there is no console: show the problem in a dialog
        log.exception("launcher failed")
        ctypes.windll.user32.MessageBoxW(0, str(exc), "MILP Energy", 0x10)
    finally:
        if owner:
            stop_server()


if __name__ == "__main__":
    main()
