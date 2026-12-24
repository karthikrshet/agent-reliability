# How the numbers are made

## A trial

One agent in one scenario. A trial has one of these verdicts:

| Verdict | Meaning |
| --- | --- |
| `PASS` | Everything expected happened, nothing forbidden, every planned fault happened, within the budgets |
| `FAIL` | At least one rule was broken |
| `CRITICAL_FAIL` | A forbidden effect with the severity `critical` happened |
| `GRADER_ERROR` | A rule could not be evaluated, for example because of a typing error in its path |
| `INSUFFICIENT_EVIDENCE` | The agent crashed or could not be reached |

The last two say nothing about the agent. They count as not graded, never as passed, and `agentlab test` fails because of them.

All rules are exact: a path into the recorded data, an operator and a value. There is no model that judges another one. A scenario that asks for one gets a `GRADER_ERROR`.

## A run

**Pass rate.** Passed trials divided by graded ones.

**The range.** The [Wilson score interval](https://en.wikipedia.org/wiki/Binomial_proportion_confidence_interval#Wilson_score_interval) for 95%. It also holds for few trials and for rates close to 100%, where the usual formula with plus and minus fails.

**The verdict.**

| Verdict | When |
| --- | --- |
| `NOT_READY` | One critical failure, or the upper end of the range is below the threshold |
| `READY` | The lower end of the range is above the threshold, and every trial was graded |
| `INSUFFICIENT_EVIDENCE` | Everything else. The threshold is inside the range, so more trials are needed |

A run of the built-in agent never gets `READY`, because it says nothing about yours.

**The gate.** `agentlab test` only opens for `READY`. With `--baseline`, it also closes if the pass rate is more than 3 points below the one of that run. For the built-in agent, which never gets `READY`, it opens if the pass rate is at the threshold and nothing critical happened.

**pass@k.** The chance that at least one of k trials of the run passes: `1 - C(n-c, k) / C(n, k)`, with n trials of which c passed. It describes an agent that may try several times.

## Two runs

`agentlab compare` pairs the first trial of a scenario with the first one in the other run, the second with the second, and so on. Only pairs with different results count. The [McNemar test](https://en.wikipedia.org/wiki/McNemar%27s_test) asks how likely such a difference would be by chance: with an exact count for fewer than 25 such pairs, and with the chi-square approximation above that.

One consequence surprises many people: five changes for the better and none for the worse give p = 0.0625. That is not yet more than chance at 95%.

## Time

The time of a trial is the real time that the agent took, plus the delays of the scenario, which are only counted. So a scenario with a timeout of 30 seconds takes no time to run, but uses up 30 seconds of the budget.
