"""Render the app's start page without a browser; exit 1 if it raises."""

import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[3] / "app" / "streamlit_app.py"

at = AppTest.from_file(str(APP), default_timeout=60).run()
for error in at.exception:
    print(error.message)
print("FAIL" if at.exception else "OK")
sys.exit(1 if at.exception else 0)
