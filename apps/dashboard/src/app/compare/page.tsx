"use client";

import { useCallback, useState } from "react";
import { Problem, useLoaded, Waiting } from "@/components/parts";
import { compareRuns, getRuns, type Run } from "@/lib/api";
import { percent, when } from "@/lib/words";

const nameOf = (run: Run) => `${run.agent}, ${when(run.created_at)}, ${run.passed_trials} of ${run.completed_trials}`;

function Result({ before, after }: { before: string; after: string }) {
  const { data, error } = useLoaded(useCallback(() => compareRuns(before, after), [before, after]));
  if (error) return <Problem>{error}</Problem>;
  if (!data) return <Waiting />;
  if (data.common_scenarios_count === 0) return <Problem>These runs have no situation in common</Problem>;
  const title = (key: string) => {
    const [id, number] = key.split(" (");
    return `${data.titles[id] ?? id}${number ? ` (${number}` : ""}`;
  };
  const changes = [
    { name: "Worse", tone: "text-bad", items: data.regressions },
    { name: "Better", tone: "text-good", items: data.improvements },
  ];
  return (
    <div className="grid gap-6">
      <p className="text-[24px] font-bold tracking-tight">
        {percent(data.run_a_pass_rate)} → {percent(data.run_b_pass_rate)}
      </p>
      <ul className="checks max-w-[70ch]">
        {changes.flatMap(({ name, tone, items }) =>
          items.map((item) => (
            <li key={item}>
              <b className={tone}>{name}</b>
              {title(item)}
            </li>
          )),
        )}
        {data.regressions.length + data.improvements.length === 0 && <li className="!block">Every trial ended the same.</li>}
      </ul>
      <p className="hint">
        {data.is_statistically_significant
          ? "This is more than chance"
          : "This could be chance. More trials per situation would tell"}{" "}
        (McNemar test, p = {data.mcnemar_p_value.toFixed(3)}, {data.common_scenarios_count} trials in both runs).
      </p>
    </div>
  );
}

export default function ComparePage() {
  const { data, error } = useLoaded(getRuns);
  const [before, setBefore] = useState<string | null>(null);
  const [after, setAfter] = useState<string | null>(null);
  if (error) return <Problem>{error}</Problem>;
  if (!data) return <Waiting />;
  const runs = data.filter((run) => run.state === "COMPLETED");
  const first = before ?? runs[1]?.id;
  const second = after ?? runs[0]?.id;
  const choose = (label: string, value: string, set: (id: string) => void) => (
    <label className="field">
      <span className="label">{label}</span>
      <select value={value} onChange={(event) => set(event.target.value)}>
        {runs.map((run) => (
          <option key={run.id} value={run.id}>
            {nameOf(run)}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <>
      <div className="top">
        <div>
          <h1>Did it get better?</h1>
          <p>Compares two runs trial by trial, and says whether the difference could be chance.</p>
        </div>
      </div>
      {first && second ? (
        <div className="grid gap-9">
          <div className="grid max-w-[760px] gap-4">
            {choose("Before", first, setBefore)}
            {choose("After", second, setAfter)}
          </div>
          <Result key={`${first} ${second}`} before={first} after={second} />
        </div>
      ) : (
        <div className="empty">
          <h2>This needs two finished runs</h2>
          <p className="text-soft">Test an agent, change it, and test it again.</p>
        </div>
      )}
    </>
  );
}
