# Connecting an agent

## A Python function

```sh
agentlab run --agent my_module:my_agent
```

The module is looked up in the current folder and in the installed packages. The function gets:

- `messages`: the whole conversation in the chat format of OpenAI. First the system prompt, then the customer, then earlier calls and their results.
- `tools`: the tools in the function calling format of OpenAI.

It is called once per turn and returns one of these:

- text: the final answer
- `{"content": ..., "tool_calls": [...]}`, or an object with these attributes, such as the message of the OpenAI client
- a list of `{"name": ..., "arguments": {...}}`

It may be async.

### Frameworks that run their tools themselves

LangGraph, CrewAI, the OpenAI Agents SDK and others have their own loop. For them, take a third parameter with the name `call`. The function is then called once, and only returns the final answer:

```python
def my_agent(messages, tools, call):
    orders = call("order_lookup", {"customer_id": "customer-101"})
    return f"You have {orders['count']} orders."
```

`call` runs a tool in the lab, with the faults of the scenario. In an async function, write `await call(...)`, also several at once with `asyncio.gather`. A complete agent: [the LangGraph example](../examples/langgraph-agent/README.md).

## A service

```sh
agentlab run --agent https://agent.example.com
```

The lab sends three kinds of requests. [This table](../examples/deterministic-http-reference-agent/README.md#the-contract) has all fields.

## A model

```sh
export OPENAI_API_KEY=...
agentlab run --agent openai:gpt-6-luna
agentlab run --agent openai:llama3.1 --base-url http://127.0.0.1:11434/v1 --allow-local
```

This tests the model with the instructions of the lab, not your agent. It is a good first look at a model.

## Agents on your own computer

Private and local addresses are blocked, so that a server that runs tests for others cannot be used to reach the network behind it. `--allow-local` allows them for one run. A [server](deployment.md) needs `ARL_ENVIRONMENT=development` and `ARL_ALLOW_LOCALHOST_TARGETS=true`.

## Names of tools

Inside the lab, a tool is called `order.lookup`. Your agent sees `order_lookup`, because the APIs of OpenAI and Anthropic refuse a name with a dot. Both names work in a call.

## Writing an adapter

Everything above is built on `AgentAdapter` in [`adapter.py`](../packages/protocol/src/arl/protocol/adapter.py). You only need your own for something that a function cannot do. Three rules:

1. Read a tool result with `tool_result_text(result)`. It raises an error if there is none. An adapter that hands the agent an empty result would hide every fault from it.
2. If the agent cannot be reached or answers with nonsense, raise `AgentCommunicationError` or `AgentExecutionError`. Then the trial counts as not graded, not as failed.
3. Check every address with `validate_url_for_ssrf(url)` before you use it.

Add yours to [this test](../tests/test_every_adapter_sees_everything.py). It runs the same agent through every adapter in all scenarios, and expects the same verdicts.
