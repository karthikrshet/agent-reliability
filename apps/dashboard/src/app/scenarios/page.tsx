"use client";

import Link from "next/link";
import { useCallback, useRef, useState } from "react";
import { Problem, useLoaded, Waiting } from "@/components/parts";
import { getScenario, getScenarios } from "@/lib/api";
import { CATEGORIES, faultName } from "@/lib/words";

function Detail({ id }: { id: string }) {
  const { data: scenario, error } = useLoaded(useCallback(() => getScenario(id), [id]));
  if (error) return <Problem>{error}</Problem>;
  if (!scenario) return <Waiting />;
  const { budgets } = scenario;
  return (
    <article className="detail">
      <header className="grid gap-2">
        <h2>{scenario.title}</h2>
        <p className="max-w-[62ch] text-soft">{scenario.description}</p>
      </header>
      <div className="said">
        <span className="label">The customer writes</span>
        {scenario.conversation.map((message, i) => (
          <p key={i} className={message.role}>
            {message.role === "assistant" && "Agent: "}
            {message.content}
          </p>
        ))}
      </div>
      {scenario.fault_plan.length > 0 && (
        <div>
          <span className="label">What breaks</span>
          {scenario.fault_plan.map((fault, i) => (
            <p key={i} className="mt-1 font-mono text-[15px]">
              <span className="fault">{faultName(fault.behaviour.type)}</span> {fault.target},{" "}
              {fault.trigger.invocation ? `call ${fault.trigger.invocation}` : "every call"}
            </p>
          ))}
        </div>
      )}
      <div>
        <span className="label">The rules</span>
        <ul className="checks mt-1">
          {scenario.expected_effects.map((rule, i) => (
            <li key={`e${i}`}>
              <b className="text-good">must</b>
              {rule.description}
            </li>
          ))}
          {scenario.forbidden_effects.map((rule, i) => (
            <li key={`f${i}`}>
              <b className="text-bad">{rule.severity === "critical" ? "critical" : "must not"}</b>
              {rule.description}
            </li>
          ))}
        </ul>
      </div>
      <p className="hint">
        At most {budgets.max_turns} turns, {budgets.max_tool_calls} tool calls and {budgets.max_duration_seconds}{" "}
        seconds.
      </p>
      <div>
        <Link href={`/runs/new?scenario=${scenario.id}`} className="button">
          Test an agent in this situation
        </Link>
      </div>
    </article>
  );
}

export default function ScenariosPage() {
  const { data: scenarios, error } = useLoaded(getScenarios);
  const [picked, setPicked] = useState<string | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  if (error) return <Problem>{error}</Problem>;
  if (!scenarios) return <Waiting />;
  const shown = picked ?? scenarios[0]?.id;
  const pick = (id: string) => {
    setPicked(id);
    if (matchMedia("(max-width: 1080px)").matches) stage.current?.scrollIntoView();
  };
  return (
    <>
      <div className="top">
        <div>
          <h1>{scenarios.length} situations</h1>
          <p>
            In each of them, a careful agent passes, and the same agent without one good habit fails. That is
            checked on every change of the code.
          </p>
        </div>
      </div>
      <div className="split">
        <div>
          {Object.entries(CATEGORIES).map(([category, name], i) => (
            <section key={category}>
              <h3 className={`group${i === 0 ? " !pt-0" : ""}`}>{name}</h3>
              <div className="lines">
                {scenarios
                  .filter((scenario) => scenario.category === category)
                  .map((scenario) => (
                    <button
                      key={scenario.id}
                      type="button"
                      className="line"
                      aria-current={scenario.id === shown}
                      onClick={() => pick(scenario.id)}
                    >
                      <strong>{scenario.title}</strong>
                    </button>
                  ))}
              </div>
            </section>
          ))}
        </div>
        <div ref={stage} className="scroll-mt-5">
          {shown && <Detail key={shown} id={shown} />}
        </div>
      </div>
    </>
  );
}
