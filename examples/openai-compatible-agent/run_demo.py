"""Tests a model that runs on this computer with Ollama.

ollama pull llama3.1
python examples/openai-compatible-agent/run_demo.py llama3.1
"""

from __future__ import annotations

import subprocess
import sys

BASE_URL = "http://127.0.0.1:11434/v1"


def main() -> int:
    model = sys.argv[1] if len(sys.argv) > 1 else "llama3.1"
    command = [sys.executable, "-m", "arl.cli.main", "run", "--agent", f"openai:{model}"]
    return subprocess.call([*command, "--base-url", BASE_URL, "--allow-local"])


if __name__ == "__main__":
    raise SystemExit(main())
