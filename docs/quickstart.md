# Quickstart

You need Python 3.12 or newer. Everything here works without a key, until the point where your own model comes in.

## 1. Install

```sh
pip install git+https://github.com/karthikrshet/agent-reliability
agentlab doctor
```

`doctor` runs all 25 scenarios with the built-in agent, once careful and once careless. It should say `25 of 25 scenarios work`.

## 2. See what the lab finds

```sh
agentlab demo
```

An agent refunds a customer. The refund goes through, but the answer gets lost, so the agent tries again. The table shows what the agent saw, next to what really happened: two payments. After that comes the same agent with one better habit.

There are 19 such habits. `agentlab demo retry` shows another one, and a wrong name lists all of them.

## 3. Test your agent

Write a function that takes messages and tools, in the format of the OpenAI API:

```python
# my_agent.py
from openai import OpenAI

client = OpenAI()


def agent(messages, tools):
    reply = client.chat.completions.create(model="gpt-6-luna", messages=messages, tools=tools)
    return reply.choices[0].message
```

```sh
agentlab run --agent my_agent:agent --scenario scenarios/failure-recovery
```

Without `--scenario`, all 25 run. The [adapters](adapters.md) page has the other ways to connect an agent.

The tools belong to the simulated shop of the lab, and your agent only sees them. If you would rather test it with its own tools, start from the [bank example](../examples/fintech-payment-agent/README.md).

## 4. Look at what went wrong

```sh
agentlab replay                  # every failed trial of the last run, step by step
agentlab report --format html    # the same as a page
```

Then change your agent, run it again, and compare:

```sh
agentlab compare latest~1 latest
```

## 5. Keep it that way

```sh
agentlab test --agent my_agent:agent --trials 5
```

`test` is `run` for CI: it exits with 1 if the agent is not good enough. On GitHub, [the action](../README.md#in-ci) does the rest.

If something does not work, see [Troubleshooting](troubleshooting.md).
