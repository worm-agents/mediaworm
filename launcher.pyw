"""Windowless launcher for the dashboard: `pythonw launcher.pyw`. Output goes to data/tablero.log."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
COMMAND = [str(PYTHON), "-m", "streamlit", "run", "app.py", "--server.address", "127.0.0.1",
           "--server.port", "8502", "--server.headless", "true"]

(ROOT / "data").mkdir(exist_ok=True)
with open(ROOT / "data" / "tablero.log", "a", encoding="utf-8") as log:
    sys.exit(subprocess.call(COMMAND, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NO_WINDOW))
