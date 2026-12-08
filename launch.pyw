"""Quiet launcher for Couch Hub (what the Start menu and desktop shortcuts run).

If Couch Hub is already running, bring the hub up. Otherwise start it with no console window.
  launch.pyw               open the hub
  launch.pyw --background  just make sure it's running (used by "Start with Windows")
"""
import os
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 8765
background = "--background" in sys.argv


def running():
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1):
            return True
    except OSError:
        return False


if running():
    if not background:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/action", data=b'{"action":"home"}',
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30).read()
        except Exception:
            pass
else:
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pyw if pyw.exists() else sys.executable)
    args = [exe, str(HERE / "couch_hub.py")] + (["--no-browser"] if background else [])
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # detached, own process group
    log = open(HERE / "couch_hub.log", "a", encoding="utf-8")   # quiet runs keep a log here
    subprocess.Popen(args, cwd=HERE, creationflags=flags, stdin=subprocess.DEVNULL, stdout=log,
                     stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"})
