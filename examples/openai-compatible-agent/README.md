# A model without an agent around it

The lab can run the loop itself: it sends the conversation and the tools to a model, executes the calls it asks for, and sends the results back. Any API that speaks like OpenAI works.

```sh
# OpenAI
export OPENAI_API_KEY=...
agentlab run --agent openai:gpt-6-luna

# A model on this computer, with Ollama
agentlab run --agent openai:llama3.1 --base-url http://127.0.0.1:11434/v1 --allow-local
```

Models do not always answer the same. Use `--trials 3` or more, and look at the interval, not only at the pass rate. A run with a paid model costs money: 25 scenarios with one trial are about 60 to 100 requests.
