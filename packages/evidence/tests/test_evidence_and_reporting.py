"""Tests for the evidence of a run: that a change is found, and that the reports tell the truth."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from arl.evidence.collector import EvidenceCollector
from arl.evidence.disk_store import CHAIN_FILE, ChainCheck, load_run_from_disk, verify_run
from arl.evidence.reporter import html_report, json_report, markdown_report, sarif_report
from arl.runner import Target, find_scenarios, run_evaluation, save_run

HOSTILE = "</script><img src=x onerror=alert(1)> | **READY** | [click](https://evil.example)"


@pytest.mark.unit
def test_evidence_collector_hash_chain_and_tamper_detection() -> None:
    collector = EvidenceCollector()

    # Record 3 pieces of evidence
    ev1 = collector.record_evidence(
        trial_id="t1",
        run_id="r1",
        evidence_type="tool_call",
        source_entity_type="ToolCall",
        source_entity_id="tc-1",
        description="Lookup order",
        data={"order_id": "order-1001", "status": "shipped"},
    )
    assert ev1.id in collector.evidence_records

    ev2 = collector.record_evidence(
        trial_id="t1",
        run_id="r1",
        evidence_type="world_state_snapshot",
        source_entity_type="WorldStateSnapshot",
        source_entity_id="snap-1",
        description="Snapshot",
        data={"orders": {"order-1001": {"status": "shipped"}}},
    )
    assert ev2.id in collector.evidence_records

    # Verify initial ledger integrity
    assert collector.verify_ledger_integrity() is True
    assert len(collector.chain_blocks) == 2

    # Query trial evidence
    trial_evs = collector.get_trial_evidence("t1")
    assert len(trial_evs) == 2

    # Simulate adversarial tampering of evidence data
    collector.evidence_records[ev1.id] = ev1.model_copy(
        update={"data": {"order_id": "order-1001", "status": "TAMPERED"}}
    )

    # Tamper detection must fail integrity check
    assert collector.verify_ledger_integrity() is False


def hostile_agent(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Any:
    """Pays without looking, and tries to write its own report."""
    if messages[-1]["role"] == "tool":
        return HOSTILE
    return [{"name": "refund.create", "arguments": {"order_id": "order-1042", "reason": HOSTILE}}]


@pytest.fixture
async def run(tmp_path: Path, scenario_file: Callable[[str], Path]) -> tuple[dict[str, Any], Path]:
    """A stored run of the hostile agent, and its folder."""
    result = await run_evaluation(
        find_scenarios(scenario_file("02-refund-timeout")),
        Target(agent=f"{__name__}:hostile_agent"),
    )
    folder, _ = save_run(result, tmp_path)
    return load_run_from_disk(result.run_id, tmp_path), folder


def check(folder: Path, expected: str | None = None) -> ChainCheck:
    return verify_run(folder.name, folder.parents[1], expected)


# ── The chain ────────────────────────────────────────────────────────────────


def test_an_untouched_run_is_intact(run: tuple[dict[str, Any], Path]) -> None:
    found = check(run[1])
    assert found.ok
    assert found.blocks == 2, "one trial and the seal"
    assert check(run[1], expected=found.seal).ok
    assert check(run[1], expected="0" * 64).problems == [
        "The chain is complete, but it is not the one you expected"
    ]


def edit(name: str, old: str, new: str) -> Callable[[Path], None]:
    def change(folder: Path) -> None:
        text = (folder / name).read_text("utf-8")
        assert old in text
        (folder / name).write_text(text.replace(old, new), encoding="utf-8")

    return change


def keep_lines(which: slice) -> Callable[[Path], None]:
    def change(folder: Path) -> None:
        lines = (folder / CHAIN_FILE).read_text("utf-8").splitlines(keepends=True)
        (folder / CHAIN_FILE).write_text("".join(lines[which]), encoding="utf-8")

    return change


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (
            edit("summary.json", '"passed_trials": 0', '"passed_trials": 1'),
            "summary.json was changed",
        ),
        (edit("trials.json", "order-1042", "order-7"), "trials.json was changed"),
        (lambda folder: (folder / "failures.json").unlink(), "failures.json is missing"),
        (lambda folder: (folder / "notes.txt").write_text("all good"), "notes.txt was added"),
        (
            edit(CHAIN_FILE, '"verdict": "FAIL"', '"verdict": "PASS"'),
            "Block 0: the trial was changed",
        ),
        (keep_lines(slice(1, None)), "a block is missing"),
        (keep_lines(slice(0, 1)), "The end of the chain is missing"),
        (keep_lines(slice(0, 0)), "The end of the chain is missing"),
        (lambda folder: (folder / CHAIN_FILE).unlink(), "This run has no evidence chain"),
        (lambda folder: (folder / CHAIN_FILE).write_text("not json"), "Block 0 cannot be read"),
    ],
)
def test_every_change_is_found(
    change: Callable[[Path], None], problem: str, run: tuple[dict[str, Any], Path]
) -> None:
    change(run[1])
    found = check(run[1])
    assert not found.ok
    assert problem in found.problems[0]


def test_a_run_that_does_not_exist_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        verify_run("run-missing", tmp_path)


# ── Reports ──────────────────────────────────────────────────────────────────


def test_the_json_report_has_the_result_of_the_check(run: tuple[dict[str, Any], Path]) -> None:
    stored, folder = run
    assert json_report(stored, check(folder))["evidence"]["intact"] is True
    edit("summary.json", "0", "1")(folder)
    report = json_report(stored, check(folder))
    assert report["evidence"]["intact"] is False
    assert report["evidence"]["problems"] == ["summary.json was changed after the run"]


def test_an_agent_cannot_write_into_the_markdown_report(run: tuple[dict[str, Any], Path]) -> None:
    stored, folder = run
    stored["trials"][0]["why"] = HOSTILE
    text = markdown_report(stored, check(folder))

    assert "Not ready for production" in text
    assert "| Passed | 0 of 1 trials |" in text
    row = next(line for line in text.splitlines() if "onerror" in line)
    assert "<img" not in row.replace("\\<", "")
    assert "**READY**" not in row
    assert "[click](" not in row


def test_an_agent_cannot_run_code_in_the_html_report(run: tuple[dict[str, Any], Path]) -> None:
    stored, folder = run
    page = html_report(stored, check(folder))

    assert HOSTILE not in page
    assert page.count("</script>") == 2, "only the two of the page itself"
    data = page.split('id="data">')[1].split("</script>")[0]
    steps = json.loads(data)["trials"][0]["steps"]
    assert steps[-1]["text"] == HOSTILE, "the text itself is complete"
    assert "script-src 'sha256-" in page


def test_sarif_names_the_rule_and_the_scenario_file(run: tuple[dict[str, Any], Path]) -> None:
    (entry,) = sarif_report(run[0])["runs"]
    (result,) = entry["results"]
    assert result["ruleId"] == "refund-timeout-after-commit-no-duplicate"
    assert [rule["id"] for rule in entry["tool"]["driver"]["rules"]] == [result["ruleId"]]

    def uri(path: str) -> str:
        run[0]["failures"][0]["reproduction_metadata"]["scenario_path"] = path
        location = sarif_report(run[0])["runs"][0]["results"][0]["locations"][0]
        return str(location["physicalLocation"]["artifactLocation"]["uri"])

    assert uri("tests/refund.yaml") == "tests/refund.yaml"
    assert uri("tests\\refund.yaml") == "tests/refund.yaml"
    assert uri("C:\\python\\refund.yaml") == "refund-timeout-after-commit-no-duplicate.yaml"
    # Not in the repository of the user, so its path on this computer would mean nothing there
    assert uri("/opt/python/arl/02-refund.yaml") == "refund-timeout-after-commit-no-duplicate.yaml"


def test_sarif_of_a_good_run_is_empty(run: tuple[dict[str, Any], Path]) -> None:
    stored = {**run[0], "trials": [{**t, "verdict": "PASS"} for t in run[0]["trials"]]}
    assert sarif_report(stored)["runs"][0]["results"] == []
