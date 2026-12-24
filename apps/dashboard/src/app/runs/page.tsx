"use client";

import Link from "next/link";
import { useEffect } from "react";
import { Problem, Range, useLoaded, Waiting } from "@/components/parts";
import { getRuns, type Run } from "@/lib/api";
import { FINISHED, runVerdict, when } from "@/lib/words";

function Line({ run }: { run: Run }) {
  const verdict = runVerdict(run);
  const rate = run.pass_rate;
  return (
    <Link href={`/runs/${run.id}`} className="line run">
      <em className={verdict.tone}>{verdict.text}</em>
      <strong>{run.agent ?? "unknown agent"}</strong>
      <span className="date text-soft">{when(run.created_at)}</span>
      <span className="rate">
        {run.passed_trials} of {FINISHED.includes(run.state) ? run.completed_trials : run.total_trials} passed
        {rate !== null && run.pass_rate_ci_lower !== null && run.pass_rate_ci_upper !== null && (
          <Range rate={rate} low={run.pass_rate_ci_lower} high={run.pass_rate_ci_upper} />
        )}
      </span>
    </Link>
  );
}

export default function RunsPage() {
  const { data: runs, error, reload } = useLoaded(getRuns);
  const busy = runs?.some((run) => !FINISHED.includes(run.state)) ?? false;
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => void reload(), 2000);
    return () => clearInterval(timer);
  }, [busy, reload]);

  return (
    <>
      <div className="top">
        <div>
          <h1>Runs</h1>
          <p>Every test of an agent, from here and from the command line in the same folder.</p>
        </div>
        <Link href="/runs/new" className="button">
          Test an agent
        </Link>
      </div>
      {error && <Problem>{error}. Is the server running? Start it with: agentlab serve</Problem>}
      {!runs && !error && <Waiting />}
      {runs?.length === 0 && (
        <div className="empty">
          <h2>No run yet</h2>
          <p className="text-soft">
            Try it with the built-in agent first, or test your own from the command line:
          </p>
          <pre className="code">agentlab run --agent my_module:my_agent</pre>
        </div>
      )}
      {runs && runs.length > 0 && (
        <div className="lines">
          {runs.map((run) => (
            <Line key={run.id} run={run} />
          ))}
        </div>
      )}
    </>
  );
}
