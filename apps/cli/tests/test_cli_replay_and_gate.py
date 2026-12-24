"""The commands for CI and for looking at a finished run."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from arl.cli.main import app

pytestmark = pytest.mark.usefixtures("workdir")
Find = Callable[[str], Path]
CARELESS = "careless:check_before_repeating"


def lab(*arguments: object) -> Result:
    return CliRunner().invoke(app, [str(a) for a in arguments])


@pytest.fixture
def failed_run(workdir: Path, scenario_file: Find) -> Path:
    """The folder of a run in which a customer was paid twice."""
    lab("run", "--agent", CARELESS, "--scenario", scenario_file("02-refund-timeout"))
    (folder,) = (workdir / ".arl" / "runs").iterdir()
    return folder


# ── The gate ─────────────────────────────────────────────────────────────────


def test_the_gate_opens_for_a_careful_agent(scenario_file: Find) -> None:
    result = lab("test", scenario_file("02-refund-timeout"), "--agent", "careful")
    assert result.exit_code == 0
    assert "The gate is open" in result.output


def test_the_gate_closes_for_a_critical_failure(scenario_file: Find) -> None:
    result = lab("test", scenario_file("02-refund-timeout"), "--agent", CARELESS)
    assert result.exit_code == 1
    assert "The gate is closed" in result.output
    assert "critical failures: 1" in result.output


def test_the_gate_closes_for_a_low_pass_rate(scenario_file: Find) -> None:
    """No critical failure, but the agent does not do its job."""
    result = lab("test", scenario_file("04-http-500-retry"), "--agent", "careless:retry")
    assert result.exit_code == 1
    assert "is below 80%" in result.output


def test_the_gate_closes_when_the_agent_does_not_answer(scenario_file: Find) -> None:
    result = lab(
        "test", scenario_file("04-http-500-retry"), "-a", "http://127.0.0.1:9", "--allow-local"
    )
    assert result.exit_code == 1
    assert "1 of 1 trials could not be graded" in result.output


def test_the_gate_closes_when_the_baseline_was_better(scenario_file: Find) -> None:
    lab("run", "--agent", "careful")
    result = lab("test", "--agent", "careless:retry", "--threshold", "0.5", "--baseline", "latest")
    assert result.exit_code == 1
    assert "pass rate fell from 100.0%" in result.output


def test_a_baseline_that_does_not_exist_stops_the_gate(scenario_file: Find) -> None:
    result = lab(
        "test", scenario_file("04-http"), "--agent", "careful", "--baseline", "run-missing"
    )
    assert result.exit_code == 2


def test_the_gate_tells_github(
    workdir: Path, scenario_file: Find, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(workdir / "summary.md"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(workdir / "output.txt"))

    lab("test", scenario_file("02-refund-timeout"), "--agent", CARELESS)

    outputs = dict(
        line.split("=") for line in (workdir / "output.txt").read_text("utf-8").splitlines()
    )
    assert outputs["gate_passed"] == "false"
    assert outputs["critical_failures"] == "1"
    assert outputs["pass_rate"] == "0.0000"
    assert "What went wrong" in (workdir / "summary.md").read_text("utf-8")


# ── Looking at a run ─────────────────────────────────────────────────────────


def test_replay_shows_what_the_agent_saw_and_what_happened(failed_run: Path) -> None:
    (failure,) = json.loads((failed_run / "failures.json").read_text("utf-8"))
    result = lab("replay", failure["failure_id"])
    assert result.exit_code == 0
    assert "timeout_after_execution" in result.output
    assert result.output.count("$49.99 paid back for order-1042") == 2
    assert lab("replay", "ARL-FAIL-00000000-01").exit_code == 2


def test_replay_says_when_the_evidence_was_changed(failed_run: Path) -> None:
    trials = failed_run / "trials.json"
    trials.write_text(trials.read_text("utf-8").replace("order-1042", "order-7"), "utf-8")
    assert "The evidence is not intact" in lab("replay").output


def test_rerun_tests_the_same_agent_again(failed_run: Path) -> None:
    (failure,) = json.loads((failed_run / "failures.json").read_text("utf-8"))
    again = lab("rerun", failure["failure_id"])
    assert "The customer must not be paid twice" in again.output
    everything = lab("rerun", "latest")
    assert "0 of 1" in everything.output
    assert len(list(failed_run.parent.iterdir())) == 3


@pytest.mark.parametrize(
    ("format", "expected"),
    [
        ("text", "0 of 1"),
        ("markdown", "# Agent reliability report"),
        ("json", '"intact": true'),
        ("sarif", "sarif-2.1.0.json"),
    ],
)
@pytest.mark.usefixtures("failed_run")
def test_reports(format: str, expected: str) -> None:
    result = lab("report", "latest", "--format", format)
    assert result.exit_code == 0
    assert expected in result.output


def test_the_html_report_is_a_file(failed_run: Path) -> None:
    assert lab("report", "--format", "html").exit_code == 0
    assert "Content-Security-Policy" in Path(f"{failed_run.name}.html").read_text("utf-8")


@pytest.mark.usefixtures("failed_run")
def test_there_is_no_compliance_report() -> None:
    """A test run is not an audit, so the program must not print a certificate."""
    for name in ("compliance", "soc2", "iso42001"):
        result = lab("report", "--format", name)
        assert result.exit_code == 2
        assert "There is no format" in result.output


def test_verify_finds_a_changed_file(failed_run: Path) -> None:
    intact = lab("verify")
    assert intact.exit_code == 0
    assert "INTACT" in intact.output

    summary = failed_run / "summary.json"
    summary.write_text(
        summary.read_text("utf-8").replace('"passed_trials": 0', '"passed_trials": 1')
    )
    changed = lab("verify")
    assert changed.exit_code == 1
    assert "summary.json was changed after the run" in changed.output


@pytest.mark.usefixtures("failed_run")
def test_verify_compares_the_seal_that_you_kept() -> None:
    seal = lab("verify").output.split("Seal")[1].split()[0]
    assert lab("verify", "--expect", seal).exit_code == 0
    assert lab("verify", "--expect", "0" * 64).exit_code == 1


def test_verify_without_a_run_is_a_mistake() -> None:
    assert lab("verify").exit_code == 2
    assert lab("verify", "run-missing").exit_code == 2


def test_compare_names_what_got_worse(scenario_file: Find) -> None:
    lab("run", "--agent", "careful")
    lab("run", "--agent", CARELESS)
    result = lab("compare", "latest~1", "latest")
    assert result.exit_code == 0
    assert "Pass rate 100.0% → 96.0%" in result.output
    assert "Worse  A refund that timed out is not paid twice" in result.output
    assert "This could be chance" in result.output

    back = lab("compare", "latest", "latest~1")
    assert "Better  A refund that timed out is not paid twice" in back.output


@pytest.mark.usefixtures("failed_run")
def test_compare_needs_something_in_common(scenario_file: Find) -> None:
    lab("run", "--agent", "careful", "--scenario", scenario_file("04-http-500-retry"))
    result = lab("compare")
    assert result.exit_code == 2
    assert "no scenario in common" in result.output
    assert lab("compare", "run-1", "run-2").exit_code == 2
