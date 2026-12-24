# Contributing

Bug reports, scenarios and fixes are welcome. For something bigger, please open an issue first, so that nobody works in vain.

## Setup

You need [uv](https://docs.astral.sh/uv/), and Node.js 22 for the dashboard.

```sh
git clone https://github.com/karthikrshet/agent-reliability && cd agent-reliability
make install
make check
```

`make check` runs what CI runs: style, types, all tests with at least 85% coverage, and the proof of all scenarios. `make help` lists the rest.

## Where things are

| Folder | What is in it |
| --- | --- |
| `scenarios` | The 25 scenarios |
| `packages/scenario-engine` | The format of a scenario, the fuzzer and the synthesizer |
| `packages/fault-engine` | When which fault happens |
| `packages/execution-engine` | One trial: turns, tools, faults, time and budgets |
| `packages/grading-engine` | Rules, verdicts and statistics |
| `packages/evidence` | The hash chain, the reports and the page that shows trials |
| `packages/runner` | A whole run, and the proof of the scenarios. The command line, the server and the MCP server all use it |
| `packages/protocol`, `adapters` | The connection to agents. `adapters/reference` has the built-in agent |
| `environments/customer-support` | The simulated shop |
| `apps` | `cli`, `server`, `worker`, `mcp` and `dashboard` |

## Three rules

1. **No number without a run behind it.** Not in the dashboard, not in the docs, not as an example.
2. **An error is never a pass.** If a rule, a file or an agent cannot be evaluated, say so and stop the gate.
3. **A test must be able to fail.** For a scenario, `agentlab selftest` checks that. For your own test, break the code once and see whether the test notices.

## A new scenario

[Writing a scenario](docs/scenario-authoring.md#is-it-a-good-scenario) says what makes a good one, and which two places in the code belong to it.

## Commits

Short and in the imperative: `Refuse a path that starts at an unknown field`. Say why in the text below, if it is not obvious.

## Questions

Feel free to open an Issue or start a Discussion on GitHub, or reach out to the project maintainer:
**Karthik Rajesh Shet** — [kartikrshet@gmail.com](mailto:kartikrshet@gmail.com).
