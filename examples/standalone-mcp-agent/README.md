# A small MCP server

A self-contained server for the Model Context Protocol, over standard input and output. It has three tools that look up career paths in a built-in list. It needs no keys and no packages.

It is here to try out MCP clients. The lab does not test MCP servers: it tests agents, which call tools. To give an assistant access to the lab itself, use `arl-mcp`, see the [README](../../README.md#use-it-from-claude-or-cursor).

```sh
python examples/standalone-mcp-agent/server.py
```

Then send one JSON message per line:

```json
{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
{"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_career_paths", "arguments": {"query": "reliability"}}}
```
