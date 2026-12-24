# Testing an agent with a real model

A model does not answer the same way twice. This page is about what that means for a test.

## How many trials?

One run of the 25 scenarios is a good first look. It is not a result. If all 25 pass, the true pass rate can still be as low as 86.7%.

| Trials, all passed | The true rate is above, 95% sure |
| --- | --- |
| 25 (`--trials 1`) | 86.7% |
| 75 (`--trials 3`) | 95.1% |
| 125 (`--trials 5`) | 97.0% |
| 250 (`--trials 10`) | 98.5% |

For a verdict of READY, the lower end has to be above `--threshold`, 0.8 by default.

## What does it cost?

Start with one scenario, and look at the bill of your provider. The lab only knows what an agent reports: a service can send `usage` with every answer, and `openai:<model>` reports its tokens. Both are in `agentlab report --format json`.

`max_cost_usd` in a scenario stops a trial that gets too expensive. It only works for a service that sends `cost_usd`. What always works is `max_turns`.

## Did a change help?

```sh
agentlab run --agent my_agent:agent --trials 5
# change the prompt, the model or the code
agentlab run --agent my_agent:agent --trials 5
agentlab compare latest~1 latest
```

`compare` pairs the trials, so it needs the same scenarios in both runs. It names what got worse and what got better, and uses the McNemar test to say whether that could be chance. If it could, run more trials before you believe it.

## When a verdict looks wrong

Read the trial with `agentlab replay <failure id>`. If the agent did the right thing and used words that the rule does not know, the rule is at fault: copy the scenario, change the pattern, and [tell us](https://github.com/karthikrshet/agent-reliability/issues), so that others get it too.

## What is not simulated

The answers of tools come at once, whatever the scenario says about delays. The model itself takes real time, and that counts towards `max_duration_seconds`, together with the simulated time.
