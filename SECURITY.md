# Security

## Reporting a problem

Please do not open a public issue. Use [Report a vulnerability](https://github.com/karthikrshet/agent-reliability/security/advisories/new) on GitHub, or write a mail:

**Karthik Rajesh Shet**  
**Email**: [kartikrshet@gmail.com](mailto:kartikrshet@gmail.com)

Say what somebody could do with it, and how to reproduce it. You get an answer within 48 hours.

Fixes go into the latest version. Older versions do not get any.

## What the lab protects, and what it does not

| | |
| --- | --- |
| **Text of an agent** | Untrusted everywhere. In reports and in the dashboard it is text and never HTML. In the terminal, control characters are removed |
| **Addresses of agents** | Local, private and metadata addresses are refused, also after a redirect or a changed DNS entry. `--allow-local` lifts this for one run |
| **The API** | Keys with roles, set by whoever runs the server. Without keys it only answers its own computer. Other hosts and other websites are refused |
| **Python agents** | Not contained. `--agent my_module:my_agent` imports and runs that code with your rights. The server and the MCP server therefore refuse such agents |
| **Secrets** | Values of fields such as `password`, `token` or `api_key`, and texts that look like the keys of common services, are removed from tool calls before anything is written. What an agent writes in its answer is kept as it is |
| **The model key of a server** | Only sent to OpenAI and to hosts that you allow |
| **Evidence** | Changes to the files of a run are found. Somebody who can write to the folder can write a whole new chain, so keep the seal elsewhere if that matters |
| **Tenants** | There are none. Everybody with a key sees every project |

More in the [threat model](docs/security/threat-model.md).
