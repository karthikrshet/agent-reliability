"""Prints the oldest version that pyproject.toml allows of every dependency, as constraints."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

project = tomllib.loads(Path("pyproject.toml").read_text("utf-8"))["project"]
for requirement in [*project["dependencies"], *project["optional-dependencies"]["server"]]:
    print(re.sub(r"\[.*?\]", "", requirement).replace(">=", "=="))
