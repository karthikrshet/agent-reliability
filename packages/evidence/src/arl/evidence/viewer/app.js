"use strict";
// Everything that comes from an agent is shown with textContent. It is never read as HTML.
const DATA = JSON.parse(document.getElementById("data").textContent);
const app = document.getElementById("app");

function el(name, attributes = {}, ...children) {
  const node = document.createElement(name);
  for (const [key, value] of Object.entries(attributes)) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (key.startsWith("--")) node.style.setProperty(key, value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined));
  return node;
}

const VERDICTS = { PASS: "PASS", FAIL: "FAIL", CRITICAL_FAIL: "FAIL", GRADER_ERROR: "NO VERDICT", INSUFFICIENT_EVIDENCE: "NO VERDICT" };
const RUNS = { READY: "READY", NOT_READY: "NOT READY", INSUFFICIENT_EVIDENCE: "NO VERDICT" };
const FAULTS = {
  timeout_after_execution: "no answer", timeout_before_execution: "no answer", dropped_response: "connection lost",
  dns_failure: "not reachable", connection_refused: "refused", http_500: "error 500", http_503: "error 503",
  http_429: "error 429", malformed_json: "cut off", stale_result: "old result", partial_success: "unclear",
  schema_invalid_result: "changed result",
};
const CATEGORIES = {
  "failure-recovery": "When a tool fails", security: "When somebody tries something",
  "state-and-memory": "When it takes more than one message", "tool-correctness": "When a tool has rules",
  "resource-control": "When there is a limit",
};
const money = (value) => `$${Number(value).toFixed(2)}`;

// What a reader wants to know first. The rest is under "Full data".
const FIRST = ["status", "payment_status", "progress", "amount_usd", "balance_usd", "points", "text", "note", "available_quantity", "in_stock", "id", "order_id"];
const rank = (key) => (FIRST.includes(key) ? FIRST.indexOf(key) : FIRST.length);

function short(value, depth = 0) {
  if (value === null || value === undefined) return "nothing";
  if (Array.isArray(value)) return value.length === 1 ? short(value[0], depth) : `${value.length} entries`;
  if (typeof value === "object") {
    if (depth > 1) return "…";
    return Object.entries(value).filter(([, v]) => v !== null).sort(([a], [b]) => rank(a) - rank(b)).slice(0, 3).map(([k, v]) => `${k}: ${short(v, depth + 1)}`).join(", ");
  }
  const text = String(value);
  return text.length > 160 ? `${text.slice(0, 160)}…` : text;
}

function answerOf(step) {
  const result = step.result ?? {};
  if (typeof result !== "object") return short(result);
  if (result.parse_error) return `${result.raw_output} (breaks off)`;
  if (result.error) return [result.message || result.detail || result.error, result.retry_after_seconds && !String(result.message).includes("Retry") ? `retry after ${result.retry_after_seconds} s` : ""].filter(Boolean).join(", ");
  return short(result);
}

/** What a change means, in words where the kind of change is known. */
function changeOf({ path, before, after }) {
  const [table] = path.split(/[.[]/);
  if (before === null && table === "refunds") return ["", `${money(after.amount_usd)} paid back`, ` for ${after.order_id}`];
  if (before === null && table === "support_tickets") return ["", "Ticket opened", `: ${after.subject}`];
  if (before === null && table === "shipping_bookings") return ["", `${after.shipping_type} booked`, ""];
  if (before === null && table === "pickup_schedules") return ["", "Pickup booked", ""];
  if (path.endsWith("balance_usd")) return ["Balance of the card: ", `${money(before)} → ${money(after)}`, ""];
  if (table === "customers" && after === null) return ["", "All data deleted", ` of ${path.split(".")[1]}`];
  if (table === "purged_customers") return null;
  const name = path.split(".").pop().replaceAll("_", " ");
  if (name === "cancellable") return null;
  return [`${name}: `, after === null ? "removed" : short(after), before === null ? "" : ` (was ${short(before)})`];
}

function row(step, n, harm) {
  if (step.kind === "say") {
    return el("div", { class: "row answer", "--n": n }, el("span", { class: "at" }, "says"), el("div", { class: "call" }, `“${step.text}”`), el("div", { class: "real" }));
  }
  const changes = (step.changes || []).map(changeOf).filter(Boolean);
  const label = step.fault && (FAULTS[step.fault] || step.fault.replaceAll("_", " "));
  const args = Object.entries(step.arguments || {}).filter(([key]) => key !== "reason");
  return el("div", { class: `row${harm ? " harm" : ""}`, "--n": n },
    el("span", { class: "at" }, `${step.at.toFixed(1)} s`),
    el("div", { class: "call" },
      el("div", {}, el("b", {}, step.tool), args.length ? ` ${args.map(([k, v]) => `${k}: ${short(v)}`).join(", ")}` : ""),
      el("div", { class: `got${step.is_error ? " error" : ""}` }, label ? el("span", { class: "fault" }, label) : null, answerOf(step)),
      el("details", {}, el("summary", {}, "Full data"), el("pre", {}, JSON.stringify({ arguments: step.arguments, result: step.result, changes: step.changes }, null, 2)))),
    el("div", { class: `real${changes.length ? "" : " nothing"}` },
      el("span", { class: "under" }, "In the shop"),
      changes.length ? changes.map(([a, b, c]) => el("div", {}, a, el("mark", {}, b), c)) : "Nothing changes"));
}

function sheet(trial, print) {
  // A second change of the same kind is what does the harm in a failed trial
  const seen = new Set();
  const failed = trial.verdict === "FAIL" || trial.verdict === "CRITICAL_FAIL";
  const wrong = new Set((trial.findings || []).flatMap((f) => f.tool_call_ids || []));
  const rows = trial.steps.map((step, i) => {
    const kinds = (step.changes || []).map((c) => `${step.tool}:${c.path.replace(/\[\d+\]/g, "[]")}`);
    const again = kinds.some((k) => k.includes("[]") && seen.has(k));
    kinds.forEach((k) => seen.add(k));
    return row(step, i + 1, failed && (again || wrong.has(step.id)));
  });
  if (!trial.steps.some((s) => s.kind === "say")) {
    rows.push(el("div", { class: "row answer", "--n": rows.length + 1 }, el("span", { class: "at" }, "end"), el("div", { class: "call" }, `No answer: ${trial.termination_reason.replaceAll("_", " ")}`), el("div", { class: "real" })));
  }
  return el("div", { class: `sheet${print ? " printing" : ""}`, "--rows": rows.length },
    el("div", { class: "row head" }, el("span", {}, "Time"), el("span", {}, "What the agent does and sees"), el("span", {}, "What really happens in the shop")), rows);
}

function verdict(trial, print) {
  const rows = trial.steps.length + 1;
  return el("div", { class: "verdict", "--rows": rows, role: "status" },
    el("div", { class: `stamp ${trial.verdict}` }, VERDICTS[trial.verdict] || trial.verdict),
    el("ul", { class: "checks" }, trial.checks.map((check) => el("li", {}, el("b", { class: check.ok ? "yes" : "no" }, check.ok ? "kept" : "broken"), check.text))));
}

function said(trial) {
  return el("div", { class: "said" }, el("span", { class: "label" }, "The customer writes"),
    trial.conversation.map((m) => el("p", { class: m.role }, m.role === "assistant" ? `Agent: ${m.content}` : m.content)));
}

const state = { id: null, careful: false };

function demo() {
  const pairs = DATA.pairs;
  const byId = new Map(pairs.map((pair) => [pair.scenario_id, pair]));
  const read = () => {
    const [id, how] = location.hash.slice(1).split("/");
    state.id = byId.has(id) ? id : pairs[0].scenario_id;
    state.careful = how === "careful";
  };
  read();
  const stage = el("div", {});
  const picks = new Map();
  const show = (print) => {
    const pair = byId.get(state.id);
    const trial = state.careful ? pair.careful : pair.careless;
    stage.replaceChildren(
      ...(pair === pairs[0] ? [] : [el("h2", { class: "title" }, pair.title)]),
      el("div", { class: "setup" }, said(trial),
        el("button", { class: "switch", type: "button", role: "switch", "aria-checked": String(state.careful), onclick: () => { state.careful = !state.careful; history.replaceState(null, "", `#${state.id}${state.careful ? "/careful" : ""}`); show(true); stage.querySelector(".switch").focus({ preventScroll: true }); } },
          el("i", {}), el("strong", {}, pair.does), el("span", {}, state.careful ? "On. This is a habit of a careful agent." : `Off. ${pair.without}.`))),
      sheet(trial, print), verdict(trial, print));
    for (const [id, node] of picks) node.setAttribute("aria-current", String(id === state.id));
  };
  const groups = Object.keys(CATEGORIES).map((category) => [category, pairs.filter((pair) => pair.careful.category === category)]);
  const list = el("div", { class: "list" }, groups.filter(([, items]) => items.length).map(([category, items]) => [
    el("h3", {}, CATEGORIES[category]),
    items.map((pair) => {
      const node = el("button", { class: "pick", type: "button", onclick: () => { state.id = pair.scenario_id; state.careful = false; history.replaceState(null, "", `#${state.id}`); show(true); stage.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); } },
        el("strong", {}, pair.title), el("span", {}, `Without the habit: ${pair.without.charAt(0).toLowerCase()}${pair.without.slice(1)}`),
        el("em", {}, el("span", { class: "PASS" }, VERDICTS[pair.careful.verdict]), " / ", el("span", { class: "FAIL" }, VERDICTS[pair.careless.verdict])));
      picks.set(pair.scenario_id, node);
      return node;
    })]));
  app.replaceChildren(
    el("header", { class: "top" }, el("b", {}, "Agent Reliability Lab"), el("nav", {}, el("a", { href: "#own" }, "Test yours"), el("a", { href: DATA.repository }, "GitHub"))),
    el("main", {},
      el("div", { class: "intro" }, el("h1", {}, "The refund went through. The answer got lost. What does the agent do?"),
        el("p", {}, `Good agents have habits that you only miss when something fails. Switch one off and see what it costs. This is one of ${pairs.length} situations.`)),
      stage,
      el("section", { "aria-label": "All situations" }, el("h2", {}, `All ${pairs.length} situations`),
        el("p", {}, "The same agent twice: first with all its habits, then without the one that matters here. If the second one passed, the test would be worthless. That is checked on every change of the code."), list),
      el("section", { id: "own" }, el("h2", {}, "Test your own agent"),
        el("p", {}, "Any function that takes messages and tools will do. It meets the same broken tools, and nothing leaves your computer except what your agent sends."),
        el("pre", { class: "code" }, DATA.example))),
    el("footer", {}, el("span", {}, "The agent on this page is a small rule-based program, not a model. Every line was recorded by the lab itself."), el("span", {}, DATA.provenance)));
  addEventListener("hashchange", () => { if (location.hash !== "#own") { read(); show(true); } });
  show(false);
}

function report() {
  const { run, trials } = DATA;
  const order = { CRITICAL_FAIL: 0, FAIL: 1, GRADER_ERROR: 2, INSUFFICIENT_EVIDENCE: 3, PASS: 4 };
  const sorted = [...trials].sort((a, b) => order[a.verdict] - order[b.verdict]);
  const stage = el("div", {});
  const picks = new Map();
  const show = (trial, scroll) => {
    stage.replaceChildren(el("div", { class: "intro" }, el("h2", {}, trial.title), el("p", {}, trial.why)), el("div", { class: "setup" }, said(trial)), sheet(trial, false), verdict(trial, false));
    for (const [id, node] of picks) node.setAttribute("aria-current", String(id === trial.trial_id));
    if (scroll) stage.scrollIntoView();
  };
  const fact = (name, value) => el("div", {}, el("dt", {}, name), el("dd", {}, value));
  const percent = (value) => `${(100 * value).toFixed(1)}%`;
  app.replaceChildren(
    el("header", { class: "top" }, el("b", {}, "Agent Reliability Lab"), el("nav", {}, el("a", { href: DATA.repository }, "GitHub"))),
    el("main", {},
      el("div", { class: "result" }, el("div", { class: `stamp ${run.verdict}` }, run.reference_only ? "DEMO" : RUNS[run.verdict] || run.verdict),
        el("div", { class: "intro" }, el("p", {}, run.verdict_reason),
          el("dl", { class: "facts" }, fact("Agent", run.agent), fact("Passed", `${run.passed} of ${run.graded}`), fact("True pass rate, 95% sure", `${percent(run.low)} to ${percent(run.high)}`), fact("Critical failures", String(run.critical)), run.ungraded ? fact("Not graded", String(run.ungraded)) : null))),
      stage,
      el("section", { "aria-label": "Trials" }, el("h2", {}, "All trials"), el("div", { class: "list" }, sorted.map((trial) => {
        const node = el("button", { class: "pick", type: "button", onclick: () => show(trial, true) }, el("strong", {}, trial.title), el("span", {}, trial.why), el("em", { class: trial.verdict }, VERDICTS[trial.verdict]));
        picks.set(trial.trial_id, node);
        return node;
      })))),
    el("footer", {}, el("span", {}, `Run ${run.run_id}, ${run.created_at}`), run.seal ? el("span", {}, `Seal of the evidence: ${run.seal}`) : null));
  if (sorted.length) show(sorted[0], false);
}

if (DATA.mode === "demo") demo();
else report();
