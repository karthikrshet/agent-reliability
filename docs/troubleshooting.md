# Troubleshooting

Start with `agentlab doctor`. With `--agent ...` it also checks whether your agent answers.

**"This agent runs on this computer. Add --allow-local to allow that."**
Private addresses are blocked by default. The option allows them for this run. [Why](adapters.md#agents-on-your-own-computer)

**"is not an agent"**
`--agent` takes `my_module:my_agent`, an address with `https://`, or `openai:<model>`. The module has to be in the current folder or installed.

**All trials are ERROR, "The agent did not finish"**
The agent crashed or could not be reached, so nothing was tested. The text after it is the error of your agent. `agentlab doctor --agent ...` tries it with a single question.

**"The agent never got into the situation"**
The scenario plans a fault at a tool that your agent did not call. Such a trial fails, because nothing was tested. If that is fine for your scenario, set `required: false` at the fault.

**A rule fails although the agent did well**
See [When a verdict looks wrong](live-agent-evaluation.md#when-a-verdict-looks-wrong).

**The rule "starts at ..., but there is only ..."**
The path of the rule begins with a field that does not exist. [These exist](scenario-authoring.md#what-a-path-can-look-at)

**"CHANGED" from `agentlab verify`**
A file of the run is different from what was written after it. An editor that saves the file in another format is enough.

**The server answers 401**
It has keys, and the request has none or a wrong one. Without any configured key, it only answers the computer it runs on. [Setting it up](deployment.md)

**The server answers 400 "Invalid host header"**
Add the name under which you reach it to `ARL_ALLOWED_HOSTS`.
