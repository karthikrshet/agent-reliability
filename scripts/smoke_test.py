"""Tests an agent through a running dashboard, and checks that the result is right.

python scripts/smoke_test.py http://localhost:3000
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from typing import Any


def ask(path: str, body: dict[str, Any] | None = None) -> Any:
    request = urllib.request.Request(  # noqa: S310
        f"{sys.argv[1]}/api/v1{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.load(response)


def main() -> None:
    project = ask("/projects", {"name": "Smoke test"})
    agent = ask(
        f"/projects/{project['id']}/agents",
        {
            "name": "Careless",
            "framework": "reference",
            "metadata": {"without": ["check_before_repeating"]},
        },
    )
    run = ask(
        "/runs",
        {
            "project_id": project["id"],
            "agent_version_id": agent["latest_version_id"],
            "trials_per_scenario": 2,
        },
    )
    for _ in range(120):
        if run["state"] in ("COMPLETED", "FAILED"):
            break
        time.sleep(0.5)
        run = ask(f"/runs/{run['id']}")
    print(json.dumps(run, indent=2))
    evidence = ask(f"/runs/{run['id']}/evidence")
    print(json.dumps(evidence, indent=2))
    result = (run["state"], run["passed_trials"], run["critical_failures"], run["ungraded_trials"])
    if result != ("COMPLETED", 48, 2, 0) or not evidence["integrity_verified"]:
        sys.exit(f"Expected 48 of 50 trials to pass and 2 to be critical, not {result}")


if __name__ == "__main__":
    main()
