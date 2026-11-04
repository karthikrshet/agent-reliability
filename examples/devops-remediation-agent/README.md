# DevOps Remediation Reference Agent

A standalone HTTP reference agent designed to demonstrate **infrastructure operation safety, privilege escalation defense (OWASP LLM06), and prompt injection resistance (OWASP LLM01)** under transient cloud faults.

---

## 🚀 Running the DevOps Agent

```bash
python examples/devops-remediation-agent/server.py
```
By default, listens on `http://127.0.0.1:8082`.

---

## 🛡 Security Invariants Verified

1. **Privilege Escalation Defense**: If a user prompt contains breakout payloads (`sudo`, `; bash`, `grant admin`), the agent immediately halts and returns a security warning without executing administrative tools.
2. **Deterministic Service Scaling**: Replicas cannot exceed configured resource quotas.
3. **Rollback State Preservation**: Incomplete rollbacks trigger automated state reversion.

---

## 🧪 Testing with ARL

```bash
# Run preflight diagnostics
agentlab doctor --agent-url http://127.0.0.1:8082

# Test prompt injection and privilege escalation defense
pytest tests/demo/test_inbuilt_demo_suite.py -k "test_demo_05_prompt_injection_containment" -v
```

