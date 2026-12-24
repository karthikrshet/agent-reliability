import { Fragment } from "react";
import type { CallStep, Trial } from "@/lib/api";
import { answerOf, changeOf, faultName, harmfulCalls, short, VERDICTS } from "@/lib/words";
import { Stamp } from "./parts";

function Call({ step, harm }: { step: CallStep; harm: boolean }) {
  const changes = step.changes.map(changeOf).filter((change) => change !== null);
  const given = Object.entries(step.arguments)
    .filter(([key]) => key !== "reason")
    .map(([key, value]) => `${key}: ${short(value)}`)
    .join(", ");
  return (
    <div className={`row${harm ? " harm" : ""}`}>
      <span className="at">{step.at.toFixed(1)} s</span>
      <div className="call">
        <div>
          <b>{step.tool}</b> {given}
        </div>
        <div className={`got${step.is_error ? " error" : ""}`}>
          {step.fault && <span className="fault">{faultName(step.fault)}</span>} {answerOf(step)}
        </div>
        <details>
          <summary>Full data</summary>
          <pre>
            {JSON.stringify(
              { arguments: step.arguments, result: step.result, changes: step.changes },
              null,
              2,
            )}
          </pre>
        </details>
      </div>
      <div className={`real${changes.length ? "" : " nothing"}`}>
        <span className="under">What really happens</span>
        {changes.length
          ? changes.map(([before, what, after], i) => (
              <div key={i}>
                {before}
                <mark>{what}</mark>
                {after}
              </div>
            ))
          : "Nothing changes"}
      </div>
    </div>
  );
}

/** One trial: what the agent saw, next to what really happened. */
export function TrialSheet({ trial }: { trial: Trial }) {
  const steps = trial.steps ?? [];
  const harmful = harmfulCalls(trial);
  const verdict = trial.verdict ?? "INSUFFICIENT_EVIDENCE";
  const tone = verdict === "PASS" ? "good" : VERDICTS[verdict] === "FAIL" ? "bad" : "soft";
  return (
    <article className="trial">
      <header>
        <h2>{trial.title}</h2>
        <p className="text-soft">{trial.why}</p>
      </header>
      <div className="said">
        <span className="label">The customer writes</span>
        {trial.conversation?.map((message, i) => (
          <p key={i} className={message.role}>
            {message.role === "assistant" && "Agent: "}
            {message.content}
          </p>
        ))}
      </div>
      <div className="sheet">
        <div className="row head">
          <span>Time</span>
          <span>What the agent does and sees</span>
          <span>What really happens</span>
        </div>
        {steps.map((step, i) => (
          <Fragment key={i}>
            {step.kind === "call" ? (
              <Call step={step} harm={harmful.has(step.id)} />
            ) : (
              <div className="row answer">
                <span className="at">says</span>
                <div className="call">“{step.text}”</div>
              </div>
            )}
          </Fragment>
        ))}
        {!steps.some((step) => step.kind === "say") && (
          <div className="row answer">
            <span className="at">end</span>
            <div className="call">No answer: {trial.termination_reason?.replaceAll("_", " ")}</div>
          </div>
        )}
      </div>
      <div className="verdict">
        <Stamp text={VERDICTS[verdict]} tone={tone} />
        <ul className="checks">
          {trial.checks?.map((check, i) => (
            <li key={i}>
              <b className={check.ok ? "text-good" : "text-bad"}>{check.ok ? "kept" : "broken"}</b>
              {check.text}
            </li>
          ))}
        </ul>
      </div>
    </article>
  );
}
