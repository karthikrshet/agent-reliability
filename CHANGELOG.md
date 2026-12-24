# Changelog

This project uses [semantic versioning](https://semver.org).

## [1.0.0] - 2026-12-24

**Results of earlier versions do not mean much. Please run your tests again.** While preparing this release, we ran every scenario with an agent that does the right thing, and with one that makes exactly the mistake that the scenario is about. Only 5 of 25 scenarios told the two apart. In 14, the right behaviour failed, and in 6, the mistake passed.

### What was wrong, and is fixed

- **Models never saw a tool result.** The adapters for OpenAI, LangGraph, CrewAI and HTTP read it from a field that did not exist, so the agent got `{}` whatever happened, and no fault reached it.
- **The CI gate let everything through** that had no critical failure, for example a pass rate of 32%.
- **`agentlab verify` always said "verified".** It checked an empty chain.
- **`agentlab demo` was not a demo.** Its results were written in the code.
- **Reports claimed compliance** with ISO 42001 and SOC 2, which no test run can show. They are gone.
- **The server let anybody in.** Any key was accepted, and a header could claim the role of an administrator. Runs that were started over the API never ran. The address of an agent was never stored.
- **Documented commands did not exist or failed**, `agentlab serve` and `agentlab validate scenarios/` among them, and three of four HTTP examples used other addresses than the lab.
- **The README showed pictures of screens that do not exist,** a table of scenarios that do not exist, and badges that were only pictures.

### New

- **The test of the tests.** `agentlab selftest` proves for all 25 scenarios that a careful agent passes and that the same agent without one habit fails. CI runs it on every change.
- **What the agent saw, next to what really happened.** Every step of a trial records the changes of the world. `agentlab replay`, the HTML report, the dashboard and the [live demo](https://karthikrshet.github.io/agent-reliability/) show both.
- **Any Python function is an agent:** `--agent my_module:my_agent`. With a parameter `call`, frameworks that run their tools themselves work, too, for example LangGraph.
- **Your own tools:** `--environment my_module:MyEnvironment`.
- **A real chain of evidence** over all files of a run, with a seal that you can keep and compare.
- **One package.** `pip install git+https://github.com/karthikrshet/agent-reliability` is enough.
- **A GitHub Action** at the root of this repository.
- **Commands:** `selftest`, `replay`, `rerun`, `serve`, HTML and SARIF reports, `--baseline` for the gate.
- **A new dashboard** in which you can start tests, follow them and compare runs. It has no numbers of its own.
- **An MCP server** that tests agents with the same engine as everything else.

### Changed

- All 25 scenarios have new rules, and the version 2.0.0. Their ids are the same.
- Delays are counted and not waited for, so a run takes seconds.
- A trial that could not be graded counts as neither passed nor failed, and closes the gate.
- Rules that need a model as judge are an error. The judge that came with the lab was a list of words.
- Agents see tool names without dots, such as `order_lookup`, because the APIs of OpenAI and Anthropic refuse others.
- The server needs `ARL_API_KEYS` before it answers other computers. The headers `X-User-Role` and `X-Tenant-ID` have no effect any more.
- `agentlab report --format compliance`, `soc2` and `iso42001` are gone.
- `scipy`, `numpy` and Redis are not needed any more.

## [0.3.0] - 2026-09-14

### Added
- **Native CrewAI Framework Adapter** (`adapters/crewai`): Full conformance to ARL `AgentAdapter` protocol, multi-agent session lifecycle management, tool call capture, resume/cancellation handling, and comprehensive conformance test suite.
- **Continuous CI Agent Reliability Gate** (`.github/actions/agent-reliability-gate/action.yml`): Pre-built composite GitHub Action and CLI `--gate` flag with automatic GitHub Step Summary markdown reporting and PR gating outputs.
- **Enterprise Governance Reports**: Native OASIS SARIF v2.1.0 output for GitHub Advanced Security code scanning ingestion and formal ISO/IEC 42001:2023 & SOC 2 Type II AI trustworthiness compliance attestation.
- **Production Incident-to-Scenario Synthesizer** (`packages/scenario-engine/src/arl/scenario_engine/synthesizer.py`): Ingests production crash traces (HTTP 429/500/503, connection refused, timeouts, deadlocks) and outputs validated ARL regression test scenario YAML via `agentlab synthesize`.
- **Multi-Tenant RBAC Permissions Middleware** (`apps/server/src/arl/server/auth.py`): Fine-grained role-based access control (`admin`, `operator`, `viewer`, `system`), structured API key parsing, tenant isolation headers, and route enforcement on destructive server operations.

---

## [0.2.1-beta.1] - 2026-09-02

### Fixed & Hardened (Integrity Release)
- **Eliminated Fabricated Dashboard Data**: Removed all hardcoded scores (`92.0%`), synthetic trajectories (`SAMPLE_TRAJECTORY`), and sample markdown reports from `apps/dashboard`. Added typed API client connected to real FastAPI endpoints with honest empty/loading states. Added `tests/test_no_fabricated_data.py` regression suite.
- **Eliminated Silent Mock Fallback**: Required explicit target (`--agent-url`, `--openai-model`, or `--reference-agent`) in CLI `agentlab run`, worker, and MCP server. Local reference executions are explicitly marked `reference_only=true` and tagged `NON_PRODUCTION_REFERENCE`.
- **SSRF Defense Invariants**: Added strict validation against URL embedded credentials (`user:pass@host`), link-local metadata IPs, and private subnets. Required dual development flags (`ARL_ENVIRONMENT=development` and `ARL_ALLOW_LOCALHOST_TARGETS=true`) for localhost evaluation.
- **Distributed Worker Leases**: Added multi-worker lease acquisition, expired lease fencing, and crash reclamation tests (`tests/test_leases_concurrency.py`).
- **OpenAI-Compatible Real Agent Integration**: Added `examples/openai-compatible-agent/` with standalone test server, contract tests, and opt-in live API evaluation suite (`tests/live/test_openai_compatible_e2e.py`).
- **Neutral Product Positioning**: Replaced all external product comparisons and marketing superlatives with neutral positioning across all documentation.

---

## [0.2.0-beta] - 2026-09-02

### Added
- **`agentlab doctor` command**: Automated diagnostic preflight check verifying Python environment, database connectivity, worker leases, agent endpoint reachability, scenario schemas, and secret redaction.
- **OpenAI-Compatible Agent Adapter** (`arl-adapter-openai`): Native support for testing remote agents implementing the OpenAI ChatCompletions & Tool Call contract.
- **10-Minute Real Agent Quickstart** (`examples/real-http-agent/`): Standalone runnable reference agent server demonstrating multi-turn tool calling and error recovery.
- **Comprehensive Threat Model** (`docs/security/threat-model.md`): Full asset mapping, trust boundaries, SSRF mitigations, DNS rebinding defenses, and prompt injection threat vectors.
- **Evaluation Metrics Guide** (`docs/evaluation-metrics.md`): Detailed statistical derivations for 95% Wilson score confidence intervals, Pass@k, and safety veto rules.
- **Developer Documentation Suite**: `docs/quickstart.md`, `docs/troubleshooting.md`, `docs/adapters.md`, `docs/scenario-authoring.md`, and `docs/deployment.md`.
- **Negative Security Test Suite** (`tests/test_security_negative.py`): Automated verification of SSRF blocking, private IP filtering, secret redaction, and SHA-256 evidence ledger tampering detection.
- **Next.js 15 Web Dashboard State Hardening**: Dedicated empty, loading, error, and disconnected states without fallback to mock benchmark telemetry.

### Changed
- Refactored `apps/cli/pyproject.toml` dependencies to match exact workspace package names (`arl-env-customer-support`, `arl-adapter-reference`, `arl-adapter-http`).
- Renamed all dashboard and documentation references from "thought process" to "observable execution trajectory" to protect model privacy.
- Updated GitHub Actions CI workflow with full dependency installation, strict MyPy, Ruff format/lint check, and Next.js 15 production build.

### Fixed
- Fixed hatchling editable build configuration for `apps/mcp` and subpackages by adding `[tool.hatch.build.targets.wheel]` tables.
- Fixed cp1252 Windows console encoding issue in `agentlab` CLI by replacing raw Unicode emojis with cross-platform ANSI formatters.

---

## [0.1.0] - 2026-09-02

### Added
- Initial release of Agent Reliability Lab core engine.
- 25 Canonical test scenarios across 5 reliability dimensions.
- 20 Deterministic chaos fault types with seed-controlled scheduling.
- `DeterministicTrialEvaluator`, `BudgetGrader`, and `SemanticLLMJudge`.
- Cryptographic SHA-256 evidence chain collector and report generator.
- FastAPI server (`apps/server/`) with RFC 7807 problem details.
- Model Context Protocol (MCP) server (`apps/mcp/`) over JSON-RPC 2.0 stdio.
- Next.js 15 App Router web dashboard (`apps/dashboard/`).
- MIT License and Contributor Covenant Code of Conduct.
