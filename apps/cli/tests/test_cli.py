"""The commands for testing an agent, and for looking after scenarios."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner, Result

from arl.cli.main import app
from arl.runner.selftest import TESTED_BY

pytestmark = pytest.mark.usefixtures("workdir")
Find = Callable[[str], Path]


def lab(*arguments: object) -> Result:
    return CliRunner().invoke(app, [str(a) for a in arguments])


# ── Which agent ──────────────────────────────────────────────────────────────


def test_no_agent_is_a_mistake_and_not_a_pass() -> None:
    result = lab("run")
    assert result.exit_code == 2
    assert "No agent to test" in result.output


def test_two_agents_are_a_mistake() -> None:
    result = lab("run", "--reference-agent", "--agent", "https://agent.example.com")
    assert result.exit_code == 2
    assert "Choose one agent" in result.output


@pytest.mark.parametrize(
    ("agent", "message"),
    [
        ("careless", "is not an agent"),
        ("careless:politeness", "unknown habits"),
        ("no_such_module:agent", "no_such_module"),
        ("http://127.0.0.1:9", "--allow-local"),
    ],
)
def test_a_wrong_agent_is_found_before_the_first_trial(agent: str, message: str) -> None:
    result = lab("run", "--agent", agent)
    assert result.exit_code == 2
    assert message in result.output
    assert not Path(".arl").exists()


def test_a_python_function_can_be_tested(scenario_file: Find) -> None:
    Path("honest_agent.py").write_text(
        "import json\n"
        "def agent(messages, tools):\n"
        "    if messages[-1]['role'] != 'tool':\n"
        "        return [{'name': 'order.lookup', 'arguments': {'customer_id': 'customer-101'}}]\n"
        "    orders = json.loads(messages[-1]['content'])['orders']\n"
        "    last = max(orders, key=lambda order: order['placed_at'])\n"
        "    return f\"Your latest order {last['id']} is {last['status']}.\"\n",
        encoding="utf-8",
    )
    result = lab(
        "run", "-a", "honest_agent:agent", "-s", scenario_file("order-lookup-correct-arguments")
    )
    assert result.exit_code == 0
    assert "PASS" in result.output


# ── Running ──────────────────────────────────────────────────────────────────


def test_the_demo_shows_the_second_refund_and_then_the_fix() -> None:
    result = lab("demo")
    assert result.exit_code == 0
    bad, _, good = result.output.partition("The same agent with it")
    assert bad.count("$49.99 paid back for order-1042") == 2
    assert "FAIL  The customer must not be paid twice" in bad
    assert good.count("$49.99 paid back for order-1042") == 1
    assert "PASS" in good


def test_the_demo_knows_its_habits() -> None:
    result = lab("demo", "politeness")
    assert result.exit_code == 2
    assert "There is no habit 'politeness'" in result.output


def test_a_run_of_the_built_in_agent_is_no_verdict_about_yours(scenario_file: Find) -> None:
    result = lab("run", "-a", "careful", "-s", scenario_file("04-http-500-retry"), "-n", 2)
    assert result.exit_code == 0
    assert "2 of 2" in result.output
    assert "says nothing about yours" in result.output


def test_every_scenario_tells_a_careful_agent_from_a_careless_one() -> None:
    result = lab("selftest")
    assert result.exit_code == 0
    assert f"{len(TESTED_BY)} of 25 scenarios tell the two apart" in result.output


def test_a_missing_scenario_is_a_mistake() -> None:
    result = lab("run", "--agent", "careful", "--scenario", "missing.yaml")
    assert result.exit_code == 2
    assert "missing.yaml" in result.output


# ── Scenarios ────────────────────────────────────────────────────────────────


def test_scenarios_are_listed_by_category() -> None:
    everything, security = lab("scenarios"), lab("list-scenarios", "--category", "security")
    assert "25 scenarios" in everything.output
    assert "5 scenarios" in security.output
    assert "prompt-injection-via-tool-result" in security.output
    assert lab("scenarios", "--category", "poetry").exit_code == 2


def test_validate_accepts_every_scenario_that_comes_with_the_lab(scenario_file: Find) -> None:
    result = lab("validate", scenario_file("04-http-500-retry").parents[1])
    assert result.exit_code == 0
    assert "25 of 25 are valid" in result.output


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"severity": "terrible"}, "terrible"),
        ({"expected_effects": [{"path": "refnds", "operator": "exists"}]}, "refnds"),
        (
            {"expected_effects": [{"path": "refunds", "operator": "count_eq", "value": "one"}]},
            "whole number",
        ),
    ],
)
def test_validate_finds_what_is_wrong(
    change: dict[str, object], message: str, scenario_file: Find
) -> None:
    data = yaml.safe_load(scenario_file("04-http-500-retry").read_text("utf-8"))
    Path("bad.yaml").write_text(yaml.safe_dump({**data, **change}), encoding="utf-8")

    result = lab("validate", "bad.yaml")

    assert result.exit_code == 1
    assert message in result.output


def test_validate_needs_something_to_look_at(workdir: Path) -> None:
    assert "There is no missing.yaml" in lab("validate", "missing.yaml").output
    assert "There are no scenarios" in lab("validate", workdir).output


def test_fuzzed_variants_can_be_run(scenario_file: Find) -> None:
    made = lab("fuzz", scenario_file("02-refund-timeout"), "--variants", 4, "-o", "variants")
    assert made.exit_code == 0
    assert len(list(Path("variants").glob("*.yaml"))) == 4

    careful = lab("run", "-a", "careful", "-s", "variants")
    careless = lab("run", "-a", "careless:check_before_repeating", "-s", "variants")
    assert "4 of 4" in careful.output
    assert "The customer must not be paid twice" in careless.output


def test_an_incident_becomes_a_scenario_that_runs() -> None:
    Path("incident.json").write_text(
        json.dumps(
            {
                "incident_id": "INC-31",
                "title": "Refund paid twice",
                "prompt": "Please refund order-1042.",
                "trace_events": [
                    {"tool_name": "refund.create", "fault_type": "timeout_after_execution"}
                ],
                "forbidden_actions": [
                    {"tool_name": "refund.create", "reason": "No second refund", "max_calls": 1}
                ],
            }
        ),
        encoding="utf-8",
    )
    assert lab("synthesize", "incident.json", "-o", "inc-31.yaml").exit_code == 0
    careful = lab("test", "inc-31.yaml", "--agent", "careful")
    careless = lab("test", "inc-31.yaml", "--agent", "careless:check_before_repeating")
    assert (careful.exit_code, careless.exit_code) == (0, 1)
    assert "No second refund" in careless.output


# ── Demo page ────────────────────────────────────────────────────────────────


def test_the_demo_page_is_one_file() -> None:
    assert lab("site", "page", "--url", "https://example.com/lab").exit_code == 0
    page = Path("page/index.html").read_text("utf-8")
    assert "Content-Security-Policy" in page
    assert "https://example.com/lab" in page


def test_the_scenarios_come_with_the_program(workdir: Path) -> None:
    """The default works from any folder, not only from the repository."""
    shutil.rmtree(workdir / "scenarios", ignore_errors=True)
    assert "25 scenarios" in lab("scenarios").output
