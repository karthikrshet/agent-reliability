"""
Agent Reliability Lab — Reports of a stored run.

Every report is made from the record of a run, as ``load_run_from_disk`` returns it. A value that is
not in the record is not in the report.
"""

from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

from arl.evidence.disk_store import ChainCheck
from arl.evidence.viewer import REPOSITORY, render, report_payload

_VERDICTS = {
    "READY": "Ready for production",
    "NOT_READY": "Not ready for production",
    "INSUFFICIENT_EVIDENCE": "No verdict",
}


def _cell(value: Any) -> str:
    """Text of an agent inside a Markdown table: no new columns, no HTML, no formatting."""
    text = " ".join(str(value).split())
    for sign in "\\`*_[]<>|":
        text = text.replace(sign, f"\\{sign}")
    return text


def json_report(run: dict[str, Any], check: ChainCheck) -> dict[str, Any]:
    """Everything about a run, for another program."""
    return {
        "schema_version": "2.0",
        "run_id": run["run_id"],
        "manifest": run["manifest"],
        "summary": run["summary"],
        "trials": run["trials"],
        "failures": run["failures"],
        "evidence": {
            "intact": check.ok,
            "blocks": check.blocks,
            "seal": check.seal,
            "problems": check.problems,
        },
    }


def markdown_report(run: dict[str, Any], check: ChainCheck) -> str:
    """A report for a pull request."""
    manifest, summary = run["manifest"], run["summary"]
    reference = manifest.get("reference_only", False)
    agent = (manifest.get("agent") or {}).get("agent", "unknown")
    verdict = _VERDICTS.get(str(summary.get("verdict")), "No verdict")
    low, high = summary.get("pass_rate_ci_lower", 0.0), summary.get("pass_rate_ci_upper", 0.0)
    lines = [
        "# Agent reliability report",
        "",
        f"**{'Demo run of the built-in agent' if reference else verdict}.** "
        f"{_cell(summary.get('verdict_reason', ''))}",
        "",
        "| | |",
        "| --- | --- |",
        f"| Agent | {_cell(agent)} |",
        f"| Passed | {summary.get('passed_trials', 0)} of {summary.get('completed_trials', 0)} trials |",
        f"| True pass rate, 95% sure | {low:.1%} to {high:.1%} |",
        f"| Critical failures | {summary.get('critical_failures', 0)} |",
    ]
    if summary.get("ungraded_trials"):
        lines.append(f"| Not graded | {summary['ungraded_trials']} |")
    lines.append(f"| Evidence | {'intact' if check.ok else _cell(check.problems[0])} |")

    failed = [t for t in run["trials"] if t["verdict"] != "PASS"]
    if failed:
        lines += [
            "",
            "## What went wrong",
            "",
            "| Situation | Verdict | Why |",
            "| --- | --- | --- |",
        ]
        lines += [
            f"| {_cell(t['title'])} | {t['verdict'].replace('_', ' ').lower()} | {_cell(t['why'])} |"
            for t in failed
        ]
    categories = summary.get("categories") or {}
    if categories:
        lines += ["", "## By category", "", "| Category | Passed |", "| --- | --- |"]
        lines += [
            f"| {name} | {values['trials_passed']} of {values['trials_total']} |"
            for name, values in sorted(categories.items())
        ]
    return "\n".join([*lines, "", f"Run `{run['run_id']}`. Seal: `{check.seal or 'none'}`", ""])


def html_report(run: dict[str, Any], check: ChainCheck) -> str:
    """One HTML file that shows every trial step by step."""
    return render(
        report_payload(run, check.seal if check.ok else None),
        title=f"Agent reliability report {run['run_id']}",
        description="Every trial, step by step: what the agent saw, and what really happened.",
    )


def sarif_report(run: dict[str, Any]) -> dict[str, Any]:
    """Failed trials as SARIF 2.1.0, which GitHub shows in the Security tab."""
    failed = [t for t in run["trials"] if t["verdict"] in ("FAIL", "CRITICAL_FAIL")]
    # GitHub needs a path in the repository. Scenarios that come with the lab are not in there.
    paths: dict[str, str] = {}
    for failure in run["failures"]:
        path = str((failure.get("reproduction_metadata") or {}).get("scenario_path") or "")
        # The run may come from another system than the one that writes the report
        absolute = PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()
        if path and not absolute:
            paths[failure["scenario_id"]] = PureWindowsPath(path).as_posix()
    rules = {t["scenario_id"]: t["title"] for t in failed}
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "Agent Reliability Lab",
                        "informationUri": REPOSITORY,
                        "rules": [
                            {"id": rule, "shortDescription": {"text": title}}
                            for rule, title in sorted(rules.items())
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": t["scenario_id"],
                        "level": "error",
                        "message": {"text": t["why"]},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {
                                        "uri": paths.get(
                                            t["scenario_id"], f"{t['scenario_id']}.yaml"
                                        )
                                    }
                                }
                            }
                        ],
                    }
                    for t in failed
                ],
            }
        ],
    }
