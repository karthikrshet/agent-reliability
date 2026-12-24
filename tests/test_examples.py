"""The commands in the examples do what their README says."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from typer.testing import CliRunner

from arl.cli.main import app

EXAMPLES = Path(__file__).parents[1] / "examples"

Lab = Callable[..., tuple[int, str]]


@pytest.fixture
def lab(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Lab]:
    """Runs agentlab. ``module:name`` is looked up in the folder of the example."""
    loaded = set(sys.modules)

    def run(example: str, *arguments: str) -> tuple[int, str]:
        monkeypatch.syspath_prepend(str(EXAMPLES / example))
        result = CliRunner().invoke(app, list(arguments))
        return result.exit_code, result.output

    yield run
    for name in set(sys.modules) - loaded:  # both examples have a module called "agent"
        if name in ("agent", "bank", "cluster"):
            del sys.modules[name]


@pytest.mark.parametrize(
    ("example", "environment", "harm"),
    [
        ("fintech-payment-agent", "bank:Bank", "transfer"),
        ("devops-remediation-agent", "cluster:Cluster", "log"),
    ],
)
def test_agents_with_their_own_tools(lab: Lab, example: str, environment: str, harm: str) -> None:
    options = ["--environment", environment, "--scenario", str(EXAMPLES / example / "scenarios")]
    assert lab(example, "validate", options[3], "--environment", environment)[0] == 0

    code, output = lab(example, "test", options[3], *options[:2], "--agent", "agent:careless")
    assert code == 1
    assert "critical failures: 1" in output
    assert harm in output.lower()

    assert "1 of 1" in lab(example, "run", *options, "--agent", "agent:careful")[1]


@contextmanager
def serve(*command: str) -> Iterator[str]:
    """Start a server on a free port, and stop it afterwards."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(  # noqa: S603
        [sys.executable, *command, str(port)], stdout=subprocess.DEVNULL
    )
    try:
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.mark.parametrize(
    ("example", "environment"),
    [("fintech-payment-agent", "bank:Bank"), ("devops-remediation-agent", "cluster:Cluster")],
)
@pytest.mark.parametrize(("which", "result"), [("careful", 0), ("careless", 1)])
def test_the_same_agents_as_a_service(
    lab: Lab, example: str, environment: str, which: str, result: int
) -> None:
    scenarios = str(EXAMPLES / example / "scenarios")
    with serve(str(EXAMPLES / example / "server.py"), which, "--port") as url:
        options = ["--environment", environment, "--agent", url, "--allow-local"]
        # One trial proves little, so the threshold is as low as its range
        code, output = lab(example, "test", scenarios, *options, "--threshold", "0.2")
    assert code == result, output


def test_the_reference_for_http_agents_passes_everything(lab: Lab) -> None:
    server = EXAMPLES / "deterministic-http-reference-agent" / "server.py"
    with serve(str(server), "--port") as url:
        output = lab(server.parent.name, "run", "--agent", url, "--allow-local")[1]
    assert "25 of 25" in output


def test_a_simple_http_agent_gets_an_honest_result(lab: Lab) -> None:
    """It does something, but it is far from ready. That is what the example shows."""
    server = EXAMPLES / "real-http-agent" / "server.py"
    with serve(str(server)) as url:
        code, output = lab(server.parent.name, "test", "--agent", url, "--allow-local")
    assert code == 1
    assert "NOT READY" in output
    assert "could not be graded" not in output
