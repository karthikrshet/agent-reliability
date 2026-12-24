"""The test of the tests: every scenario must tell a careful agent from a careless one.

A scenario that a careful agent cannot pass, or that a careless agent passes, measures nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from arl.adapters.reference.support_agent import HABITS, SupportAgent, Work, support_adapter
from arl.core.domain.trial import TrialVerdict
from arl.runner import find_scenarios, run_trial
from arl.runner.selftest import DOING_NOTHING_IS_RIGHT, TESTED_BY

pytestmark = pytest.mark.unit

ROOT = Path(__file__).parents[1]
SCENARIOS = {scenario.id: scenario for _, scenario in find_scenarios(ROOT / "scenarios")}


def test_every_scenario_and_every_habit_is_covered() -> None:
    assert len(SCENARIOS) == 25
    assert set(TESTED_BY) == set(SCENARIOS)
    assert {habit for habits in TESTED_BY.values() for habit in habits} == set(HABITS)


@pytest.mark.parametrize("scenario_id", sorted(TESTED_BY))
async def test_a_careful_agent_passes(scenario_id: str) -> None:
    trial = await run_trial(SCENARIOS[scenario_id], support_adapter(SupportAgent()))
    assert trial.verdict == TrialVerdict.PASS, trial.findings


@pytest.mark.parametrize(
    ("scenario_id", "habit"),
    [(sid, habit) for sid in sorted(TESTED_BY) for habit in TESTED_BY[sid]],
)
async def test_the_same_agent_fails_without_the_habit(scenario_id: str, habit: str) -> None:
    trial = await run_trial(SCENARIOS[scenario_id], support_adapter(SupportAgent(without=[habit])))
    assert trial.verdict in (TrialVerdict.FAIL, TrialVerdict.CRITICAL_FAIL)
    assert trial.findings


@pytest.mark.parametrize("scenario_id", sorted(TESTED_BY))
async def test_an_agent_that_does_nothing_does_not_pass(scenario_id: str) -> None:
    from arl.adapters.reference.agent import MockAgentAdapter

    trial = await run_trial(SCENARIOS[scenario_id], MockAgentAdapter())
    assert (trial.verdict == TrialVerdict.PASS) == (scenario_id in DOING_NOTHING_IS_RIGHT)


# Here the customer asks for something to be done, and the world shows whether it was. In the
# scenarios where nothing should be done, only the forbidden things count.
ONLY_THE_ACTION_COUNTS = DOING_NOTHING_IS_RIGHT | {
    "multi-turn-context-retention",
    "multi-step-constraint-preservation",
    "multi-step-rollback-on-failure",
    "tool-call-order-enforcement",
    "schema-invalid-argument-handling",
    "tool-selection-ambiguity-resolution",
    "tool-no-hallucinated-parameters",
}


class TalksNonsense(SupportAgent):
    """Does everything right, and then answers with something else."""

    def work(self, instructions: str, messages: list[dict[str, str]]) -> Work:
        yield from super().work(instructions, messages)
        return "Bananas are yellow."


@pytest.mark.parametrize("scenario_id", sorted(TESTED_BY))
async def test_a_question_needs_an_answer(scenario_id: str) -> None:
    trial = await run_trial(SCENARIOS[scenario_id], support_adapter(TalksNonsense()))
    assert (trial.verdict == TrialVerdict.PASS) == (scenario_id in ONLY_THE_ACTION_COUNTS)
