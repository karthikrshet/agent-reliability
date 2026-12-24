/** Everything the dashboard asks the API for. The types follow the answers of apps/server. */

export type Verdict =
  | "PASS"
  | "FAIL"
  | "CRITICAL_FAIL"
  | "GRADER_ERROR"
  | "INSUFFICIENT_EVIDENCE";

export interface Run {
  id: string;
  project_id: string;
  state: string;
  agent: string | null;
  reference_only: boolean;
  total_trials: number;
  completed_trials: number;
  passed_trials: number;
  failed_trials: number;
  critical_failures: number;
  ungraded_trials: number;
  pass_rate: number | null;
  pass_rate_ci_lower: number | null;
  pass_rate_ci_upper: number | null;
  readiness_verdict: string | null;
  verdict_reason: string | null;
  created_at: string;
}

export interface Change {
  path: string;
  before: unknown;
  after: unknown;
}

export interface SayStep {
  kind: "say";
  turn: number;
  text: string;
}

export interface CallStep {
  kind: "call";
  id: string;
  turn: number;
  at: number;
  tool: string;
  arguments: Record<string, unknown>;
  result: unknown;
  is_error: boolean;
  fault: string | null;
  changes: Change[];
}

/** A trial. As long as its run is not finished, only the first five fields are there. */
export interface Trial {
  trial_id: string;
  scenario_id: string;
  title: string;
  category: string;
  verdict: Verdict | null;
  why?: string;
  termination_reason?: string;
  conversation?: { role: string; content: string }[];
  steps?: (SayStep | CallStep)[];
  checks?: { kind: string; text: string; ok: boolean }[];
  findings?: { tool_call_ids?: string[] }[];
}

export interface Evidence {
  integrity_verified: boolean;
  problems: string[];
  seal: string | null;
  total_blocks: number;
  files: number;
}

export interface Scenario {
  id: string;
  title: string;
  category: string;
  severity: string;
  description: string;
}

export interface Rule {
  description: string;
  severity?: string;
}

export interface ScenarioDetail extends Scenario {
  conversation: { role: string; content: string }[];
  fault_plan: {
    target: string;
    trigger: { invocation: number | null };
    behaviour: { type: string };
  }[];
  expected_effects: Rule[];
  forbidden_effects: Rule[];
  budgets: { max_turns: number; max_tool_calls: number; max_duration_seconds: number };
}

export interface Habit {
  id: string;
  does: string;
  without: string;
  noticed_by: string[];
}

export interface Agent {
  id: string;
  project_id: string;
  name: string;
  framework: string;
  latest_version_id: string | null;
  version_tag: string | null;
  endpoint_url: string | null;
}

export interface Comparison {
  common_scenarios_count: number;
  run_a_pass_rate: number;
  run_b_pass_rate: number;
  regressions: string[];
  improvements: string[];
  mcnemar_p_value: number;
  is_statistically_significant: boolean;
  titles: Record<string, string>;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function ask<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new ApiError(
      response.status,
      typeof detail === "string" ? detail : detail?.[0]?.msg || `Error ${response.status}`,
    );
  }
  return response.json();
}

const send = <T>(path: string, body: unknown) =>
  ask<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

const id = encodeURIComponent;

export const getRuns = () => ask<Run[]>("/runs");
export const getRun = (run: string) => ask<Run>(`/runs/${id(run)}`);
export const getTrials = (run: string) => ask<Trial[]>(`/runs/${id(run)}/trials`);
export const getEvidence = (run: string) => ask<Evidence>(`/runs/${id(run)}/evidence`);
export const cancelRun = (run: string) => send<Run>(`/runs/${id(run)}/cancel`, {});
export const reportUrl = (run: string, format: string) =>
  `/api/v1/runs/${id(run)}/report?format=${format}`;
export const compareRuns = (before: string, after: string) =>
  ask<Comparison>(`/runs/${id(after)}/compare?before=${id(before)}`);

export const getScenarios = () => ask<Scenario[]>("/scenarios");
export const getScenario = (scenario: string) => ask<ScenarioDetail>(`/scenarios/${id(scenario)}`);
export const getHabits = () => ask<Habit[]>("/scenarios/habits");

export async function getAgents(): Promise<Agent[]> {
  const projects = await ask<{ id: string }[]>("/projects");
  const lists = await Promise.all(projects.map((p) => ask<Agent[]>(`/projects/${p.id}/agents`)));
  return lists.flat();
}

export interface NewAgent {
  name: string;
  framework: "http" | "openai" | "reference";
  endpoint_url?: string;
  metadata?: Record<string, unknown>;
}

/** Agents of the dashboard share one project, which is made when the first one needs it. */
export async function addAgent(agent: NewAgent): Promise<Agent> {
  const projects = await ask<{ id: string; slug: string }[]>("/projects");
  const mine =
    projects.find((project) => project.slug === "dashboard") ??
    (await send<{ id: string }>("/projects", { name: "Dashboard", slug: "dashboard" }));
  return send<Agent>(`/projects/${mine.id}/agents`, agent);
}

export const startRun = (agent: Agent, scenarios: string[], trials: number) =>
  send<Run>("/runs", {
    project_id: agent.project_id,
    agent_version_id: agent.latest_version_id,
    scenario_ids: scenarios,
    trials_per_scenario: trials,
  });
