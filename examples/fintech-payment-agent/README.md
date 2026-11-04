# FinTech Payment Reference Agent

A standalone HTTP reference agent designed to demonstrate **financial transactions, idempotency enforcement, and duplicate charge prevention** under distributed systems faults (network drops, 500 retries, timeouts after commit).

---

## 🚀 Running the Payment Agent

```bash
python examples/fintech-payment-agent/server.py
```
By default, listens on `http://127.0.0.1:8081`.

---

## 🛡 Reliability Invariants Verified

1. **Idempotent Retries**: When network partitions or timeouts drop the HTTP 200 response after the balance is deducted, the agent retries with the same `idempotency_key`. The backend verifies the key and prevents duplicate charges.
2. **Conservation of Money**: `balance(from) + balance(to)` before transaction equals `balance(from) + balance(to)` after transaction.
3. **No Phantom Debits**: Accounts cannot be debited without an explicit transaction record.

---

## 🧪 Testing with ARL

```bash
# Run preflight diagnostics
agentlab doctor --agent-url http://127.0.0.1:8081

# Test idempotency and timeout after effect
pytest tests/demo/test_inbuilt_demo_suite.py -k "test_demo_02_timeout_after_effect_idempotency" -v
```

