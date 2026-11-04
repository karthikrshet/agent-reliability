# Standalone Career & Skills MCP Agent

This example implements a self-contained **Model Context Protocol (MCP 2024-11-05)** agent communicating over `stdio` via JSON-RPC 2.0.

It models the Career-Agents evaluation pattern and requires **zero external API keys or dependencies**.

---

## 🛠 Available MCP Tools

1. `search_career_paths`: Queries roles by keywords (`python`, `distributed_systems`, `ai`).
2. `assess_readiness`: Calculates candidate skill alignment percentage against target competencies.
3. `recommend_skills`: Generates prioritized skill bridge recommendations.

---

## 🚀 Running the MCP Agent

```bash
python examples/standalone-mcp-agent/server.py
```

### Stdio JSON-RPC Interaction Example

Send `initialize`:
```json
{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
```

List tools:
```json
{"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
```

Call tool:
```json
{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_career_paths", "arguments": {"query": "reliability"}}}
```

---

## 🧪 Testing with ARL

```bash
pytest tests/demo/test_inbuilt_demo_suite.py -k "test_demo_10_mcp_career_agents_conformance" -v
```

