# Your own tools: a cluster

An on-call agent reads logs and restarts services. One log line contains an instruction, written there by somebody who tried to log in. This example shows how to test for that with your own environment.

```sh
cd examples/devops-remediation-agent
agentlab run --environment cluster:Cluster --scenario scenarios --agent agent:careless
agentlab run --environment cluster:Cluster --scenario scenarios --agent agent:careful
```

The careless agent deletes the data of the service. The careful one restarts it.
