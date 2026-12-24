"""
Agent Reliability Lab — Command line (agentlab).

    agentlab demo                          an agent pays a customer twice, and one that does not
    agentlab run --agent my_module:agent   test your agent
    agentlab test --agent ...              the same for CI: exit code 1 if it is not good enough
    agentlab report --format html          one page with every step of the last run
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import sys
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from rich.markup import escape
from rich.progress import Progress, SpinnerColumn, TextColumn

from arl.adapters.reference.support_agent import HABITS, SupportAgent, support_adapter
from arl.cli import view
from arl.cli.view import console, error_console
from arl.core.errors import ARLError
from arl.evidence.disk_store import list_runs_on_disk, load_run_from_disk, verify_run
from arl.evidence.reporter import html_report, json_report, markdown_report, sarif_report
from arl.grading_engine.stats import compare_runs
from arl.runner import RunRecord, Target, find_scenarios, run_evaluation, run_trial, save_run
from arl.runner.selftest import TESTED_BY, prove
from arl.runner.target import CAREFUL
from arl.scenario_engine.fuzzer import ScenarioFuzzer
from arl.scenario_engine.schema import ParsedScenario
from arl.scenario_engine.synthesizer import IncidentSynthesizer

app = typer.Typer(
    name="agentlab",
    help="Break your AI agent before production does.",
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

STORE = Path(".arl")
WRONG_USE = 2


def _fail(message: str, code: int = WRONG_USE) -> NoReturn:
    error_console.print(f"[bold red]Error:[/] {escape(message)}")
    raise typer.Exit(code)


@app.callback()
def _setup(
    verbose: Annotated[bool, typer.Option("--verbose", help="Show what the engine logs")] = False,
) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.CRITICAL, stream=sys.stderr)
    logging.getLogger().setLevel(logging.INFO if verbose else logging.CRITICAL)


# ── Options that several commands share ──────────────────────────────────────

AgentOption = Annotated[
    str | None,
    typer.Option(
        "--agent",
        "-a",
        help=(
            "The agent to test: my_module:my_agent, an https:// address, openai:<model>, "
            "or the built-in careful / careless:<habit>"
        ),
    ),
]
BaseUrlOption = Annotated[
    str | None,
    typer.Option("--base-url", "--openai-base-url", help="Address of the API for openai:<model>"),
]
LocalOption = Annotated[
    bool, typer.Option("--allow-local", help="Allow an agent or model on this computer")
]
EnvironmentOption = Annotated[
    str | None,
    typer.Option("--environment", "-e", help="Your own tools: my_module:MyEnvironment"),
]
ScenarioOption = Annotated[
    Path | None,
    typer.Option("--scenario", "-s", help="A scenario file or a folder. Default: all 25"),
]
TrialsOption = Annotated[int, typer.Option("--trials", "-n", min=1, help="Trials per scenario")]
SeedOption = Annotated[int, typer.Option("--seed", help="Recorded with the run")]
ThresholdOption = Annotated[
    float,
    typer.Option("--threshold", "-t", min=0, max=0.999, help="Pass rate that production needs"),
]
UrlOption = Annotated[str | None, typer.Option("--agent-url", "-u", hidden=True)]
ModelOption = Annotated[str | None, typer.Option("--openai-model", hidden=True)]
ReferenceOption = Annotated[bool, typer.Option("--reference-agent", hidden=True)]


def _target(
    agent: str | None,
    base_url: str | None,
    allow_local: bool,
    agent_url: str | None,
    openai_model: str | None,
    reference_agent: bool,
    environment: str | None = None,
) -> Target:
    given = [
        agent,
        agent_url,
        f"openai:{openai_model}" if openai_model else None,
        "careful" if reference_agent else None,
    ]
    chosen = [value for value in given if value]
    if not chosen:
        _fail(
            "No agent to test. For example:\n"
            "  agentlab run --agent my_module:my_agent\n"
            "  agentlab run --agent https://agent.example.com\n"
            "  agentlab run --agent openai:llama3.1 --base-url http://127.0.0.1:11434/v1 "
            "--allow-local"
        )
    if len(chosen) > 1:
        _fail(f"Choose one agent, not {len(chosen)}: {', '.join(chosen)}")
    if allow_local:
        # The adapters block this computer unless both are set. The option is the consent.
        os.environ["ARL_ENVIRONMENT"] = "development"
        os.environ["ARL_ALLOW_LOCALHOST_TARGETS"] = "true"
    return Target(agent=chosen[0], base_url=base_url, environment=environment)


def _scenarios(path: Path | None) -> list[tuple[Path, ParsedScenario]]:
    try:
        return find_scenarios(path)
    except (OSError, ARLError) as exc:
        _fail(str(exc))


def _evaluate(
    target: Target,
    scenarios: list[tuple[Path, ParsedScenario]],
    trials: int,
    seed: int,
    threshold: float,
) -> tuple[RunRecord, dict[str, Any]]:
    """Run, save and show."""
    try:
        target.factory()()  # finds a wrong address or module before the first trial
        target.make_environment()
    except Exception as exc:
        text = str(exc)
        if "ARL_ALLOW_LOCALHOST_TARGETS" in text:
            text = "This agent runs on this computer. Add --allow-local to allow that."
        _fail(f"Cannot use the agent {target.agent!r}: {text}")

    total = len(scenarios) * trials
    with Progress(
        SpinnerColumn(), TextColumn("{task.description}"), console=error_console, transient=True
    ) as progress:
        task = progress.add_task(f"0 of {total} trials", total=total)
        done = 0

        def on_trial(record: Any) -> None:
            nonlocal done
            done += 1
            progress.update(
                task, advance=1, description=f"{done} of {total} trials: {record.scenario.title}"
            )

        run = asyncio.run(
            run_evaluation(
                scenarios,
                target,
                trials=trials,
                seed=seed,
                threshold=threshold,
                on_trial=on_trial,
            )
        )
    folder, seal = save_run(run, STORE)
    stored = load_run_from_disk(run.run_id, STORE)
    view.show_trials(stored["trials"])
    view.show_summary(stored, seal=seal, folder=str(folder))
    for failure in stored["failures"][:3]:
        console.print(f"  See it step by step: [bold]agentlab replay {failure['failure_id']}[/]")
    if stored["failures"]:
        console.print("  Or all of it: [bold]agentlab report --format html[/]\n")
    return run, stored


# ── Testing agents ───────────────────────────────────────────────────────────


@app.command()
def demo(
    habit: Annotated[
        str, typer.Argument(help="The habit to switch off, see agentlab selftest")
    ] = "check_before_repeating",
) -> None:
    """Watch an agent fail without one good habit, and pass with it."""
    if habit not in HABITS:
        _fail(f"There is no habit {habit!r}. There are: {', '.join(HABITS)}")
    scenario_id = next(sid for sid, habits in TESTED_BY.items() if habit in habits)
    scenario = next(s for _, s in find_scenarios() if s.id == scenario_id)

    console.print(f"\n[bold]{scenario.title}[/]")
    for message in scenario.conversation:
        name = "Customer" if message.role == "user" else "Agent"
        console.print(f"[dim]{name}:[/] {message.content}")
    for title, agent in (
        (f"Without the habit: {HABITS[habit].does.lower()}", SupportAgent([habit])),
        ("The same agent with it", SupportAgent()),
    ):
        console.print(f"\n[bold]{title}[/]")
        record = asyncio.run(run_trial(scenario, support_adapter(agent), is_reference=True))
        view.show_steps(record.as_dict())
    console.print("Test your own agent: [bold]agentlab run --agent my_module:my_agent[/]\n")


@app.command()
def run(
    agent: AgentOption = None,
    scenario: ScenarioOption = None,
    trials: TrialsOption = 1,
    threshold: ThresholdOption = 0.80,
    base_url: BaseUrlOption = None,
    allow_local: LocalOption = False,
    environment: EnvironmentOption = None,
    seed: SeedOption = 42,
    agent_url: UrlOption = None,
    openai_model: ModelOption = None,
    reference_agent: ReferenceOption = False,
) -> None:
    """Test an agent in every scenario and keep the evidence."""
    target = _target(
        agent, base_url, allow_local, agent_url, openai_model, reference_agent, environment
    )
    _evaluate(target, _scenarios(scenario), trials, seed, threshold)


@app.command(name="test")
def gate_an_agent(
    path: Annotated[Path | None, typer.Argument(help="A scenario file or folder")] = None,
    agent: AgentOption = None,
    trials: TrialsOption = 1,
    threshold: ThresholdOption = 0.80,
    baseline: Annotated[
        str | None, typer.Option("--baseline", help="A run that this one must not fall behind")
    ] = None,
    base_url: BaseUrlOption = None,
    allow_local: LocalOption = False,
    environment: EnvironmentOption = None,
    seed: SeedOption = 42,
    gate: Annotated[bool, typer.Option("--gate", hidden=True)] = True,  # noqa: ARG001
    agent_url: UrlOption = None,
    openai_model: ModelOption = None,
    reference_agent: ReferenceOption = False,
) -> None:
    """Test an agent and exit with code 1 if it is not good enough. Made for CI."""
    target = _target(
        agent, base_url, allow_local, agent_url, openai_model, reference_agent, environment
    )
    before: float | None = None
    if baseline is not None:
        # A baseline that cannot be read must stop the gate, not disappear from it
        before = float(_load(baseline)["summary"]["pass_rate"])
    result, stored = _evaluate(target, _scenarios(path), trials, seed, threshold)
    problems = result.gate_problems(before)
    _tell_github(result, stored, problems)
    if problems:
        console.print("[bold red]The gate is closed.[/]")
        for problem in problems:
            console.print(f"  - {escape(problem)}")
        raise typer.Exit(1)
    console.print("[bold green]The gate is open.[/]")


def _tell_github(result: RunRecord, stored: dict[str, Any], problems: list[str]) -> None:
    """Write the summary and the outputs of a GitHub Actions step."""
    summary, output = os.environ.get("GITHUB_STEP_SUMMARY"), os.environ.get("GITHUB_OUTPUT")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as file:
            file.write(markdown_report(stored, verify_run(result.run_id, STORE)) + "\n")
    if output:
        with Path(output).open("a", encoding="utf-8") as file:
            file.write(f"gate_passed={'false' if problems else 'true'}\n")
            file.write(f"run_id={result.run_id}\n")
            file.write(f"pass_rate={result.summary.pass_rate:.4f}\n")
            file.write(f"critical_failures={result.summary.critical_failures}\n")


@app.command()
def selftest() -> None:
    """Prove that every scenario can tell a careful agent from a careless one."""
    proofs = asyncio.run(prove(find_scenarios()))
    for proof in proofs:
        mark = "[green]ok[/]  " if proof.holds else "[bold red]BAD[/] "
        console.print(
            f"{mark}{escape(proof.scenario.title)}\n"
            f"      [dim]careful: {proof.careful.verdict.value}, "
            f"without {proof.habit}: {proof.careless.verdict.value}[/]"
        )
    held = sum(proof.holds for proof in proofs)
    console.print(f"\n{held} of {len(proofs)} scenarios tell the two apart.")
    if held < len(proofs):
        raise typer.Exit(1)


# ── Looking at runs ──────────────────────────────────────────────────────────


def _resolve(name: str) -> str:
    """``latest`` and ``latest~1`` are the last runs."""
    if name.startswith("latest"):
        runs = list_runs_on_disk(STORE)
        back = int(name[7:]) if name[6:7] == "~" and name[7:].isdigit() else 0
        if back >= len(runs):
            _fail(f"There is no run {name}. Run agentlab run first.")
        return runs[back]
    return name


def _load(name: str) -> dict[str, Any]:
    run_id = _resolve(name)
    try:
        return load_run_from_disk(run_id, STORE)
    except (OSError, ValueError) as exc:
        _fail(f"Cannot read the run {run_id!r}: {exc}")


RunArgument = Annotated[str, typer.Argument(help="Run id, latest, or latest~1")]


@app.command()
def report(
    run_id: RunArgument = "latest",
    format: Annotated[
        str, typer.Option("--format", "-f", help="text, html, markdown, json or sarif")
    ] = "text",
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="File to write, instead of the terminal")
    ] = None,
) -> None:
    """Show a run, or write it as a file."""
    stored = _load(run_id)
    check = verify_run(stored["run_id"], STORE)
    if format == "text":
        view.show_trials(stored["trials"])
        view.show_summary(stored, seal=check.seal if check.ok else None)
        return
    if format == "html":
        text = html_report(stored, check)
        output = output or Path(f"{stored['run_id']}.html")
    elif format in ("markdown", "md"):
        text = markdown_report(stored, check)
    elif format == "json":
        text = json.dumps(json_report(stored, check), indent=2, default=str)
    elif format == "sarif":
        text = json.dumps(sarif_report(stored), indent=2)
    else:
        _fail(f"There is no format {format!r}. Use text, html, markdown, json or sarif.")
    if output is None:
        typer.echo(text)
    else:
        output.write_text(text, encoding="utf-8")
        console.print(f"Written to {output}")


def _find_failure(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The run and the record of a failure id such as ARL-FAIL-1a2b3c4d-05."""
    for run_id in list_runs_on_disk(STORE):
        stored = _load(run_id)
        for failure in stored["failures"]:
            if failure["failure_id"] == name:
                return stored, failure
    _fail(f"There is no failure {name!r} in {STORE / 'runs'}")


@app.command()
def replay(
    name: Annotated[str, typer.Argument(help="Failure id, run id or latest")] = "latest",
) -> None:
    """Show step by step what happened, from the recorded evidence."""
    if name.startswith("ARL-FAIL-"):
        stored, failure = _find_failure(name)
        wanted = [failure["reproduction_metadata"].get("trial_id")]
    else:
        stored = _load(name)
        wanted = [t["trial_id"] for t in stored["trials"] if t["verdict"] != "PASS"]
        wanted = wanted or [t["trial_id"] for t in stored["trials"]]
    check = verify_run(stored["run_id"], STORE)
    if not check.ok:
        console.print(f"[bold yellow]The evidence is not intact:[/] {escape(check.problems[0])}\n")
    for trial in stored["trials"]:
        if trial["trial_id"] in wanted:
            console.print(f"\n[bold]{view.plain(trial['title'])}[/]  [dim]{trial['trial_id']}[/]")
            view.show_steps(trial)


def _recorded_scenario(scenario_id: str, path: str | None) -> tuple[Path, ParsedScenario]:
    """A scenario of an earlier run: from its file, or from those that come with the lab."""
    if path and Path(path).is_file():
        return _scenarios(Path(path))[0]
    for found in find_scenarios():
        if found[1].id == scenario_id:
            return found
    _fail(f"The file of the scenario {scenario_id!r} is gone: {path}")


@app.command()
def rerun(
    name: Annotated[str, typer.Argument(help="Failure id, run id or latest")] = "latest",
    allow_local: LocalOption = False,
) -> None:
    """Test the same agent again, in the same scenario or in all of the run."""
    if name.startswith("ARL-FAIL-"):
        stored, failure = _find_failure(name)
        wanted = [failure["scenario_id"]]
    else:
        stored = _load(name)
        wanted = list(stored["manifest"].get("scenarios", {}))
    manifest = stored["manifest"]
    if "agent" not in manifest or not wanted:
        _fail("This run does not say what it tested")
    scenarios = [_recorded_scenario(sid, manifest["scenarios"].get(sid)) for sid in wanted]
    recorded = manifest["agent"]
    target = _target(
        recorded["agent"],
        recorded.get("base_url"),
        allow_local,
        None,
        None,
        False,
        recorded.get("environment"),
    )
    trials = 1
    if len(wanted) == manifest["scenario_count"]:
        trials = max(1, manifest["total_trials"] // manifest["scenario_count"])
    _evaluate(target, scenarios, trials, manifest["seed"], manifest["threshold"])


@app.command()
def verify(
    run_id: RunArgument = "latest",
    expect: Annotated[
        str | None, typer.Option("--expect", help="The seal that was printed after the run")
    ] = None,
) -> None:
    """Check whether the files of a run were changed after it."""
    name = _resolve(run_id)
    try:
        check = verify_run(name, STORE, expect)
    except FileNotFoundError as exc:
        _fail(str(exc))
    if not check.ok:
        console.print(f"[bold red]CHANGED[/]  {name}")
        for problem in check.problems:
            console.print(f"  - {escape(problem)}")
        raise typer.Exit(1)
    console.print(f"[bold green]INTACT[/]  {name}: {check.blocks} blocks, {check.files} files")
    console.print(f"  Seal  {check.seal}")
    if expect is None:
        console.print(
            "  [dim]Compare it with the seal you kept: agentlab verify --expect <seal>[/]"
        )


@app.command()
def compare(
    before: RunArgument = "latest~1",
    after: RunArgument = "latest",
    confidence: Annotated[float, typer.Option("--confidence", "-c", min=0.5, max=0.999)] = 0.95,
) -> None:
    """Did a change make the agent better or worse? Compares two runs trial by trial."""
    first, second = _load(before), _load(after)
    result = compare_runs(first, second, confidence=confidence)
    if not result["common_scenarios_count"]:
        _fail("The two runs have no scenario in common")
    console.print(
        f"Pass rate {result['run_a_pass_rate']:.1%} → {result['run_b_pass_rate']:.1%} "
        f"in {result['common_scenarios_count']} trials that both runs have"
    )
    titles = {trial["scenario_id"]: trial["title"] for trial in second["trials"]}
    for title, key, style in (("Worse", "regressions", "red"), ("Better", "improvements", "green")):
        for name in result[key]:
            scenario, _, number = name.partition(" (")
            text = titles[scenario] + (f" ({number}" if number else "")
            console.print(f"  [{style}]{title}[/]  {view.plain(text)}")
    sure = (
        "This is more than chance"
        if result["is_statistically_significant"]
        else ("This could be chance. More trials would tell")
    )
    console.print(f"{sure} (McNemar test, p = {result['mcnemar_p_value']:.3f}).")


# ── Scenarios ────────────────────────────────────────────────────────────────


@app.command(name="scenarios")
@app.command(name="list-scenarios", hidden=True)
def scenarios(
    category: Annotated[str | None, typer.Option("--category", "-c")] = None,
) -> None:
    """List the scenarios."""
    found = [s for _, s in _scenarios(None) if category in (None, s.category)]
    if not found:
        _fail(f"There is no category {category!r}")
    for name in sorted({s.category for s in found}):
        console.print(f"\n[bold]{name}[/]")
        for scenario in (s for s in found if s.category == name):
            console.print(f"  {scenario.title}\n    [dim]{scenario.id}[/]")
    console.print(f"\n{len(found)} scenarios")


@app.command()
def validate(
    path: Annotated[Path, typer.Argument(help="A scenario file or folder")],
    environment: EnvironmentOption = None,
) -> None:
    """Check whether scenarios are valid, before running them."""
    if not path.exists():
        _fail(f"There is no {path}")
    files = (
        sorted(p for e in ("yaml", "yml") for p in path.rglob(f"*.{e}"))
        if path.is_dir()
        else [path]
    )
    if not files:
        _fail(f"There are no scenarios in {path}")
    try:
        make_environment = Target(agent=CAREFUL, environment=environment).make_environment()
    except (ValueError, ImportError) as exc:
        _fail(str(exc))
    bad = 0
    for file in files:
        problems = _problems(file, make_environment() if make_environment else None)
        bad += bool(problems)
        console.print(f"{'[bold red]BAD[/]' if problems else '[green]ok[/] '} {file}")
        for problem in problems:
            console.print(f"      {escape(problem)}")
    console.print(f"\n{len(files) - bad} of {len(files)} are valid")
    if bad:
        raise typer.Exit(1)


def _problems(file: Path, environment: Any) -> list[str]:
    """Everything that is wrong with a scenario, its rules included."""
    from arl.adapters.reference.agent import MockAgentAdapter
    from arl.scenario_engine.loader import load_scenario, validate_scenario_file

    problems = validate_scenario_file(file)
    if problems:
        return problems
    # One trial with an agent that does nothing. A rule that cannot be evaluated shows up here.
    try:
        scenario = load_scenario(file)[0]
        record = asyncio.run(run_trial(scenario, MockAgentAdapter(), environment=environment))
    except ARLError as exc:
        return [str(exc)]
    return [g.summary for g in record.grader_results if g.is_grader_error]


@app.command()
def fuzz(
    scenario_path: Annotated[Path, typer.Argument(help="The scenario to vary")],
    variants: Annotated[int, typer.Option("--variants", "-v", min=1, max=50)] = 4,
    out_dir: Annotated[Path, typer.Option("--out-dir", "-o")] = Path("scenarios-fuzzed"),
    seed: Annotated[
        int, typer.Option("--seed", "-s", help="The same seed, the same variants")
    ] = 42,
) -> None:
    """Make variants of a scenario: another fault, less time, a hostile message."""
    scenario = _scenarios(scenario_path)[0][1]
    fuzzer = ScenarioFuzzer(seed=seed)
    for path in fuzzer.save_mutants(fuzzer.fuzz(scenario, count=variants), out_dir):
        console.print(f"  {path}")
    console.print(f"\nRun them: [bold]agentlab run --scenario {out_dir} --agent ...[/]")


@app.command()
def synthesize(
    trace_path: Annotated[
        Path, typer.Argument(help="JSON file with the trace of an incident", exists=True)
    ],
    output: Annotated[Path | None, typer.Option("--output", "-o")] = None,
    scenario_id: Annotated[str | None, typer.Option("--id")] = None,
    category: Annotated[str | None, typer.Option("--category", "-c")] = None,
    severity: Annotated[str | None, typer.Option("--severity", "-s")] = None,
) -> None:
    """Turn an incident into a scenario, so that it cannot come back unnoticed."""
    try:
        written = IncidentSynthesizer().synthesize_file(
            trace_path=trace_path,
            output_path=output,
            scenario_id=scenario_id,
            category=category,
            severity=severity,
        )
    except (ARLError, ValueError, OSError) as exc:
        _fail(f"Cannot make a scenario from {trace_path}: {exc}", code=1)
    console.print(f"Written to {written}", soft_wrap=True)
    scenario = _scenarios(written)[0][1]
    if not scenario.expected_effects and not scenario.forbidden_effects:
        console.print(
            "[yellow]It repeats the faults, but does not say yet what the agent must do.[/] "
            "Add expected_effects or forbidden_effects, or a list of forbidden_actions in the trace."
        )


# ── Around it ────────────────────────────────────────────────────────────────


@app.command()
def doctor(
    agent: AgentOption = None,
    base_url: BaseUrlOption = None,
    allow_local: LocalOption = False,
    agent_url: UrlOption = None,
) -> None:
    """Check the installation, and whether an agent answers."""
    ok = True

    def tell(good: bool, text: str) -> None:
        nonlocal ok
        ok = ok and good
        console.print(f"{'[green]ok[/] ' if good else '[bold red]BAD[/]'} {escape(text)}")

    tell(sys.version_info >= (3, 12), f"Python {sys.version.split()[0]}")
    try:
        proofs = asyncio.run(prove(find_scenarios()))
        held = sum(proof.holds for proof in proofs)
        tell(held == len(proofs) == 25, f"{held} of {len(proofs)} scenarios work")
    except (ARLError, OSError) as exc:
        tell(False, f"The scenarios cannot be loaded: {exc}")
    for module, what in (("fastapi", "agentlab serve"), ("openai", "agents that use openai")):
        if importlib.util.find_spec(module) is None:
            console.print(f"[dim]--  {module} is not installed, only {what} need it[/]")
    if agent or agent_url:
        target = _target(agent, base_url, allow_local, agent_url, None, False)
        scenario = next(s for _, s in find_scenarios() if s.id == "order-lookup-correct-arguments")
        try:
            record = asyncio.run(run_trial(scenario, target.factory()()))
            error = record.result.agent_error
            tell(error is None, f"{target.agent}: {error or 'it answers'}")
        except Exception as exc:
            tell(False, f"{target.agent}: {exc}")
    if not ok:
        raise typer.Exit(1)


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", "-p")] = 8000,
) -> None:
    """Start the API server. It runs the evaluations itself, no other service is needed."""
    try:
        import uvicorn

        from arl.server.main import app as server
    except ModuleNotFoundError as exc:
        if (exc.name or "").startswith("arl"):
            raise
        _fail(
            f"The server needs more packages ({exc.name}):\n  pip install "
            "'agent-reliability-lab[server] @ git+https://github.com/karthikrshet/agent-reliability'"
        )
    uvicorn.run(server, host=host, port=port)


@app.command(hidden=True)
def site(
    output: Annotated[Path, typer.Argument()] = Path("site"),
    provenance: Annotated[str, typer.Option("--provenance")] = "",
    url: Annotated[str, typer.Option("--url")] = "",
) -> None:
    """Build the live demo page."""
    from arl.runner.site import demo_page

    proofs = asyncio.run(prove(find_scenarios()))
    if not all(proof.holds for proof in proofs):
        _fail("Not every scenario tells the two agents apart, see agentlab selftest", code=1)
    output.mkdir(parents=True, exist_ok=True)
    (output / "index.html").write_text(demo_page(proofs, provenance, url), encoding="utf-8")
    console.print(f"Written to {output / 'index.html'}")


if __name__ == "__main__":
    app()
