"""Windowless launcher for the app: `pythonw launcher.pyw`. Output goes to data/tablero.log.

Waits (up to WAIT seconds) for the port to be free first, so a restart from the app can start this while the old
server is still shutting down.
"""

import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
PORT = 8502
COMMAND = [str(PYTHON), "-m", "uvicorn", "web:app", "--host", "127.0.0.1", "--port", str(PORT)]
WAIT = 30


def port_busy() -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", PORT)) == 0


deadline = time.monotonic() + WAIT
while port_busy() and time.monotonic() < deadline:
    time.sleep(0.5)

(ROOT / "data").mkdir(exist_ok=True)
with open(ROOT / "data" / "tablero.log", "a", encoding="utf-8") as log:
    sys.exit(subprocess.call(COMMAND, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NO_WINDOW))
