# A LangGraph agent

LangGraph runs its tools itself. `agent.py` therefore takes a third parameter, `call`, and gives it to every tool of the graph. The same works for CrewAI, the OpenAI Agents SDK and others: make their tools from the list `tools`, and let each of them return `call(name, arguments)`.

```sh
pip install langchain langchain-openai
export OPENAI_API_KEY=...
cd examples/langgraph-agent
agentlab run --agent agent:agent
```

`MODEL` chooses another model, for example `MODEL=ollama:llama3.1` with `pip install langchain-ollama`.
