"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import { Problem, Range, Stamp, useLoaded, Waiting } from "@/components/parts";
import { TrialSheet } from "@/components/TrialSheet";
import {
  cancelRun,
  getEvidence,
  getRun,
  getTrials,
  reportUrl,
  type Evidence,
  type Run,
  type Trial,
} from "@/lib/api";
import { FINISHED, percent, runVerdict, VERDICTS, when } from "@/lib/words";

const ORDER = ["CRITICAL_FAIL", "FAIL", "GRADER_ERROR", "INSUFFICIENT_EVIDENCE", "PASS"];
const FORMATS = [
  ["html", "HTML page"],
  ["markdown", "Markdown"],
  ["sarif", "SARIF"],
  ["json", "JSON"],
];

function Result({ run }: { run: Run }) {
  const low = run.pass_rate_ci_lower;
  const high = run.pass_rate_ci_upper;
  const waiting = run.total_trials - run.passed_trials - run.failed_trials - run.ungraded_trials;
  const verdict = runVerdict(run);
  return (
    <div className="result">
      <Stamp text={verdict.text} tone={verdict.tone} />
      <div className="grid gap-3.5">
        <p>
          {run.verdict_reason ??
            (FINISHED.includes(run.state) ? "This run has no result." : `${waiting} trials to go.`)}
        </p>
        <dl className="facts">
          <div>
            <dt>Agent</dt>
            <dd>{run.agent ?? "unknown"}</dd>
          </div>
          <div>
            <dt>Passed</dt>
            <dd>
              {run.passed_trials} of {FINISHED.includes(run.state) ? run.completed_trials : run.total_trials}
            </dd>
          </div>
          {run.pass_rate !== null && low !== null && high !== null && (
            <div>
              <dt>True pass rate, 95% sure</dt>
              <dd>
                {percent(low)} to {percent(high)}
              </dd>
              <Range rate={run.pass_rate} low={low} high={high} />
            </div>
          )}
          <div>
            <dt>Critical failures</dt>
            <dd className={run.critical_failures ? "text-bad" : ""}>{run.critical_failures}</dd>
          </div>
          {run.ungraded_trials > 0 && (
            <div>
              <dt>Not graded</dt>
              <dd>{run.ungraded_trials}</dd>
            </div>
          )}
        </dl>
      </div>
    </div>
  );
}

function EvidenceLine({ evidence }: { evidence: Evidence }) {
  if (!evidence.integrity_verified) {
    return <Problem>The evidence is not intact: {evidence.problems[0]}</Problem>;
  }
  return (
    <span title={`Seal: ${evidence.seal}`}>
      Evidence intact, {evidence.files} files checked just now
    </span>
  );
}

export default function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const load = useCallback(async () => {
    const [run, trials] = await Promise.all([getRun(id), getTrials(id)]);
    const evidence = run.state === "COMPLETED" ? await getEvidence(id) : null;
    return { run, trials, evidence };
  }, [id]);
  const { data, error, reload } = useLoaded(load);
  const [picked, setPicked] = useState<string | null>(null);
  const stage = useRef<HTMLDivElement>(null);

  const open = data !== null && !FINISHED.includes(data.run.state);
  useEffect(() => {
    if (!open) return;
    const timer = setInterval(() => void reload(), 1000);
    return () => clearInterval(timer);
  }, [open, reload]);

  if (error) return <Problem>{error}</Problem>;
  if (!data) return <Waiting />;
  const { run, evidence } = data;
  const trials = open
    ? data.trials
    : [...data.trials].sort((a, b) => ORDER.indexOf(a.verdict ?? "") - ORDER.indexOf(b.verdict ?? ""));
  // Several trials of one situation have the same title, so number them
  const often = new Set(trials.map((trial) => trial.scenario_id)).size < trials.length;
  const numbers = new Map<string, number>();
  const count = new Map<string, number>();
  for (const trial of data.trials) {
    const number = (count.get(trial.scenario_id) ?? 0) + 1;
    count.set(trial.scenario_id, number);
    numbers.set(trial.trial_id, number);
  }
  const shown = trials.find((trial) => trial.trial_id === picked) ?? trials[0];

  const pick = (trial: Trial) => {
    setPicked(trial.trial_id);
    // Below the list on a narrow screen, so go there
    if (matchMedia("(max-width: 1080px)").matches) stage.current?.scrollIntoView();
  };

  return (
    <>
      <div className="top">
        <div>
          <h1>Run of {when(run.created_at)}</h1>
          <p>{run.id}</p>
        </div>
        {open && (
          <button type="button" className="button quiet" onClick={() => void cancelRun(id).then(reload)}>
            Stop this run
          </button>
        )}
      </div>
      <Result run={run} />
      {run.state === "COMPLETED" && (
        <div className="links">
          <span>
            Report:{" "}
            {FORMATS.map(([format, name], i) => (
              <span key={format}>
                {i > 0 && ", "}
                <a href={reportUrl(id, format)} target="_blank" rel="noreferrer">
                  {name}
                </a>
              </span>
            ))}
          </span>
          {evidence && <EvidenceLine evidence={evidence} />}
        </div>
      )}
      <div className="split">
        <div className="lines" aria-label="Trials">
          {trials.map((trial) => (
            <button
              key={trial.trial_id}
              type="button"
              className="line"
              aria-current={trial === shown}
              onClick={() => pick(trial)}
            >
              <strong>
                {trial.title}
                {often && <span className="font-normal text-soft"> #{numbers.get(trial.trial_id)}</span>}
              </strong>
              <em className={trial.verdict === "PASS" ? "good" : trial.verdict?.includes("FAIL") ? "bad" : "soft"}>
                {trial.verdict ? VERDICTS[trial.verdict] : "waits"}
              </em>
            </button>
          ))}
        </div>
        <div ref={stage} className="scroll-mt-5">
          {shown?.steps ? (
            <TrialSheet trial={shown} />
          ) : (
            <p className="text-soft">The steps are here as soon as the run is finished.</p>
          )}
        </div>
      </div>
    </>
  );
}
