# Threat model

What could go wrong when you run the lab, and what stands against it. The short version is in [SECURITY.md](../../SECURITY.md).

## Who is trusted

| Party | Trusted? |
| --- | --- |
| You, at the command line | Yes. You can run any code anyway |
| Whoever has an API key | As far as its role goes. An operator can make the server send requests to public addresses |
| The agent under test | No, neither its text nor its calls. A Python agent is an exception: it runs as you |
| A scenario from somebody else | Its data, yes. It cannot run code. Read it before you use it, because it decides what passes |
| Other websites and computers | No |

## Threats

**An agent address that points into your network.** Somebody registers `http://169.254.169.254/` or a name that leads there. Every address is looked up and checked before each request, the request goes to exactly the address that was checked, and redirects are not followed. Local and private ranges, link-local addresses and credentials in the address are refused. If the lab itself is behind a proxy, the proxy looks up the name again, so it has to block private ranges, too. Tests: [`test_security_negative.py`](../../tests/test_security_negative.py), [`test_adapter_conformance.py`](../../tests/test_adapter_conformance.py).

**An agent that writes into the report.** Its answer contains `</script>` or Markdown. Reports store it as data and show it as text, and the HTML page has a policy that only allows its own script. Tests: [`test_evidence_and_reporting.py`](../../packages/evidence/tests/test_evidence_and_reporting.py).

**An agent that never stops.** Turns, calls and seconds are limited in every scenario. The limits are checked by the lab, not by the agent.

**A website that uses your local server.** You run `agentlab serve` and open a hostile page. The server refuses commands with a foreign `Origin`, and requests under a foreign host name. The dashboard does the same.

**Somebody without a key.** Without configured keys, only requests from the same computer are answered. No header can claim a role. Tests: [`test_server_api.py`](../../apps/server/tests/test_server_api.py).

**Code from an API caller.** An agent of the kind `my_module:my_agent` would be imported. The API, its workers and the MCP server refuse it.

**A stolen model key.** Somebody registers a model with their own address as its API, to receive the `OPENAI_API_KEY` of the server. The key only goes to OpenAI and to the hosts in `ARL_MODEL_HOSTS`. The command line does not have this limit, because there you choose the address yourself.

**Changed evidence.** Every file of a run is part of a hash chain, and `agentlab verify` calculates it again. This finds mistakes and careless edits. It does not stop somebody who can write to the folder and makes a new chain. For that, compare the seal with one that you noted elsewhere.

**Two workers with the same trial.** A trial is leased. A worker that lost its lease cannot store a result any more. Tests: [`test_leases_concurrency.py`](../../tests/test_leases_concurrency.py).

## What is left

- An operator can use up the model quota behind `OPENAI_API_KEY` of the workers.
- Prompts and answers are kept in full. Do not put real customer data into scenarios.
- The dashboard has no login of its own.
