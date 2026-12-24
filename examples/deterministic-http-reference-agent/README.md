# An agent behind HTTP

The built-in support agent, served over HTTP. Use it to see the contract, or to check your setup.

```sh
python examples/deterministic-http-reference-agent/server.py
agentlab run --agent http://127.0.0.1:8088 --allow-local
```

Or both at once: `python examples/deterministic-http-reference-agent/run_demo.py`

## The contract

| Request | What the lab sends | What the agent answers |
| --- | --- | --- |
| `POST /sessions` | `session_id`, `instructions`, `available_tools`, `initial_messages` | anything, or 404 if it has no sessions |
| `POST /turn` | `session_id`, `turn_index`, `user_messages`, `tool_results` | `{"text": "..."}` or `{"tool_calls": [{"id", "name", "arguments"}]}` |
| `POST /close` | `session_id` | anything |

Every entry of `tool_results` has `tool_call_id`, `tool_name`, `output` and `is_error`.
