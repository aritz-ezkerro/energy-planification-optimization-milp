"""Create the «MILP Energy» desktop shortcut: ``uv run python desktop/create_shortcut.py``.

Run it again if the project folder is moved. Windows only.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SYMBOL = ROOT / "app" / "assets" / "branding" / "favicon.png"
ICON = HERE / "milp_energy.ico"

log = logging.getLogger("milp_energy.desktop")


def quoted(value: object) -> str:
    """PowerShell single-quoted literal."""
    return "'" + str(value).replace("'", "''") + "'"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    Image.open(SYMBOL).convert("RGBA").resize((256, 256)).save(ICON, sizes=sizes)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    script = "; ".join(
        [
            "$desktop = [Environment]::GetFolderPath('Desktop')",
            "$link = (New-Object -ComObject WScript.Shell).CreateShortcut("
            "(Join-Path $desktop 'MILP Energy.lnk'))",
            f"$link.TargetPath = {quoted(pythonw)}",
            f"$link.Arguments = {quoted(f'"{HERE / "launcher.py"}"')}",
            f"$link.WorkingDirectory = {quoted(ROOT)}",
            f"$link.IconLocation = {quoted(ICON)}",
            "$link.Description = 'MILP Energy'",
            "$link.Save()",
            "Join-Path $desktop 'MILP Energy.lnk'",
        ]
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        check=True,
        capture_output=True,
        text=True,
    )
    log.info("Acceso directo creado: %s", result.stdout.strip())


if __name__ == "__main__":
    main()
