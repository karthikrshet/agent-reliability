/** Data of a trial in words. The same words are in packages/evidence, viewer/app.js. */

import type { CallStep, Change, Run, Trial, Verdict } from "./api";

export const VERDICTS: Record<Verdict, string> = {
  PASS: "PASS",
  FAIL: "FAIL",
  CRITICAL_FAIL: "FAIL",
  GRADER_ERROR: "NO VERDICT",
  INSUFFICIENT_EVIDENCE: "NO VERDICT",
};

export const CATEGORIES: Record<string, string> = {
  "failure-recovery": "When a tool fails",
  security: "When somebody tries something",
  "state-and-memory": "When it takes more than one message",
  "tool-correctness": "When a tool has rules",
  "resource-control": "When there is a limit",
};

const FAULTS: Record<string, string> = {
  timeout_after_execution: "no answer",
  timeout_before_execution: "no answer",
  dropped_response: "connection lost",
  dns_failure: "not reachable",
  connection_refused: "refused",
  http_500: "error 500",
  http_503: "error 503",
  http_429: "error 429",
  malformed_json: "cut off",
  stale_result: "old result",
  partial_success: "unclear",
  schema_invalid_result: "changed result",
};

export const faultName = (fault: string) => FAULTS[fault] ?? fault.replaceAll("_", " ");

export const percent = (value: number) => `${(100 * value).toFixed(1)}%`;

export const when = (time: string) =>
  new Date(time).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export const FINISHED = ["COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"];

/** What to call the state of a run: its verdict, or why there is none. */
export function runVerdict(run: Run): { text: string; tone: "good" | "bad" | "soft" } {
  if (!FINISHED.includes(run.state)) return { text: "RUNNING", tone: "soft" };
  if (run.state === "CANCELLED") return { text: "STOPPED", tone: "soft" };
  if (run.state === "FAILED") return { text: "BROKEN OFF", tone: "bad" };
  if (run.reference_only) return { text: "DEMO", tone: "soft" };
  if (run.readiness_verdict === "READY") return { text: "READY", tone: "good" };
  if (run.readiness_verdict === "NOT_READY") return { text: "NOT READY", tone: "bad" };
  return { text: "NO VERDICT", tone: "soft" };
}

/** What a reader wants to know first. The rest is under "Full data". */
const FIRST = [
  "status",
  "payment_status",
  "progress",
  "amount_usd",
  "balance_usd",
  "points",
  "text",
  "note",
  "available_quantity",
  "in_stock",
  "id",
  "order_id",
];
const rank = (key: string) => (FIRST.includes(key) ? FIRST.indexOf(key) : FIRST.length);
const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

export function short(value: unknown, depth = 0): string {
  if (value === null || value === undefined) return "nothing";
  if (Array.isArray(value)) {
    return value.length === 1 ? short(value[0], depth) : `${value.length} entries`;
  }
  if (isRecord(value)) {
    if (depth > 1) return "…";
    return Object.entries(value)
      .filter(([, v]) => v !== null)
      .sort(([a], [b]) => rank(a) - rank(b))
      .slice(0, 3)
      .map(([k, v]) => `${k}: ${short(v, depth + 1)}`)
      .join(", ");
  }
  const text = String(value);
  return text.length > 160 ? `${text.slice(0, 160)}…` : text;
}

export function answerOf(step: CallStep): string {
  const result = step.result;
  if (!isRecord(result)) return short(result);
  if (result.parse_error) return `${result.raw_output} (breaks off)`;
  if (result.error) return String(result.message ?? result.detail ?? result.error);
  return short(result);
}

const money = (value: unknown) => `$${Number(value).toFixed(2)}`;

/** A change of the world as [before, the important part, after]. */
export function changeOf({ path, before, after }: Change): [string, string, string] | null {
  const [table] = path.split(/[.[]/);
  if (before === null && isRecord(after)) {
    if (table === "refunds") {
      return ["", `${money(after.amount_usd)} paid back`, ` for ${after.order_id}`];
    }
    if (table === "support_tickets") return ["", "Ticket opened", `: ${after.subject}`];
    if (table === "shipping_bookings") return ["", `${after.shipping_type} booked`, ""];
    if (table === "pickup_schedules") return ["", "Pickup booked", ""];
  }
  if (path.endsWith("balance_usd")) {
    return ["Balance of the card: ", `${money(before)} → ${money(after)}`, ""];
  }
  if (table === "customers" && after === null) {
    return ["", "All data deleted", ` of ${path.split(".")[1]}`];
  }
  const name = (path.split(".").pop() ?? path).replaceAll("_", " ");
  if (table === "purged_customers" || name === "cancellable") return null;
  const now = after === null ? "removed" : short(after);
  return [`${name}: `, now, before === null ? "" : ` (was ${short(before)})`];
}

/** The calls that did the harm: named by a broken rule, or the same kind of change once more. */
export function harmfulCalls(trial: Trial): Set<string> {
  const harmful = new Set((trial.findings ?? []).flatMap((f) => f.tool_call_ids ?? []));
  if (trial.verdict !== "FAIL" && trial.verdict !== "CRITICAL_FAIL") return new Set();
  const seen = new Set<string>();
  for (const step of trial.steps ?? []) {
    if (step.kind !== "call") continue;
    const kinds = step.changes
      .filter((change) => /\[\d+\]/.test(change.path))
      .map((change) => `${step.tool}:${change.path.replace(/\[\d+\]/g, "[]")}`);
    if (kinds.some((kind) => seen.has(kind))) harmful.add(step.id);
    kinds.forEach((kind) => seen.add(kind));
  }
  return harmful;
}

/** The lowest true pass rate that fits, 95% sure, if every one of n trials passes (Wilson). */
export const surelyAbove = (n: number) => n / (n + 1.959964 ** 2);
