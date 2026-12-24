"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useState, type FormEvent } from "react";
import { Problem, useLoaded, Waiting } from "@/components/parts";
import {
  addAgent,
  getAgents,
  getHabits,
  getScenarios,
  startRun,
  type Agent,
  type Habit,
  type NewAgent,
  type Scenario,
} from "@/lib/api";
import { CATEGORIES, percent, surelyAbove } from "@/lib/words";

type Kind = "known" | "reference" | "http" | "openai";

/** Reads the form. The names of the fields are the ones in the JSX below. */
async function agentOf(form: FormData, agents: Agent[], habits: Habit[]): Promise<Agent> {
  const text = (name: string) => String(form.get(name) ?? "").trim();
  const kind = text("kind") as Kind;
  if (kind === "known") {
    const known = agents.find((agent) => agent.id === text("agent"));
    if (!known) throw new Error("Choose an agent");
    return known;
  }
  const url = text(`${kind}-url`) || undefined;
  const fresh: Record<Exclude<Kind, "known">, NewAgent> = {
    reference: {
      name: habits.find((habit) => habit.id === text("habit"))?.without ?? "Careful agent",
      framework: "reference",
      metadata: { without: text("habit") ? [text("habit")] : [] },
    },
    http: { name: url ?? "", framework: "http", endpoint_url: url },
    openai: {
      name: text("model"),
      framework: "openai",
      endpoint_url: url,
      metadata: { model: text("model") },
    },
  };
  return addAgent(fresh[kind]);
}

function scenariosOf(form: FormData, scenarios: Scenario[]): string[] {
  const what = String(form.get("what"));
  if (what in CATEGORIES) return scenarios.filter((s) => s.category === what).map((s) => s.id);
  return scenarios.some((s) => s.id === what) ? [what] : [];
}

function Form() {
  const router = useRouter();
  const wanted = useSearchParams().get("scenario") ?? "all";
  const load = useCallback(() => Promise.all([getAgents(), getHabits(), getScenarios()]), []);
  const { data, error } = useLoaded(load);
  const [kind, setKind] = useState<Kind>("reference");
  const [what, setWhat] = useState(wanted);
  const [trials, setTrials] = useState(1);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  if (error) return <Problem>{error}</Problem>;
  if (!data) return <Waiting />;
  const [agents, habits, scenarios] = data;
  const situations =
    what === "all" ? scenarios.length : scenarios.filter((s) => s.category === what).length || 1;
  const total = situations * trials;

  const start = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setProblem(null);
    try {
      const agent = await agentOf(form, agents, habits);
      const run = await startRun(agent, scenariosOf(form, scenarios), trials);
      router.push(`/runs/${run.id}`);
    } catch (reason) {
      setProblem((reason as Error).message);
      setBusy(false);
    }
  };

  const option = (value: Kind, title: string, text: string) => (
    <label className="option">
      <input type="radio" name="kind" value={value} checked={kind === value} onChange={() => setKind(value)} />
      <strong>{title}</strong>
      <span>{text}</span>
    </label>
  );

  return (
    <form className="form" onSubmit={(event) => void start(event)}>
      <fieldset>
        <legend>Which agent?</legend>
        <div className="options">
          {agents.length > 0 && option("known", "One from before", `${agents.length} so far`)}
          {option("reference", "The built-in agent", "To see how the lab works. It needs no key and no model.")}
          {option("http", "An agent behind an address", "It gets the messages and tools as JSON, see the README.")}
          {option("openai", "A model", "Any API that speaks like OpenAI. The key is OPENAI_API_KEY on the server.")}
        </div>
        {kind === "known" && (
          <label className="field">
            <span className="label">Agent</span>
            <select name="agent">
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {kind === "reference" && (
          <label className="field">
            <span className="label">Which habit should it lack?</span>
            <select name="habit" defaultValue="check_before_repeating">
              <option value="">None, it is careful</option>
              {habits.map((habit) => (
                <option key={habit.id} value={habit.id}>
                  {habit.without}
                </option>
              ))}
            </select>
          </label>
        )}
        {kind === "http" && (
          <label className="field">
            <span className="label">Address</span>
            <input name="http-url" type="url" required placeholder="https://agent.example.com" />
          </label>
        )}
        {kind === "openai" && (
          <>
            <label className="field">
              <span className="label">Model</span>
              <input name="model" required placeholder="llama3.1" />
            </label>
            <label className="field">
              <span className="label">Address of the API, if it is not OpenAI</span>
              <input name="openai-url" type="url" placeholder="http://127.0.0.1:11434/v1" />
            </label>
          </>
        )}
      </fieldset>
      <fieldset>
        <legend>In which situations?</legend>
        <select name="what" aria-label="Situations" value={what} onChange={(event) => setWhat(event.target.value)}>
          <option value="all">All {scenarios.length}</option>
          {Object.entries(CATEGORIES).map(([category, name]) => (
            <optgroup key={category} label={name}>
              <option value={category}>{name}: all of them</option>
              {scenarios
                .filter((scenario) => scenario.category === category)
                .map((scenario) => (
                  <option key={scenario.id} value={scenario.id}>
                    {scenario.title}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
      </fieldset>
      <fieldset>
        <legend>How often each?</legend>
        <input
          type="number"
          aria-label="Trials per situation"
          min={1}
          max={50}
          required
          value={trials || ""}
          onChange={(event) => setTrials(event.target.valueAsNumber || 0)}
          className="max-w-28"
        />
        <p className="hint">
          {total} {total === 1 ? "trial" : "trials"}. Even if all of them pass, you can only be 95% sure that the
          true pass rate is above {percent(surelyAbove(total))}.
        </p>
      </fieldset>
      {problem && <Problem>{problem}</Problem>}
      <div>
        <button type="submit" className="button" disabled={busy}>
          {busy ? "Starting…" : "Start the test"}
        </button>
      </div>
    </form>
  );
}

export default function NewRunPage() {
  return (
    <>
      <div className="top">
        <h1>Test an agent</h1>
      </div>
      <Suspense fallback={<Waiting />}>
        <Form />
      </Suspense>
    </>
  );
}
