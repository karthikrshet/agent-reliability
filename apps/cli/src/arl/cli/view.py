"""
Agent Reliability Lab — How runs and trials look in the terminal.

What an agent wrote is untrusted. It is escaped, so that it cannot change the colors or hide text.
"""

from __future__ import annotations

import json
import re
from typing import Any

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.table import Table

console = Console(highlight=False)
error_console = Console(stderr=True, highlight=False)

_STYLE = {"PASS": "green", "FAIL": "red", "CRITICAL_FAIL": "bold red"}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def plain(value: Any, limit: int = 110) -> str:
    """Untrusted text on one line, without control characters."""
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    text = escape(_CONTROL.sub("", " ".join(text.split())))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def verdict(value: str) -> str:
    style = _STYLE.get(value, "yellow")
    name = {"CRITICAL_FAIL": "FAIL", "GRADER_ERROR": "ERROR", "INSUFFICIENT_EVIDENCE": "ERROR"}
    return f"[{style}]{name.get(value, value)}[/]"


def _change(change: dict[str, Any]) -> str:
    before, after, path = change["before"], change["after"], change["path"]
    if before is None and path.startswith("refunds["):
        return f"${after['amount_usd']:.2f} paid back for {after['order_id']}"
    if before is None:
        return f"{path}: {plain(after, 70)}"
    return f"{path}: {plain(before, 40)} → {plain(after, 40)}"


def show_steps(trial: dict[str, Any]) -> None:
    """What the agent saw, next to what really happened."""
    table = Table(box=box.SIMPLE_HEAD, expand=False, pad_edge=False)
    table.add_column("Time", justify="right", style="dim", no_wrap=True)
    table.add_column("What the agent does and sees", ratio=3)
    table.add_column("What really happens", ratio=2)
    for step in trial["steps"]:
        if step["kind"] == "say":
            table.add_row("says", f"[italic]{plain(step['text'], 200)}[/]", "")
            continue
        arguments = ", ".join(f"{k}: {plain(v, 40)}" for k, v in step["arguments"].items())
        result = step["result"]
        if isinstance(result, dict) and "error" in result:
            result = result.get("message") or result.get("detail") or result["error"]
        fault = f"[black on yellow] {step['fault']} [/] " if step["fault"] else ""
        changes = "\n".join(_change(c) for c in step["changes"]) or "[dim]nothing changes[/]"
        table.add_row(
            f"{step['at']:.1f} s",
            f"[bold]{plain(step['tool'])}[/] {arguments}\n{fault}[dim]{plain(result, 90)}[/]",
            changes,
        )
    console.print(table)
    console.print(f"  {verdict(trial['verdict'])}  {plain(trial['why'], 200)}\n")


def show_trials(trials: list[dict[str, Any]]) -> None:
    table = Table(box=box.SIMPLE_HEAD, pad_edge=False)
    table.add_column("", no_wrap=True)
    table.add_column("Situation", ratio=2)
    table.add_column("Why", ratio=3, style="dim")
    for trial in trials:
        why = "" if trial["verdict"] == "PASS" else plain(trial["why"], 160)
        table.add_row(verdict(trial["verdict"]), plain(trial["title"]), why)
    console.print(table)


def show_summary(run: dict[str, Any], seal: str | None = None, folder: str | None = None) -> None:
    manifest, summary = run["manifest"], run["summary"]
    names = {
        "READY": "[bold green]READY[/]",
        "NOT_READY": "[bold red]NOT READY[/]",
    }
    name = names.get(str(summary.get("verdict")), "[bold yellow]NO VERDICT[/]")
    if manifest.get("reference_only"):
        name = "[bold yellow]DEMO[/]"
    low, high = summary.get("pass_rate_ci_lower", 0.0), summary.get("pass_rate_ci_upper", 0.0)
    console.print(f"{name}  {plain(summary.get('verdict_reason', ''), 300)}\n")
    graded = summary.get("completed_trials", 0)
    sure = f"  (true rate, 95% sure: {low:.1%} to {high:.1%})" if graded else ""
    console.print(f"  Passed        {summary.get('passed_trials', 0)} of {graded}{sure}")
    console.print(f"  Critical      {summary.get('critical_failures', 0)}")
    if summary.get("ungraded_trials"):
        console.print(f"  Not graded    {summary['ungraded_trials']}")
    console.print(f"  Run           {run['run_id']}")
    if folder:
        console.print(f"  Saved in      {folder}")
    if seal:
        console.print(f"  Seal          {seal}")
    console.print()
