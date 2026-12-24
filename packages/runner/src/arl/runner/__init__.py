"""Agent Reliability Lab — Run scenarios against an agent.

The command line, the server, the worker and the MCP server all use this package, so the same
agent gets the same verdict everywhere.
"""

from arl.runner.run import (
    RunRecord,
    TrialRecord,
    record_trial,
    run_evaluation,
    run_trial,
    summarize,
)
from arl.runner.scenarios import find_scenarios, scenarios_dir
from arl.runner.store import save_run, save_trials
from arl.runner.target import Environment, Target

__all__ = [
    "Environment",
    "RunRecord",
    "Target",
    "TrialRecord",
    "find_scenarios",
    "record_trial",
    "run_evaluation",
    "run_trial",
    "save_run",
    "save_trials",
    "scenarios_dir",
    "summarize",
]
