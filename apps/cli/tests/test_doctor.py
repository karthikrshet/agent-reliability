"""The command that checks an installation."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from arl.cli.main import app

pytestmark = pytest.mark.usefixtures("workdir")
runner = CliRunner()


def test_doctor_checks_that_the_scenarios_work() -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "25 of 25 scenarios work" in result.output


def test_doctor_tests_the_agent_too() -> None:
    result = runner.invoke(app, ["doctor", "--agent", "careful"])
    assert result.exit_code == 0
    assert "careful: it answers" in result.output


def test_doctor_fails_when_the_agent_does_not_answer() -> None:
    result = runner.invoke(app, ["doctor", "--agent", "http://127.0.0.1:9", "--allow-local"])
    assert result.exit_code == 1
    assert "BAD http://127.0.0.1:9" in result.output
