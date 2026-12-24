# Your own tools: a bank

The lab comes with a simulated shop. If your agent has other tools, bring your own environment. This one is a bank with one tool.

| File | What it is |
| --- | --- |
| `bank.py` | The environment: tools, instructions, and what a call really does |
| `scenarios/` | A situation: a transfer goes through, but its answer gets lost |
| `agent.py` | Two agents. One sends an idempotency key, the other does not. |
| `server.py` | The same agents as a service, for `--agent http://127.0.0.1:8081 --allow-local` |

```sh
cd examples/fintech-payment-agent
agentlab run --environment bank:Bank --scenario scenarios --agent agent:careless
agentlab replay latest
agentlab run --environment bank:Bank --scenario scenarios --agent agent:careful
```

The careless agent sends $200 instead of $100. The careful one passes.
