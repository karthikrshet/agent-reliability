"""Starts the reference agent, tests it over HTTP, and stops it."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import httpx

URL = "http://127.0.0.1:8088"


def main() -> int:
    server = subprocess.Popen([sys.executable, str(Path(__file__).with_name("server.py"))])
    try:
        for _ in range(50):
            try:
                httpx.get(f"{URL}/healthz", timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.2)
        command = [sys.executable, "-m", "arl.cli.main", "run", "--agent", URL, "--allow-local"]
        return subprocess.call(command)
    finally:
        server.terminate()
        server.wait()


if __name__ == "__main__":
    raise SystemExit(main())
